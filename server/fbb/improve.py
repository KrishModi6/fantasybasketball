"""Team diagnostics and concrete improvement moves (add/drop, streaming, lineup)."""

from __future__ import annotations

import math
from collections.abc import Collection

import numpy as np

from .constants import IR_STATUSES
from .context import AnalysisContext, WindowResult
from .lineup import solve_day
from .rosters import SeasonRoster, next_matchup_day, pickup_pool, season_roster, season_window, season_windows
from .schedule import date_of
from .strength import AllPlay, MatchupModel, normal_cdf, weeks_left
from .valuation import player_values, replacement_fp

TOP_FREE_AGENTS = 30
DROP_CANDIDATES = 4
STREAMERS = 25  # free agents tried for a one-week pickup, by what they'd bring this week
STREAM_DROPS = 3  # players tried as the one who makes room
MIN_ADD_GAIN = 0.15  # an add in the day-by-day plan has to bring this share of a typical pickup's game
NOTHING = 1e-6  # a gain no bigger than this is rounding in the last digits, not a reason to make a move


def _weeks(ctx: AnalysisContext) -> float:
    """The weeks a gain is spread over. In the season's last days that's one: a pickup is worth what it brings by the
    end, not what it would over a week that won't be played."""
    return max(1.0, len(ctx.days) / 7)


def diagnose(ctx: AnalysisContext, team_id: int, base: WindowResult, league: dict[int, WindowResult],
             season: dict[int, WindowResult] | None = None) -> list[dict]:
    """Weaknesses ranked by what they cost a week: fantasy points, or categories in a category league. ``league``
    has every team's window with its roster as it is, ``season`` as rankings use it (rosters.season_windows)."""
    season = season or season_windows(ctx, league)
    yard = None if ctx.is_points else AllPlay(ctx, season)
    unit = 1.0 if yard is None else yard.per_value()  # categories a week per unit of player value
    weeks = weeks_left(ctx)
    left = weeks / _weeks(ctx)  # under a week from the end, a problem counts for what it can still cost
    issues = []
    roster = ctx.team_roster(team_id)
    repl = replacement_fp(ctx)

    # 1) Empty starting slots: games you can't fill.
    avg_empty = sum(r.empty_slot_games for r in league.values()) / len(league) / weeks
    empty = base.empty_slot_games / weeks
    if (empty - avg_empty) * left > 1:
        lost = (empty - avg_empty) * left * repl * unit
        issues.append({
            "kind": "empty_slots", "severity": lost,
            "title": "Unfilled starting slots",
            "detail": f"About {empty:.1f} starting slot-games per week go unused (league average {avg_empty:.1f}). "
                      f"Players with more games, or with positions you're short on, would fill them.",
        })
    # 2) Bench waste: playable games stuck on the bench (schedule overlap / too many similar players).
    avg_bench = sum(r.bench_games for r in league.values()) / len(league) / weeks
    bench = base.bench_games / weeks
    if (bench - avg_bench) * left > 1:
        issues.append({
            "kind": "bench_overflow", "severity": (bench - avg_bench) * left * repl * unit * 0.5,  # a consolidated game is worth part of one
            "title": "Too many games on the bench",
            "detail": f"{bench:.1f} player-games per week can't be started (league average {avg_bench:.1f}). "
                      f"Consolidating two players into one better player (2-for-1 trade) converts depth into points.",
        })
    # 3) Sub-replacement players.
    weak = [pid for pid in roster if ctx.value_pg[pid] < repl and ctx.proj[pid].games_out < 5]
    for pid in sorted(weak, key=lambda p: ctx.value_pg[p])[:3]:
        pr = ctx.proj[pid]
        gap = repl - ctx.value_pg[pid]
        starts = base.starts.get(pid, 0.0) / weeks
        issues.append({
            "kind": "below_replacement", "severity": gap * starts * left * unit, "player_id": pid,
            "title": f"{pr.name} projects below replacement",
            "detail": (f"{pr.fp_pg:.1f} FP/G vs ~{repl:.1f} available on waivers." if yard is None else
                       f"{ctx.value_pg[pid]:.1f} category value a game vs ~{repl:.1f} available on waivers."),
        })
    # 4) Injuries: games lost, and IR housekeeping.
    team = ctx.s.team(team_id)
    for e in team.roster:
        pid = e.player_id
        if e.slot != "IR" or pid not in ctx.proj or ctx.s.players[pid].injury_status in IR_STATUSES:
            continue
        gone = next((p for p, (_, back) in base.cuts.items() if back == pid), None)
        issues.append({
            "kind": "ir_slot", "severity": ctx.value_pg[pid] * ctx.expected_games(pid) / _weeks(ctx) * unit, "player_id": pid,
            "title": f"{ctx.proj[pid].name} is still in an IR slot",
            "detail": "He's no longer listed as out. He can't start from there, and ESPN blocks pickups until he's moved."
                      + (f" Your active spots are full, so someone has to go: {ctx.proj[gone].name} costs you the least."
                         if gone and gone != pid else ""),
        })
    slots = {e.player_id: e.slot for e in team.roster}
    ir_open = ctx.s.settings.roster_slots.get("IR", 0) - sum(1 for e in team.roster if e.slot == "IR")
    for pid in roster:
        pr = ctx.proj[pid]
        if pr.games_lost >= 3:
            listed_out = ctx.s.players[pid].injury_status in IR_STATUSES
            lost = pr.games_lost * ctx.value_pg[pid] * pr.availability * unit
            detail = f"He {pr.absence()}." + (f" That costs about {lost:,.0f} points." if yard is None else "")
            if ir_open > 0 and slots.get(pid) != "IR" and listed_out:
                detail += " Moving him to IR frees a roster spot for a pickup."
            issues.append({"kind": "injury", "severity": lost / _weeks(ctx), "player_id": pid,
                           "title": f"{pr.name} is {'out' if listed_out or pr.games_out >= 1 else 'hurt'}", "detail": detail})
    # 5) Category leagues: weakest categories.
    if yard is not None and yard.mps:
        shares = yard.categories(team_id, season[team_id]).mean(axis=0)
        for i in np.argsort(shares)[:2]:
            if shares[i] < 0.45:
                c = ctx.scoring.categories[i]
                issues.append({"kind": "category", "severity": float(0.5 - shares[i]), "title": f"Weak in {c}",
                               "detail": f"Projects to win {c} in {shares[i]:.0%} of matchups against the rest of the league."})
    issues.sort(key=lambda x: -x["severity"])
    return issues


