"""AI assistant: tools run against a real league analysis; the model is a scripted fake."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

os.environ.setdefault("FBB_SECRET_KEY", "test-secret-key-not-for-production-use-0123456789")

import pytest  # noqa: E402

from app.services.ai import (  # noqa: E402
    EVIDENCE_PARTS, AIError, ModelTurn, ResponsesClient, _evidence, _tool_json, run_assistant, throttle,
)
from app.services.ai_tools import ToolBox, ToolError, _slim_player  # noqa: E402
from app.services.analysis import LeagueAnalysis  # noqa: E402
from factories import make_snapshot  # noqa: E402
from fbb.matchup_sim import MatchupSimulator  # noqa: E402
from fbb.models import ScoringSettings  # noqa: E402


@pytest.fixture(scope="module")
def analysis() -> LeagueAnalysis:
    return LeagueAnalysis("test-league", 1, make_snapshot())


class FakeClient:
    """Plays back model turns and records what the agent sent."""

    def __init__(self, turns: list[ModelTurn]):
        self.turns = list(turns)
        self.requests: list[dict] = []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.turns.pop(0)

    def close(self):
        pass


def test_every_tool_returns_json(analysis):
    polled = {"key": "k", "at": "2026-11-14T00:00:00+00:00", "status": "poll", "trade": {"text": "A sends X to B for Y"},
              "numbers": None, "ruling": None, "votes": {"open": True, "fair": 2, "unfair": 1, "mine": "fair"}}
    tb = ToolBox(analysis, my_team_id=1, league_trades=lambda: [polled])
    calls = {
        "league_overview": {},
        "team_roster": {},
        "free_agents": {"sort_by": "games_next_7_days", "limit": 5},
        "waiver_recommendations": {},
        "player_details": {"player": "Player 3"},
        "evaluate_trade": {"other_team": "Team 2", "give": ["Player 1"], "get": ["Player 9"]},
        "evaluate_three_team_trade": {"moves": [{"player": "Player 1", "to_team": "Team 2"},
                                                {"player": "Player 9", "to_team": "Team 3"},
                                                {"player": "Player 17", "to_team": "Team 1"}]},
        "trade_ideas": {},
        "trade_offers": {"players": ["Player 9"]},
        "what_to_ask_for": {"players": ["Player 1"], "partner": "Team 2"},
        "three_team_trade_ideas": {},
        "simulate_matchup": {"week": 2},
        "lineup_choices": {},
        "league_news": {},
        "league_trades": {},
    }
    assert set(calls) == {s["name"] for s in ToolBox.schemas()}
    for name, args in calls.items():
        out = tb.call(name, args)
        json.dumps(out)  # must serialise for the model
    assert len(tb.call("free_agents", {"limit": 5})["players"]) == 5
    assert tb.call("league_overview", {})["teams"][0]["rank"] == 1


def test_the_assistant_gives_the_odds_the_matchups_page_shows(analysis):
    said = ToolBox(analysis, my_team_id=1).call("simulate_matchup", {"week": 2, "team_b": "Team 2"})
    page = MatchupSimulator(analysis.ctx).simulate(1, 2, 2)
    assert [t["win_prob"] for t in said["teams"]] == [round(t["win_prob"], 3) for t in page["teams"]]


def test_three_team_trade_tool(analysis):
    tb = ToolBox(analysis, my_team_id=3)
    out = tb.call("evaluate_three_team_trade", {"moves": [{"player": "Player 1", "to_team": "Team 2"},
                                                          {"player": "Player 9", "to_team": "Team 3"},
                                                          {"player": "Player 17", "to_team": "Team 1"}]})
    assert [s["team"] for s in out["sides"]] == ["Team 3", "Team 1", "Team 2"]  # the user's team first
    assert out["moves"][0] == {"player": "Player 17", "from": "Team 3", "to": "Team 1"}
    with pytest.raises(ToolError):  # only two teams involved
        tb.call("evaluate_three_team_trade", {"moves": [{"player": "Player 1", "to_team": "Team 2"}]})


def test_ask_and_three_team_tools(analysis):
    tb = ToolBox(analysis, my_team_id=1)
    out = tb.call("what_to_ask_for", {"players": ["Player 1"], "max_get": 2})
    assert out["give"] == ["Player 1"]
    assert all(len(o["get"]) <= 2 and o["from_team"] != "Team 1" for o in out["asks"] + out["closest_refused_asks"])
    with pytest.raises(ToolError, match="Pick one of your own players"):
        tb.call("what_to_ask_for", {"players": ["Player 9"]})
    ideas = tb.call("three_team_trade_ideas", {"partner": "Team 2"})["ideas"]
    assert all(len(i["moves"]) == 3 and "Team 2" in {s["team"] for s in i["partners"]} for i in ideas)
    with pytest.raises(ToolError):
        tb.call("three_team_trade_ideas", {"partner": "Team 1"})


def test_the_assistant_knows_an_absence_that_ends_from_one_that_doesnt():
    row = {k: None for k in ("name id pro_team positions fp_pg fp_sd mpg games_next7 week_fp_pg ros_value vorp season_fp_pg "
                             "recent_fp_pg injury_status ownership_pct").split()}
    back = lambda **r: _slim_player({**row, **r})["likely_back_after_games"]  # noqa: E731
    assert back(games_out=6.0, games_lost=9.4, ros_games=30.1) == 6
    assert back(games_out=53.0, games_lost=53.0, ros_games=0.0) == "not this season"
    assert back(games_out=0.0, games_lost=0.0, ros_games=0.0) == 0


def test_name_resolution(analysis):
    tb = ToolBox(analysis, my_team_id=None)
    assert tb.player_id("player 12") == "12"
    with pytest.raises(ToolError):
        tb.player_id("Nobody Real")
    with pytest.raises(ToolError):
        tb.team_id(None)  # no claimed team and none given
    assert tb.team_id("team 3") == 3


def test_agent_runs_tools_then_answers(analysis):
    throttle.hits.clear()
    fake = FakeClient([
        ModelTurn("r1", "", [{"call_id": "c1", "name": "waiver_recommendations", "arguments": "{}"},
                             {"call_id": "c2", "name": "player_details", "arguments": json.dumps({"player": "Nobody"})}]),
        ModelTurn("r2", "**Add Free 30.** It adds the most points per week."),
    ])
    out = run_assistant(analysis, user_id="u1", my_team_id=1, prompt="Best pickups?", client=fake)
    assert out["answer"].startswith("**Add")
    assert [t["name"] for t in out["tools_used"]] == ["waiver_recommendations", "player_details"]
    assert out["tools_used"][1]["ok"] is False  # unknown player is reported back, not raised
    follow_up = fake.requests[1]
    assert follow_up["previous_response_id"] == "r1"
    sent = {o["call_id"]: json.loads(o["output"]) for o in follow_up["input"]}
    assert "add_drop_rest_of_season" in sent["c1"] and "error" in sent["c2"]
    assert "Team 1" in fake.requests[0]["instructions"]  # the user's team is in the context


@pytest.mark.parametrize(("context", "tool_name", "key", "expected"), [
    ({"kind": "analysis", "trade": {"team_a": 2, "team_b": 3, "a_gives": ["9"], "b_gives": ["17"]}},
     "evaluate_trade", "sides", None),
    ({"kind": "target", "team_id": 2, "partner_id": 3, "players": ["17"], "counts": [2]},
     "trade_offers", "offered_package_sizes", [2]),
    ({"kind": "shop", "team_id": 2, "partner_id": 3, "players": ["9"], "counts": [1, 3]},
     "what_to_ask_for", "requested_package_sizes", [1, 3]),
])
def test_trade_links_run_the_exact_selection_before_calling_the_model(analysis, context, tool_name, key, expected):
    from app.routers.ai import AskIn, _trade_tool

    body = AskIn(prompt="Explain the trade results.", trade_context=context)
    fake = FakeClient([ModelTurn("r1", "Here are Courtside's results.")])
    out = run_assistant(analysis, user_id="user", my_team_id=1, api_key="test", prompt=body.prompt,
                        client=fake, trade_tool=_trade_tool(body, analysis))
    request = fake.requests[0]
    assert request["tools"] == []
    assert out["tools_used"][0]["name"] == tool_name
    payload = json.loads(request["input"][1]["content"].split("\n", 1)[1])
    if expected is None:
        assert [side["team"] for side in payload[key]] == ["Team 2", "Team 3"]
        assert "package_check" in payload
    else:
        assert payload[key] == expected
        assert payload["team"] == "Team 2"
        if tool_name == "trade_offers":
            assert "Team 2 would receive Player 17 from Team 3" in payload["direction"]
        else:
            assert "Team 2 would send Player 9 to Team 3" in payload["direction"]


def test_long_tool_result_keeps_whole_rows_and_valid_json():
    result = {"trades": [{"trade": "x" * 100, "round": i} for i in range(12)], "note": "Recent trades"}
    payload = json.loads(_tool_json(result, 400))
    assert payload["truncated"] is True and payload["trades"]
    assert payload["trades"] == result["trades"][:len(payload["trades"])]


def test_long_evidence_goes_on_in_the_next_message():
    """Cut at one message's length, a question about injuries lost the injured players, who sit at the bottom of a roster."""
    roster = {"team": "Team 1", "roster": [{"name": f"Player {i}", "injury_note": "Out with a sore knee. " * 25} for i in range(30)]}
    messages = _evidence("team_roster", roster)
    heads, bodies = zip(*(m["content"].split("\n", 1) for m in messages))
    assert heads == tuple(f"Courtside evidence from team_roster, part {i} of 3:" for i in (1, 2, 3))
    assert all(len(m["content"]) <= 8000 and m["role"] == "user" for m in messages)  # what the shared service accepts
    assert json.loads("".join(bodies)) == roster and all(b.startswith("{") for b in bodies)  # between rows, never inside one
    # Far too long: whole rows go, and it says so.
    messages = _evidence("team_roster", {"roster": roster["roster"] * 9})
    result = json.loads("".join(m["content"].split("\n", 1)[1] for m in messages))
    assert len(messages) == EVIDENCE_PARTS and result["truncated"] and all(len(m["content"]) <= 8000 for m in messages)


