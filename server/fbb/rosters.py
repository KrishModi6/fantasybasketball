"""Who a team plays with for the rest of the season: waiver pickups, and the rule that keeps streamers out of it.

A manager streams a roster spot: picks a player up for a few of his games and moves on. Projecting whoever holds
the spot today through April would move a team's rest-of-season numbers every time that happens, and it isn't how
the spot will be used. So a player counts for the current matchup, whoever he is, and from the next one on

  * a player who projects below a typical pickup who plays his position counts as that pickup
  * an open spot counts as a typical pickup
  * so does an open IR slot, but only while somebody on the team is out: a full roster nearly always has somebody
    hurt (HURT_LATER in fbb/context.py), who makes room for one more. An injured player who sits in the slot takes
    that away, so he isn't free, and one worth less than a pickup counts as one too

"Typical" is the best healthy free agent by rest-of-season value after the top FA_SKIP. Every team is measured
against the same list, since this is what a spot is worth and not a claim on one player. Rest-of-season ratings,
playoff odds and trades all use it (``season_windows``), so a trade is never credited with what waivers could do
anyway. This week's matchups and the add/drop advice use the roster exactly as it is.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .constants import IR_STATUSES
from .context import AnalysisContext, WindowResult
from .valuation import healthy_free_agents

# The very best free agents go fast on waivers, and in a 10-team league the top one projects about as well as the
# median rostered player, which made giving away two or three players for one look almost free.
FA_SKIP = 2


@dataclass
class SeasonRoster:
    """A roster for AnalysisContext.project_window, with the days players come and go."""
    roster: list[str]
    leaves: dict[str, int] = field(default_factory=dict)
    joins: dict[str, int] = field(default_factory=dict)
    spots: list[tuple[str, str]] = field(default_factory=list)  # (player, the pickup his spot counts as)
    fills: list[str] = field(default_factory=list)  # the pickups open spots count as
    spare: list[str] = field(default_factory=list)  # pickups there's room for only while a teammate is on IR

    def key(self) -> tuple:
        return frozenset(self.roster), frozenset(self.leaves.items()), frozenset(self.joins.items())


def pickup_pool(ctx: AnalysisContext) -> list[str]:
    """Free agents a roster spot can get, best first: healthy ones after the top FA_SKIP."""
    return sorted(healthy_free_agents(ctx), key=lambda pid: -ctx.ros_value(pid))[FA_SKIP:]


def pickups(pool: list[str], roster: list[str], n: int) -> list[str]:
    """The next n free agents in the pool who aren't on the roster already."""
    have = set(roster)
    return [p for p in pool if p not in have][: max(n, 0)]


def next_matchup_day(ctx: AnalysisContext) -> int | None:
    """The first day after the current matchup, or None in the last one."""
    cur = ctx.s.current_matchup_period
    return min((d for d in ctx.days if ctx.day_to_mp.get(d, 0) > cur), default=None)


def ir_stash(ctx: AnalysisContext, team_id: int, roster: list[str], start: int, pickup: str | None) -> set[str]:
    """The players who hold no spot a healthy free agent could take today: those in the team's IR slots, and the injured
    who'd fill the slots left. A slot goes to whoever it gains the most. On the bench he'd cost what a pickup would have
    done until he's back, up to all he's worth himself."""
    on_ir = {e.player_id for e in ctx.s.team(team_id).roster if e.slot == "IR"} & set(roster)
    left = ctx.s.settings.roster_slots.get("IR", 0) - len(on_ir)
    hurt = [p for p in roster if p not in on_ir and ctx.s.players[p].injury_status in IR_STATUSES]
    if left <= 0 or not hurt:
        return on_ir

    def pickup_from(day: float) -> float:
        return ctx.ros_value(pickup, day) if pickup is not None and day != math.inf else 0.0

    def gain(p: str) -> float:
        return min(ctx.ros_value(p, start), pickup_from(start)) - pickup_from(max(ctx.back_on(p), start))

    return on_ir | set(sorted(hurt, key=lambda p: (-gain(p), -ctx.ros_value(p, start)))[:left])


def season_roster(ctx: AnalysisContext, team_id: int, roster: list[str], pool: list[str] | None = None) -> SeasonRoster:
    """``roster`` with its open spots, open IR slots and below-pickup players counted as typical pickups from the next
    matchup on."""
    out = SeasonRoster(list(roster))
    start = next_matchup_day(ctx)
    if start is None:
        return out
    free = pickups(pickup_pool(ctx) if pool is None else pool, roster, len(ctx.proj))
    out.fills = free[: max(ctx.roster_capacity(team_id, roster) - len(roster), 0)]
    free = free[len(out.fills):]
    stashed = ir_stash(ctx, team_id, roster, start, free[0] if free else None)
    held = [p for p in roster if p not in stashed]
    for p in sorted(held, key=lambda p: ctx.ros_value(p, start)):
        value = ctx.ros_value(p, start)
        own = ctx.mask[p] & ~ctx.flex_mask if value else 0  # someone who's done for the season leaves no position to fill
        fa = next((f for f in free if ctx.ros_value(f, start) > value and (not own or own & ctx.mask[f])), None)
        if fa is None:
            if free and ctx.ros_value(free[0], start) <= value:
                break  # nobody left on the wire beats him, or anyone better than him
            continue
        free.remove(fa)
        out.spots.append((p, fa))
        out.leaves[p] = start
    # In 1,418 cases of an injured player in the slot, this made the better choice for the lineup 95% of the time.
    for p in sorted(stashed, key=lambda p: ctx.ros_value(p, start)):
        if not free or ctx.ros_value(free[0], start) <= ctx.ros_value(p, start):
            break
        out.spare.append(free.pop(0))
        out.spots.append((p, out.spare[-1]))
        out.leaves[p] = start
    filled = min(len(roster) + len(out.fills), ctx.roster_capacity(team_id, roster))  # a team over its limit drops down to it
    out.spare += free[: max(sum(ctx.s.settings.roster_slots.values()) - filled, 0)]
    out.joins = {fa: start for fa in [*out.fills, *(fa for _, fa in out.spots), *out.spare]}
    out.roster += list(out.joins)
    return out


def season_window(ctx: AnalysisContext, team_id: int, r: SeasonRoster, days: list[int] | None = None) -> WindowResult:
    return ctx.project_window(r.roster, days, team_id=team_id, leaves=r.leaves, joins=r.joins)


def season_windows(ctx: AnalysisContext, as_is: dict[int, WindowResult] | None = None) -> dict[int, WindowResult]:
    """Every team's rest of season under the rule above. ``as_is``: windows already projected with the rosters
    exactly as they are, reused for teams it changes nothing for."""
    pool = pickup_pool(ctx)
    out = {}
    for t in ctx.s.teams:
        r = season_roster(ctx, t.id, ctx.team_roster(t.id), pool)
        out[t.id] = as_is[t.id] if as_is and not r.joins else season_window(ctx, t.id, r)
    return out