def _droppable(ctx: AnalysisContext, team_id: int, roster: list[str]) -> list[str]:
    """Players a pickup can replace. Not the one in the IR slot: dropping him frees only that slot, and a
    healthy free agent can't go there (it suggested dropping an injured starter for a pickup ESPN won't allow)."""
    on_ir = {e.player_id for e in ctx.s.team(team_id).roster if e.slot == "IR"}
    return [p for p in roster if p not in on_ir and ctx.s.players[p].injury_status != "INJURY_RESERVE"]


def _swap_day(ctx: AnalysisContext, add: str, out: str | None) -> int:
    """The day ``add`` can take the place of ``out``, who's dropped or goes to IR for him: when his waiver claim clears, and
    not today if either's game has started (ESPN locks a player at tip-off until the next day)."""
    return max(ctx.first_day(add), ctx.s.current_period + 1 if out is not None and ctx.started(out) else 0)


def _swap(ctx: AnalysisContext, roster: list[str], add: str, drop: str | None, to_ir: str | None = None) -> SeasonRoster:
    """The roster after adding ``add`` for ``drop``, who plays until the day they change places, or for nobody. ``to_ir`` is
    who has to go to IR first then."""
    new, day = [p for p in roster if p != drop] + [add], _swap_day(ctx, add, drop or to_ir)
    if day <= ctx.s.current_period:
        return SeasonRoster(new)
    going = [drop] if drop is not None else []
    return SeasonRoster(new + going, dict.fromkeys(going, day), {add: day})