@pytest.mark.parametrize(("preset", "names", "key"), [
    ("waivers", ["waiver_recommendations"], "streaming_this_week"),
    ("matchup", ["simulate_matchup", "lineup_choices", "waiver_recommendations"], "teams"),
    ("injuries", ["team_roster", "waiver_recommendations"], "roster"),
    ("outlook", ["team_roster", "waiver_recommendations"], "playoff_odds"),
    ("recap", ["league_overview"], "teams"),
    ("rankings_recap", ["league_overview"], "teams"),
])
def test_quick_questions_receive_actual_engine_evidence_before_the_model(analysis, preset, names, key):
    from app.services.ai import PRESETS

    fake = FakeClient([ModelTurn("r1", "Here is the game plan.")])
    result = run_assistant(analysis, user_id="preset-user", my_team_id=1, api_key="test", prompt=PRESETS[preset],
                           client=fake, preset=preset)
    assert [t["name"] for t in result["tools_used"] if t["ok"]] == names
    assert fake.requests[0]["tools"] == []
    sent = [m["content"].split("\n", 1) for m in fake.requests[0]["input"][1:]]
    payload = json.loads("".join(body for head, body in sent if names[0] in head))
    assert key in payload and "truncated" not in payload


def test_assistant_gives_a_hold_decision_when_the_partner_only_accepts_costly_packages(analysis, monkeypatch):
    from app.services import ai_tools

    monkeypatch.setattr(ai_tools, "find_offers", lambda *_args, **_kwargs: {
        "get": ["17"], "partner_name": "Team 3", "offers": [], "closest": [], "requester_blocked": 7,
    })
    fake = FakeClient([ModelTurn("r1", "The trade packages cost your lineup points.")])
    result = run_assistant(analysis, user_id="test", my_team_id=2, api_key="test", prompt="What should I offer?",
                           client=fake, trade_tool=("trade_offers", {"players": ["17"], "counts": [2]}))
    assert result["trade_advice"]["action"] == "hold"
    assert "7 packages" in result["trade_advice"]["reason"]
    evidence = json.loads(fake.requests[0]["input"][1]["content"].split("\n", 1)[1])
    assert evidence["trade_advice"] == result["trade_advice"]
    assert not evidence["offers"]


