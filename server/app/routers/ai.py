from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal, get_db
from ..deps import Membership, current_user, membership
from ..orm import League, User, UserSettings
from ..schemas import TradeIn
from ..security import decrypt_json, encrypt_json
from ..services.ai import PRESETS, AIError, ai_mode, check_openai_key, run_assistant
from ..services.analysis import LeagueAnalysis
from ..services.votes import vote_list
from .analysis import analysis
from .trades import _sends

router = APIRouter(tags=["ai"])


class TradeAnalysisContext(BaseModel):
    kind: Literal["analysis"]
    trade: TradeIn


class TradeSearchContext(BaseModel):
    kind: Literal["target", "shop"]
    team_id: int
    partner_id: int | None = None
    players: list[str] = Field(min_length=1, max_length=3)
    counts: list[Literal[1, 2, 3]] = Field(min_length=1, max_length=3)


class AskIn(BaseModel):
    prompt: str | None = Field(default=None, max_length=2000)
    preset: str | None = Field(default=None, max_length=40)
    previous_response_id: str | None = Field(default=None, max_length=200)
    trade_context: TradeAnalysisContext | TradeSearchContext | None = Field(default=None, discriminator="kind")


class KeyIn(BaseModel):
    api_key: str = Field(min_length=20, max_length=400)


def user_openai_key(db: Session, user_id: str) -> str | None:
    row = db.get(UserSettings, user_id)
    return decrypt_json(row.data).get("openai_api_key") if row else None


@router.get("/api/ai/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    key = user_openai_key(db, user.id)
    mode = ai_mode(key)
    return {"mode": mode, "enabled": mode != "off", "model": get_settings().ai_model, "presets": list(PRESETS),
            "own_key": bool(key), "own_key_hint": key[-4:] if key else None,
            "shared": ai_mode() != "off"}  # whether there's a server key or proxy to fall back on


@router.put("/api/ai/key")
async def save_key(body: KeyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Save the user's own OpenAI key; their questions then go straight to OpenAI with it."""
    key = body.api_key.strip()
    if not key.startswith("sk-") or any(c.isspace() for c in key):
        raise HTTPException(422, "That doesn't look like an OpenAI API key. Keys start with sk-.")
    try:
        await run_in_threadpool(check_openai_key, key)
    except AIError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    row = db.get(UserSettings, user.id) or UserSettings(user_id=user.id)
    data = decrypt_json(row.data)
    data["openai_api_key"] = key
    row.data = encrypt_json(data)
    db.add(row)
    db.commit()
    return status(user, db)


@router.delete("/api/ai/key")
def remove_key(user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.get(UserSettings, user.id)
    if row is not None:
        data = decrypt_json(row.data)
        data.pop("openai_api_key", None)
        row.data = encrypt_json(data)
        db.commit()
    return status(user, db)


def _league_trades(a: LeagueAnalysis, league_id: str, user_id: str) -> list[dict]:
    """For the assistant's league_trades tool. It runs on a worker thread, so it gets a session of its own."""
    with SessionLocal() as db:
        return vote_list(db, a, db.get(League, league_id), user_id)


def _trade_tool(body: AskIn, a: LeagueAnalysis) -> tuple[str, dict] | None:
    context = body.trade_context
    if isinstance(context, TradeAnalysisContext):
        trade = context.trade
        sends = _sends(a, trade)
        if trade.team_c is None:
            return "evaluate_trade", {"my_team": trade.team_a, "other_team": trade.team_b,
                                      "give": trade.a_gives, "get": trade.b_gives}
        moves = [{"player": p, "from_team": home, "to_team": to}
                 for home, out in sends.items() for p, to in out.items()]
        return "evaluate_three_team_trade", {"moves": moves}
    if isinstance(context, TradeSearchContext):
        if not set(context.players) <= a.proj.keys():
            raise HTTPException(422, "A selected player is no longer available. Refresh the search and try again.")
        args = {"team": context.team_id, "players": context.players, "counts": context.counts}
        if context.kind == "target":
            return "trade_offers", {**args, "expected_partner": context.partner_id}
        return "what_to_ask_for", {**args, "partner": context.partner_id}
    if body.preset == "trades":
        return "trade_ideas", {}
    if body.preset == "trade_review":
        return "league_trades", {}
    return None


@router.post("/api/leagues/{league_id}/ai/ask")
async def ask(body: AskIn, m: Membership = Depends(membership), a: LeagueAnalysis = Depends(analysis),
              db: Session = Depends(get_db)):
    prompt = PRESETS.get(body.preset or "") if body.preset else (body.prompt or "").strip()
    if not prompt:
        raise HTTPException(422, "Ask a question or pick a preset.")
    league_id, user_id = m.league.id, m.user.id  # read here: the tool runs on another thread
    trade_tool = _trade_tool(body, a)
    try:
        return await run_in_threadpool(run_assistant, a, user_id=m.user.id, my_team_id=m.member.team_id,
                                       prompt=prompt, previous_response_id=body.previous_response_id,
                                       api_key=user_openai_key(db, m.user.id),
                                       league_trades=lambda: _league_trades(a, league_id, user_id),
                                       trade_tool=trade_tool, preset=body.preset)
    except AIError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