def _room(ctx: AnalysisContext, team_id: int, roster: list[str]) -> tuple[bool, str | None]:
    """Whether the team can add a player without dropping one, and who has to go to an open IR slot for it."""
    if ctx.roster_capacity(team_id, roster) <= len(roster):
        return False, None
    slots = ctx.s.settings.roster_slots
    on_ir = {e.player_id for e in ctx.s.team(team_id).roster if e.slot == "IR"}
    if len(roster) - len(on_ir) < sum(n for code, n in slots.items() if code != "IR"):
        return True, None
    hurt = [p for p in roster if p not in on_ir and ctx.s.players[p].injury_status in IR_STATUSES]
    return True, max(hurt, key=lambda p: ctx.proj[p].games_lost, default=None)


def _also(ctx: AnalysisContext, team_id: int, before: WindowResult, after: WindowResult, until: float = math.inf) -> str | None:
    """Who else a move costs, in words. A full team drops someone when an injured player comes off IR; after the move
    that can be a player who'd have stayed."""
    gone = [(p, back) for p, (day, back) in after.cuts.items() if p not in before.cuts and day <= until]
    week = ctx.matchup_days(ctx.s.current_matchup_period)
    later = {p for p, _ in gone if week and after.cuts[p][0] > week[-1]}  # by then somebody else may be on IR
    on_ir = {e.player_id for e in ctx.s.team(team_id).roster if e.slot == "IR"}
    when = {p: ("has to go too" if back is None
                else f"goes as soon as he's {'off IR' if back in on_ir else 'back'}" if back == p
                else f"goes when {ctx.proj[back].name} {'comes off IR' if back in on_ir else 'is back'}")
            + (", unless somebody else is out by then" if p in later else "") for p, back in gone}
    return "; ".join(f"{ctx.proj[p].name} {how}" for p, how in when.items()) or None


def add_drop_moves(ctx: AnalysisContext, team_id: int, base: WindowResult, limit: int = 8,
                   league: dict[int, WindowResult] | None = None) -> list[dict]:
    """Free agents who'd raise the team's rest-of-season output, each for one of its weakest players, or for nobody
    when there's an open roster spot (``drop`` None; ``to_ir`` is who has to move to IR to open it). Compared with
    keeping the roster exactly as it is all season. A category league measures it in categories won a week against
    the rest of the league (``league``), as trades do."""
    roster = ctx.team_roster(team_id)
    yard = AllPlay(ctx, league) if league is not None and not ctx.is_points else None
    output = (lambda w: w.mean) if yard is None else (lambda w: yard.output(team_id, w))
    base_output = output(base)
    values = player_values(ctx)
    fas = [p.id for p in ctx.s.free_agents() if p.id in ctx.proj and ctx.proj[p.id].games_out < 6]
    fas.sort(key=lambda pid: -values[pid]["ros_value"])
    room, to_ir = _room(ctx, team_id, roster)
    droppable: list[str | None] = [None] if room else sorted(
        _droppable(ctx, team_id, roster), key=lambda pid: values[pid]["ros_value"])[:DROP_CANDIDATES]
    # Per week as on the Trades page: a category league averages over its matchups.
    weeks = _weeks(ctx) if yard is None else max(len(yard.mps), 1)
    week_days = ctx.matchup_days(ctx.s.current_matchup_period)
    base_week = ctx.project_window(roster, week_days, team_id=team_id).mean if week_days else 0.0
    out = []
    for fa in fas[:TOP_FREE_AGENTS]:
        best = None
        for drop in droppable:
            after = _swap(ctx, roster, fa, drop, to_ir)
            window = season_window(ctx, team_id, after)
            delta = output(window) - base_output
            if best is None or delta > best[0]:
                best = (delta, drop, after, _also(ctx, team_id, base, window))
        if not best or best[0] <= NOTHING:
            continue
        delta, drop, after, also = best
        fa_pr, dr_pr = ctx.proj[fa], ctx.proj[drop] if drop else None
        reasons = []
        if dr_pr is None:
            reasons.append(f"Moving {ctx.proj[to_ir].name} to IR opens a spot" if to_ir else "You have an open roster spot")
        else:
            if fa_pr.fp_pg > dr_pr.fp_pg:
                reasons.append(f"+{fa_pr.fp_pg - dr_pr.fp_pg:.1f} FP/G")
            more = values[fa]["ros_games"] - values[drop]["ros_games"]
            if more >= 2:
                reasons.append(f"{more:.0f} more expected games")
            if dr_pr.games_lost >= 1:
                reasons.append(f"{dr_pr.name} {dr_pr.absence()}")
        out.append({
            "add": fa, "add_name": fa_pr.name, "drop": drop, "drop_name": dr_pr.name if dr_pr else None,
            "to_ir": to_ir if drop is None else None, "to_ir_name": ctx.proj[to_ir].name if to_ir and drop is None else None,
            "delta_ros": delta, "delta_per_week": delta / weeks, "after": after,
            "reasons": reasons, "also": also, "on_waivers": ctx.s.players[fa].on_waivers,
        })
    out.sort(key=lambda x: -x["delta_ros"])
    for row in out[:limit]:  # this week only for the ones shown
        after = row.pop("after")
        row["delta_this_week"] = season_window(ctx, team_id, after, week_days).mean - base_week if week_days else 0.0
    return out[:limit]