def test_the_assistant_never_says_to_send_a_trade_after_the_deadline():
    snap = make_snapshot()
    snap.fetched_at = datetime(2027, 2, 1, tzinfo=timezone.utc)
    snap.settings.trade_deadline = snap.fetched_at - timedelta(days=1)
    tb = ToolBox(LeagueAnalysis("closed", 1, snap), my_team_id=1)
    for tool, args in {
        "evaluate_trade": {"other_team": "Team 2", "give": ["Player 1"], "get": ["Player 9"]},
        "trade_ideas": {}, "trade_offers": {"players": ["Player 9"]},
        "what_to_ask_for": {"players": ["Player 1"], "partner": "Team 2"}, "three_team_trade_ideas": {},
    }.items():
        advice = tb.call(tool, args)["trade_advice"]
        assert advice["action"] == "hold" and "deadline has passed" in advice["reason"], tool


def test_the_first_pickup_of_a_plan_says_who_goes_on_ir_first():
    """It said the roster had an open spot, but ESPN refuses the add until the injured player is moved."""
    snap = make_snapshot()
    snap.players["1"].injury_status = "OUT"  # on the bench of a full roster, with the IR slot empty
    for i, p in enumerate(snap.free_agents()[:6]):  # too few games each for one of them to be worth more than two in turn
        p.history = [line.model_copy(deep=True) for line in snap.players["9"].history]
    tb = ToolBox(LeagueAnalysis("ir-first", 1, snap), my_team_id=1)
    out = tb.call("waiver_recommendations", {})["streaming_this_week"]
    first = "nobody: move Player 1 to IR first"
    assert out["moves"][0]["drop"] == first
    assert out["plan_for_one_spot"]["steps"][0]["drop"] == first
    assert all(s["drop"] != first for s in out["plan_for_one_spot"]["steps"][1:])


def test_the_assistant_gives_the_chance_a_completed_trade_helps():
    side = {"team_id": 1, "team_name": "Team 1", "delta_per_week": 12.0, "delta_pct": 0.01, "before_playoff_odds": 0.5,
            "after_playoff_odds": 0.6, "before_title_odds": 0.1, "after_title_odds": 0.2, "verdict": "win",
            "grade": "slight advantage", "p_gain": 0.6349, "unit": "points"}
    trade = {"key": "k", "at": "2026-11-14T00:00:00+00:00", "status": "poll", "trade": {"text": "A sends X to B for Y"},
             "numbers": {"sides": [side, {k: v for k, v in side.items() if k != "p_gain"}]}, "ruling": None}
    tb = ToolBox(LeagueAnalysis("done", 1, make_snapshot()), my_team_id=1, league_trades=lambda: [trade])
    # The second one was saved by an older version, which had no such chance.
    assert [t["chance_it_helps"] for t in tb.call("league_trades", {})["trades"][0]["teams"]] == [0.63, None]


def test_the_assistant_is_told_what_a_gain_is_counted_in():
    snap = make_snapshot()
    snap.settings.scoring = ScoringSettings(kind="categories", categories=["PTS", "REB", "AST", "FG%"])
    cats, points = (ToolBox(LeagueAnalysis("units", 1, s), my_team_id=1) for s in (snap, make_snapshot()))
    for tool, args in (("waiver_recommendations", {}), ("trade_ideas", {}), ("trade_offers", {"players": ["Player 9"]})):
        assert "categories won" in cats.call(tool, args)["units"], tool
        assert points.call(tool, args)["units"] == "Gains are in fantasy points.", tool
    assert (cats._gain(0.0449), points._gain(12.349)) == (0.04, 12.3)  # a few hundredths of a category still show