def week_opponent(ctx: AnalysisContext, team_id: int, mp: int) -> int | None:
    """Who a team plays in a week, or None on a bye."""
    return next((m.away_team_id if m.home_team_id == team_id else m.home_team_id for m in ctx.s.matchups
                 if m.matchup_period == mp and team_id in (m.home_team_id, m.away_team_id)), None)


def _season_cost(ctx: AnalysisContext, drop: str | None) -> float:
    """What dropping a player for a streamer costs the rest of the season, in player value: how far he projects
    above the typical pickup his spot counts as from the next matchup on (fbb/rosters.py). Nothing for a player
    below that, which is what keeps streaming out of the rest-of-season numbers."""
    start = next_matchup_day(ctx)
    if drop is None or start is None:
        return 0.0
    pool = pickup_pool(ctx)
    return max(0.0, ctx.ros_value(drop, start) - (ctx.ros_value(pool[0], start) if pool else 0.0))


def streaming_moves(ctx: AnalysisContext, team_id: int, limit: int = 6, mp: int | None = None,
                    opponent: int | None = None, plan: bool = True, sits: Collection[str] = ()) -> dict:
    """Pickups for one matchup, the current one by default: the best single ones, and for the current one a
    day-by-day plan (``plan``) for one roster spot with the adds that are left. Each says how much it raises the
    chance of beating that week's opponent, which is what they're ranked on when there is one: in a category league
    the most points isn't always the most help. The player who makes room is one the rest of the season doesn't need
    (_season_cost 0) if the roster has one. In a later matchup such a spot already counts as a typical pickup, as
    everywhere else (fbb/rosters.py), so a pickup there says how much more he'd bring than that. ``sits``: players of
    either team who won't play in it."""
    now = ctx.s.current_matchup_period
    cur = now if mp is None else mp
    days = ctx.matchup_days(cur)
    used = ctx.s.team(team_id).adds_used if cur == now else 0
    cap = ctx.s.settings.acquisition_limit_per_matchup
    left = None if cap is None else max(cap - (used or 0), 0)
    out = {"days_left": len(days), "acquisition_limit": cap, "adds_used": used, "adds_left": left, "moves": [], "plan": None}
    if not days or left == 0:
        return out

    def as_played(team: int) -> SeasonRoster:
        own = ctx.team_roster(team)
        return SeasonRoster(own) if cur == now else season_roster(ctx, team, own)

    def window(team: int, r: SeasonRoster) -> WindowResult:
        return ctx.project_window(r.roster, days, team_id=team, leaves=r.leaves, joins=r.joins, sits=sits)

    base = as_played(team_id)
    base_window = window(team_id, base)
    rival = week_opponent(ctx, team_id, cur) if opponent is None else opponent
    other = window(rival, as_played(rival)) if rival is not None else None

    def win_chance(w: WindowResult) -> float | None:
        return None if other is None else MatchupModel(ctx, {team_id: w, rival: other}).p_win(team_id, rival, cur)

    base_win = win_chance(base_window)
    out |= {"win_prob": base_win, "opponent_id": rival}

    def value_left(pid: str) -> float:
        # A pickup plays only once his waiver claim clears, and not in a game that has already started.
        first = ctx.first_day(pid)
        return ctx.value_pg[pid] * ctx.expected_games(pid, [d for d in days if d >= first])

    # Whose place a pickup can take -> the player it costs the team (None: nobody).
    roster = ctx.team_roster(team_id)
    room, to_ir = _room(ctx, team_id, roster)
    takes: dict[str | None, str | None] = {fa: None for fa in base.fills} | {
        fa: p for p, fa in base.spots if fa not in base.spare}
    if not takes and room:
        takes = {None: None}
    elif not takes:
        cost = {p: _season_cost(ctx, p) for p in _droppable(ctx, team_id, roster)}
        takes = {p: p for p in [p for p in cost if cost[p] == 0] or sorted(cost, key=cost.get)[:1]}
    if not takes:
        return out
    places = sorted(takes, key=lambda p: base_window.points.get(p, 0.0))
    # A player whose game has started makes room only from tomorrow, so the first one who can still go today is always tried.
    today = [p for p in places if p is None or not ctx.started(p)][:1]
    places = list(dict.fromkeys(places[:STREAM_DROPS] + today))
    counted = set(base.joins) - set(base.spare)
    fas = [p.id for p in ctx.s.free_agents() if p.id in ctx.proj and not ctx.back_by(p.id) and p.id not in counted]
    fas = sorted(fas, key=lambda pid: -value_left(pid))[:STREAMERS]

    def with_pickup(fa: str, place: str | None) -> SeasonRoster:
        if place in base.joins:
            joins = {p: d for p, d in base.joins.items() if p != place} | {fa: base.joins[place]}
            return SeasonRoster([p for p in base.roster if p not in (place, fa)] + [fa], base.leaves, joins)
        swap = _swap(ctx, [p for p in base.roster if p != fa], fa, place, to_ir)
        return SeasonRoster(swap.roster, base.leaves | swap.leaves, {p: d for p, d in base.joins.items() if p != fa} | swap.joins)

    def described(w: WindowResult) -> dict:
        return {"delta_this_week": w.mean - base_window.mean,
                "win_prob_gain": None if base_win is None else win_chance(w) - base_win}

    def score(x: dict) -> float:
        return x["delta_this_week"] if x["win_prob_gain"] is None else x["win_prob_gain"]

    moves = []
    for fa in fas:
        options = []
        for place in places:
            w = window(team_id, with_pickup(fa, place))
            options.append((described(w), takes[place], _also(ctx, team_id, base_window, w, until=days[-1])))
        gain, drop, also = max(options, key=lambda o: score(o[0]))
        if score(gain) > NOTHING:
            stash = to_ir if drop is None else None
            first = _swap_day(ctx, fa, drop or stash)
            moves.append({"add": fa, "add_name": ctx.proj[fa].name, "drop": drop,
                          "drop_name": ctx.proj[drop].name if drop else None,
                          "to_ir": stash, "to_ir_name": ctx.proj[stash].name if stash else None, "also": also,
                          "games_this_week": ctx.expected_games(fa, [d for d in days if d >= first]), **gain,
                          "ros_cost": _season_cost(ctx, drop), "on_waivers": ctx.s.players[fa].on_waivers})
    moves.sort(key=lambda x: -score(x))
    out["moves"] = moves[:limit]
    plans = []
    for spot in dict.fromkeys(places[:1] + today) if plan and cur == now else ():
        best = _stream_plan(ctx, team_id, roster, spot, fas, days, left if left is not None else len(days), to_ir)
        if best:
            plans.append((described(window(team_id, SeasonRoster(best["roster"], best["leaves"], best["joins"]))), spot, best["steps"]))
    if plans:
        gain, spot, steps = max(plans, key=lambda p: score(p[0]))
        if steps[0]["drop"] is None and to_ir:  # the open spot is one an injured player makes by going on IR
            steps[0] |= {"to_ir": to_ir, "to_ir_name": ctx.proj[to_ir].name}
        if score(gain) > (score(moves[0]) if moves else NOTHING):
            out["plan"] = {"steps": steps, "adds": len(steps), **gain, "ros_cost": _season_cost(ctx, spot)}
    return out


def _stream_plan(ctx: AnalysisContext, team_id: int, roster: list[str], spot: str | None, fas: list[str],
                 days: list[int], adds: int, to_ir: str | None = None) -> dict | None:
    """Who to hold in one roster spot on each day left, for at most ``adds`` pickups: the most the lineup can get
    out of it. ``spot`` is the player holding it now (None for an open one, which ``to_ir`` may have to go to IR for).
    Found day by day over (who holds the spot, adds made), with what each would add to that day's lineup."""
    rest = [p for p in roster if p != spot]

    def lineup_value(players: list[str], d: int) -> float:
        return sum(ctx.project_window(players, [d], team_id=team_id).points.values())

    gain: dict[str | None, dict[int, float]] = {spot: {}, **{f: {} for f in fas}}
    for d in days:
        without = lineup_value(rest, d)
        for p in gain:
            plays = p is not None and ctx.p_play(p).get(d, 0.0) > 0 and ctx.first_day(p) <= d
            gain[p][d] = max(0.0, lineup_value(rest + [p], d) - without) if plays else 0.0
    pool = pickup_pool(ctx)
    price = MIN_ADD_GAIN * (ctx.value_pg[pool[0]] if pool else 0.0)  # an add that brings less isn't worth making
    # (holder, adds made) -> (value so far, [(day, who comes in)])
    best: dict[tuple[str | None, int], tuple[float, tuple]] = {(spot, 0): (0.0, ())}
    for d in days:
        step = dict(best)
        for (holder, n), (value, moves) in best.items():
            if n >= adds:
                continue
            seen = {p for _, p in moves}  # a player dropped goes on waivers: no taking him back this week
            for f in fas:
                if f == holder or f in seen or _swap_day(ctx, f, holder or to_ir) > d or not gain[f][d]:
                    continue
                key, new = (f, n + 1), (value - price, (*moves, (d, f)))
                if key not in step or new[0] > step[key][0]:
                    step[key] = new
        best = {key: (value + gain[key[0]][d], moves) for key, (value, moves) in step.items()}
    _, moves = max(best.values(), key=lambda b: b[0])
    if not moves:
        return None
    leaves, joins, steps, holder = {}, {}, [], spot
    for i, (d, f) in enumerate(moves):
        until = moves[i + 1][0] if i + 1 < len(moves) else days[-1] + 1
        if holder is not None:
            leaves[holder] = d
        joins[f] = d
        day = date_of(ctx.s, d)
        steps.append({"period": d, "date": day.isoformat() if day else None, "add": f, "add_name": ctx.proj[f].name,
                      "drop": holder, "drop_name": ctx.proj[holder].name if holder else None, "to_ir": None, "to_ir_name": None,
                      "games": ctx.expected_games(f, [x for x in days if d <= x < until]),
                      "on_waivers": ctx.s.players[f].on_waivers})
        holder = f
    return {"steps": steps, "roster": rest + ([spot] if spot else []) + [f for _, f in moves], "leaves": leaves, "joins": joins}