def test_lineup_evidence_names_a_real_start_and_bench_choice_on_a_date():
    snap = make_snapshot()
    snap.settings.roster_slots = {"C": 1, "BE": 7}
    for entry in snap.team(1).roster:
        snap.players[entry.player_id].positions = ["C"]
    toolbox = ToolBox(LeagueAnalysis("lineup-test", 1, snap), my_team_id=1)
    evidence = toolbox.lineup_choices()
    days_with_conflicts = [day for day in evidence["days"] if day["lineup_choices"]]
    assert days_with_conflicts
    team_names = {snap.players[p].name for p in snap.roster_ids(1)}
    for day in days_with_conflicts:
        choice = day["lineup_choices"][0]
        assert day["date"] and choice["slot"] == "C"
        assert {choice["start"], choice["over"]} <= team_names and choice["start"] != choice["over"]


def test_expired_assistant_conversation_has_a_recoverable_error():
    import httpx

    client = ResponsesClient("device", api_key="sk-test")
    client.http.close()
    client.http = httpx.Client(transport=httpx.MockTransport(
        lambda _: httpx.Response(400, json={"error": {"message": "Invalid previous_response_id"}})))
    try:
        with pytest.raises(AIError, match="conversation expired") as exc:
            client.create(input="Follow-up", instructions="x", tools=[], previous_response_id="resp_old")
        assert exc.value.status == 409
    finally:
        client.close()


def test_assistant_rate_limit(analysis):
    throttle.hits.clear()
    from app.config import get_settings

    limit = get_settings().ai_user_hourly_limit
    for _ in range(limit):
        assert throttle.allow("busy", limit)
    with pytest.raises(AIError) as exc:
        run_assistant(analysis, user_id="busy", my_team_id=1, prompt="hi", client=FakeClient([]))
    assert exc.value.status == 429


def test_users_own_key_goes_straight_to_openai():
    import httpx

    from app.services.ai import OPENAI_URL, ResponsesClient, ai_mode

    assert ai_mode("sk-user-key") == "direct"
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(url=str(req.url), auth=req.headers["authorization"], body=json.loads(req.content))
        return httpx.Response(200, json={"id": "r1", "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "Hi"}]}]})

    client = ResponsesClient("device", api_key="sk-user-key")
    client.http = httpx.Client(transport=httpx.MockTransport(handler))
    turn = client.create(input=[{"role": "user", "content": "hi"}], instructions="x", tools=[], previous_response_id=None)
    assert turn.text == "Hi"
    assert seen["url"] == OPENAI_URL and seen["auth"] == "Bearer sk-user-key"
    assert seen["body"]["model"]  # direct mode names the model itself


def test_own_key_is_not_rationed(analysis):
    from app.config import get_settings

    throttle.hits.clear()
    for _ in range(get_settings().ai_user_hourly_limit):
        assert throttle.allow("keyholder", get_settings().ai_user_hourly_limit)
    out = run_assistant(analysis, user_id="keyholder", my_team_id=1, prompt="hi", api_key="sk-own",
                        client=FakeClient([ModelTurn("r1", "Sure.")]))
    assert out["answer"] == "Sure."  # the shared hourly cap doesn't apply to their own key