def lineup_plan(ctx: AnalysisContext, team_id: int, n_days: int = 7) -> list[dict]:
    """Optimal lineups for the next days with a confidence for every start."""
    roster = ctx.team_roster(team_id)
    days = [d for d in ctx.days[:n_days]]
    res = ctx.project_window(roster, days, collect_days=True, team_id=team_id)
    locked = ctx.locked_today(team_id)
    out = []
    returns = ctx.returns(team_id, roster)
    # The chance each is still on the team, when an injured teammate's return could push him out.
    stays = {pid: ctx.stays(pid, returns) or {} for pid in roster}
    everyone, under_way = roster, ctx.under_way(team_id)
    for day in res.days:
        d = day["period"]
        playing = under_way if d == ctx.s.current_period else {}  # his team's tonight, over its limit or not
        roster = [pid for pid in everyone if pid in playing or returns.cuts.get(pid, (0, ""))[1] is not None]  # less those over it
        chance = {pid: ctx.p_play(pid).get(d, 0.0) * (1.0 if pid in playing else stays[pid].get(d, 1.0)) for pid in roster}
        level = {pid: ctx.form(pid).get(d, 1.0) * chance[pid] for pid in roster}
        projected = {pid: ctx.proj[pid].fp_pg * level[pid] for pid in roster}
        value = {pid: ctx.value_pg[pid] * level[pid] for pid in roster}  # what the lineup is set on
        fixed = set(locked) if d == ctx.s.current_period else set()
        taken = sum(1 << locked[pid] for pid in fixed if locked[pid] is not None)
        free = [pid for pid in roster if value[pid] > 0 and pid not in fixed]
        starting = {s["player_id"] for s in day["starters"]}

        def understudy(pid: str) -> str | None:
            """Who comes into the lineup if he doesn't start, with everyone else free to change slots."""
            cands = [(i, value[p], ctx.mask[p] & ~taken) for i, p in enumerate(free) if p != pid]
            return next((free[i] for i in solve_day(cands, ctx.slots.n) if free[i] not in starting), None)

        starters = []
        for s in day["starters"]:
            pid = s["player_id"]
            alt = understudy(pid) if pid in free else None
            conf = 1.0
            if alt:
                spread = math.hypot(*(ctx.value_pg[p] * ctx.proj[p].fp_sd / max(ctx.proj[p].fp_pg, 1.0) for p in (pid, alt)))
                conf = normal_cdf((value[pid] - value[alt]) / max(spread, 1e-6))
            starters.append({"player_id": pid, "name": ctx.proj[pid].name, "slot": s["slot"], "projected": projected[pid],
                             "confidence": conf, "alternative": ctx.proj[alt].name if alt else None})
        has_game = {pid: d in ctx.team_days.get(ctx.s.players[pid].pro_team, ()) for pid in roster}
        row = lambda pids: [{"player_id": pid, "name": ctx.proj[pid].name} for pid in pids]  # noqa: E731
        idle = [pid for pid in roster if has_game[pid] and pid not in starting and pid not in day["bench"]]
        over = {pid for pid in idle if d == ctx.s.current_period and ctx.today_state(ctx.s.players[pid].pro_team) == "final"}
        date = ctx.s.schedule.period_dates.get(d)
        out.append({
            "period": d, "date": date.isoformat() if date else None, "expected": day["expected"],
            "starters": starters,
            "bench": [{"player_id": b, "name": ctx.proj[b].name, "projected": projected[b]} for b in day["bench"]],
            "no_game": row(pid for pid in roster if not has_game[pid]),
            "out": row(pid for pid in idle if pid not in over),  # his team plays without him
            "played": row(pid for pid in idle if pid in over),  # his game today is over
        })
    return out


def team_report(ctx: AnalysisContext, team_id: int, league: dict[int, WindowResult],
                season: dict[int, WindowResult] | None = None) -> dict:
    """Weak spots, add/drop moves and streaming. ``league`` and ``season`` as in diagnose()."""
    base = league[team_id]
    season = season or season_windows(ctx, league)
    return {
        "weaknesses": diagnose(ctx, team_id, base, league, season),
        "moves": add_drop_moves(ctx, team_id, base, league=season),
        "streaming": streaming_moves(ctx, team_id),
    }
