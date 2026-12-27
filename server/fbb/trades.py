"""Trade evaluation and search.

A trade is judged by what it does to each team's *lineup-adjusted* rest-of-
season output, not by summing player values: the day-by-day optimal lineup
simulation captures positional fit, schedule overlap (two players whose games
collide can't both start), bench depth, and the roster spot a 2-for-1 frees
(filled from free agents) or costs (the weakest player is dropped).

A trade is never credited with what waivers could do anyway: before and after
it, every roster spot is worth at least a typical pickup from the next matchup
on (fbb/rosters.py), so packing two or three streamers into a deal for one good
player buys nothing. The odds "before" a trade are the ones Rankings shows.

Points leagues measure output in fantasy points. Category leagues measure it in categories won a week
against the rest of the league (strength.AllPlay), so piling onto a category a team already wins is worth
little and closing a gap is worth a lot.

Each side is judged on its own. The label comes from the chance its real change turns out a gain
(fbb/uncertainty.py), and only when the change is big enough to matter: a projected gain inside the noise is
called a fair trade, whichever way it points.

The finders first compare the players changing hands. They value production above waivers, give more
weight to top players, and account for injuries without giving a player extra trade value for a busier
schedule. Packages must be comparable on projections and on season averages. The lineup simulation
then checks how each plausible package fits both teams on those same views (SeenContext).
"""

from __future__ import annotations

import math
import threading
from collections import Counter, OrderedDict
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass, field, replace
from datetime import timezone
from itertools import combinations, permutations

import numpy as np

from .boxscore import STATS
from .context import AnalysisContext, WindowResult
from .rosters import FA_SKIP, SeasonRoster, pickup_pool, pickups, season_roster, season_window, season_windows
from .schedule import date_of
from .strength import N_SIMS, NEAR_WEEKS, AllPlay, MatchupModel, simulate_season
from .uncertainty import Z80, chance_of_gain, change_sd, grade, verdict_of
from .valuation import player_values, replacement_fp

# A smaller change than this is a fair trade however sure it is: 1% of rest-of-season points, or in a category
# league a tenth of a category a week. Either moves the chance of winning an average week by about 2.5 points.
ADVANTAGE_PCT = 0.01
ADVANTAGE_CATEGORIES = 0.1
CATEGORY_MOVE = 0.03  # a category is called improved or weakened when its weekly win chance moves this much
DROP_CHOICES = 3  # how many of its weakest players a team over its limit considers dropping
FEW_GAMES = 10  # with fewer games this season than this, a player's projection still leans on the preseason
# Trade finder shortlist, tuned on a 10-team demo league: these give each team a full list of
# suggestions from about 6 partners in every package size, while keeping each team's best deal.
PARTNER_LOSS_WEIGHT = 1.5  # how much the quick score counts the partner's raw-value loss
# Share of a 0.4% loss (or of min_partner_pct, if larger) that the quick score treats as free (_slack). At 0
# it shortlisted only swaps of equal raw value, which the simulation scores near 0 for both sides (the best
# 2-for-2 gained 0.45 pts/week, 3-for-3 0.35); at 0.8 they gain about 4. At 1 more land just past the line.
PARTNER_SLACK = 0.8
TOP_SHARE = 0.25  # share of the shortlist taken straight from the top quick scores
EVEN_SIZES = frozenset({(1, 1), (2, 2)})  # the default: the same number of players each way
# Three-team rotations fully simulated per search: each runs three lineup windows (about 15 ms), so 120 take
# about 2 s on a 10-team league, which reaches the best rotation with most partner pairs.
THREE_TEAM_CANDIDATES = 120
# A season average over a few games says little, so the seen FP/G blends in this many games of Courtside's
# projection: a player 1 game in at -2.0 FP/G and projected 30 is seen at 24.7, one 18 games in at 36.4 and
# projected 40.9 at 37.4. Someone who hasn't played this season is seen at his projection.
SEEN_PRIOR_GAMES = 5
# The best player a team sends has to come back with one at least this close to him (as a share of his seen
# FP/G): managers judge a deal by its best player first, so one giving up a 46 FP/G player for two at 39 and 35
# says no, whatever games left and a freed roster spot add up to on paper.
STAR_GAP = 0.10
# Package value uses a premium for scarce production. The smaller package must carry at least this
# share of the larger one's value in each view.
PACKAGE_VALUE_POWER = 1.35
MIN_PACKAGE_SHARE = 0.72
# What a suggestion may cost the other team (fraction of rest-of-season output), on Courtside's projection and on
# the season numbers they see: nothing. A suggestion has to be one Courtside thinks is fair to them too.
MIN_PARTNER_PCT = 0.0
# What a suggestion has to gain the team asking. In the trade backtest a smaller projected gain was a coin flip: 54% of
# them came true in points leagues and 49% in category leagues.
MIN_GAIN_PCT = 0.003
# A close alternative must improve the requesting team and narrowly miss the partner's lineup threshold.
CLOSEST_MARGIN = 0.004


def seen_fp_pg(pr) -> float:
    """The FP/G another manager sees for a player: his season average, blended with the projection while the
    sample is small (SEEN_PRIOR_GAMES)."""
    gp = pr.games_played or 0
    if not gp or pr.season_fp_pg is None:
        return pr.fp_pg
    return (gp * pr.season_fp_pg + SEEN_PRIOR_GAMES * pr.fp_pg) / (gp + SEEN_PRIOR_GAMES)


class SeenContext(AnalysisContext):
    """The league as a league-mate sees it on ESPN: each player at his seen FP/G (seen_fp_pg), with none of the
    projection's adjustments to come (no rookie climb, opening or return dip, or teammate boost). Who plays
    when, injuries, positions, schedules and roster limits are the same as in ``ctx``, so the same trade math
    runs on the numbers the other manager trusts. Points leagues only."""

    def __init__(self, ctx: AnalysisContext):
        super().__init__(ctx.s, {pid: replace(pr, fp_pg=seen_fp_pg(pr), climb=0.0) for pid, pr in ctx.proj.items()})
        self._pplay = ctx._pplay  # availability doesn't depend on FP/G: share it rather than work it out again

    def form(self, pid: str) -> dict[int, float]:
        return {}


@dataclass
class TradeSide:
    team_id: int
    team_name: str
    gives: list[str]
    receives: list[str]
    auto_drops: list[str] = field(default_factory=list)
    auto_adds: list[str] = field(default_factory=list)
    # Free agents the team's open spots count as from the next matchup on, with or without the trade.
    open_spot_adds: list[str] = field(default_factory=list)
    # [player, free agent]: players in the trade (or dropped for it) who project below a typical pickup, so their
    # spot counts as that pickup from the next matchup on
    counted_as_pickups: list[list[str]] = field(default_factory=list)
    # [player, injured player, ISO date]: dropped when the injured player comes back with no room for him, a
    # drop the trade causes (one the team faced anyway isn't listed)
    return_drops: list[list[str]] = field(default_factory=list)
    before_ros: float = 0.0
    after_ros: float = 0.0
    delta_ros: float = 0.0
    delta_pct: float = 0.0
    delta_per_week: float = 0.0
    # Against the roster exactly as it is, held all season.
    delta_vs_roster_per_week: float = 0.0
    delta_this_week: float = 0.0
    delta_playoffs: float = 0.0
    raw_value_delta: float = 0.0
    before_playoff_odds: float | None = None
    after_playoff_odds: float | None = None
    before_title_odds: float | None = None
    after_title_odds: float | None = None
    unit: str = "points"  # what before_ros to delta_playoffs are in: "points", or "categories" won
    # Who joins and leaves the roster in the comparison, pickups and drops included.
    incoming: list[str] = field(default_factory=list)
    outgoing: list[str] = field(default_factory=list)
    delta_near_per_week: float = 0.0  # over the next NEAR_WEEKS weeks
    before_win: float | None = None  # chance of winning an average week against an average team in the league
    after_win: float | None = None
    # How sure the change is: its standard deviation, an 80% range, and the chance it's a gain at all.
    delta_sd_per_week: float = 0.0
    range_low_per_week: float = 0.0
    range_high_per_week: float = 0.0
    p_gain: float = 0.5
    grade: str = "fair"
    verdict: str = "neutral"  # the grade in three steps: advantageous, neutral, disadvantageous
    # Points leagues: weekly points gained or lost through each scoring stat. Category leagues: each category's
    # chance of being won in an average week before and after.
    stats: list[dict] = field(default_factory=list)
    categories: list[dict] = field(default_factory=list)
    reason: str = ""
    advantages: list[str] = field(default_factory=list)
    disadvantages: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    # The same trade on the season numbers ESPN shows (SeenContext); None in a category league.
    seen_delta_pct: float | None = None
    seen_delta_per_week: float | None = None
    seen_before_ros: float | None = None
    seen_after_ros: float | None = None


def apply_trade(ctx: AnalysisContext, team_id: int, gives: list[str], receives: list[str], pool: list[str] | None = None,
                pick: Callable[[list[str], list[str]], str] | None = None) -> tuple[list[str], list[str], list[str]]:
    """New roster after the trade, respecting roster size.

    Over the limit, ``pick`` chooses who goes from the roster and its droppable players, weakest first (the weakest,
    without it). An open spot takes the extra player first, and a spot the trade frees is filled from free agents.
    An injured player the team gets goes in an empty IR slot, where he holds no spot. A team that already carries more
    players than its slots allow isn't charged a drop for it by the trade. Returns the roster, the players dropped and
    the free agents picked up because of the trade.
    """
    pool = pickup_pool(ctx) if pool is None else pool
    base = ctx.team_roster(team_id)
    limit = ctx.roster_capacity(team_id, base)
    over, open_before = max(len(base) - limit, 0), max(limit - len(base), 0)
    roster = [p for p in base if p not in gives] + list(receives)
    drops = []
    while len(roster) > (room := ctx.roster_capacity(team_id, roster)) + over:
        # Dropping an injured player who can sit in an IR slot frees no spot.
        cands = sorted((p for p in roster if p not in receives
                        and ctx.roster_capacity(team_id, [q for q in roster if q != p]) == room), key=ctx.ros_value)
        if not cands:
            raise ValueError("That's more players than the team's roster can hold")
        drops.append(pick(roster, cands) if pick is not None and len(cands) > 1 else cands[0])
        roster.remove(drops[-1])
    adds = pickups(pool, roster, ctx.roster_capacity(team_id, roster) - len(roster) - open_before)
    return roster + adds, drops, adds


def trades_closed(ctx: AnalysisContext) -> bool:
    """Whether the league's trade deadline has passed, as of the data."""
    deadline, now = ctx.s.settings.trade_deadline, ctx.s.fetched_at
    if deadline is None or now is None:
        return False
    aware = lambda x: x if x.tzinfo else x.replace(tzinfo=timezone.utc)  # noqa: E731
    return aware(now) > aware(deadline)


def _change_pct(change: float, before: float) -> float:
    """A change as a share of what the team had. From nothing, any gain counts as a whole one."""
    return change / before if before else float(change > 0)


def _weeks(ctx: AnalysisContext) -> float:
    return max(1.0, len(ctx.days) / 7)


def _iso(ctx: AnalysisContext, day: int) -> str:
    d = date_of(ctx.s, day)
    return d.isoformat() if d else ""


def _material(side: TradeSide) -> bool:
    """Whether a side's change is big enough to matter, however sure it is."""
    if side.unit == "categories":
        return abs(side.delta_per_week) >= ADVANTAGE_CATEGORIES
    return abs(side.delta_pct) >= ADVANTAGE_PCT


def _amount(side: TradeSide, x: float, sign: bool = True) -> str:
    """A weekly amount in the side's unit."""
    if side.unit == "categories":
        return f"{x:{'+' if sign else ''},.2f} categories a week"
    return f"{x:{'+' if sign else ''},.1f} pts/week"


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def judge(side: TradeSide, ctx: AnalysisContext) -> TradeSide:
    """Fills in what a side's numbers say: its label, why, and the case for and against."""
    material = _material(side)
    side.grade = grade(side.p_gain, material)
    side.verdict = verdict_of(side.grade)
    side.range_low_per_week = side.delta_per_week - Z80 * side.delta_sd_per_week
    side.range_high_per_week = side.delta_per_week + Z80 * side.delta_sd_per_week
    better = side.delta_ros > 0
    odds = f"{max(side.p_gain, 1 - side.p_gain):.0%} likely to {'help' if better else 'hurt'}"
    change = f"{_amount(side, side.delta_per_week)} for the rest of the season"
    if side.grade != "fair":
        side.reason = f"{change[0].upper()}{change[1:]}, and {odds} once injuries and form play out."
    elif not material:
        line = (f"{ADVANTAGE_CATEGORIES:.1f} categories a week" if side.unit == "categories"
                else f"{ADVANTAGE_PCT:.0%} of rest-of-season points")
        side.reason = f"The change is under {line} either way ({_amount(side, side.delta_per_week)}), too small to matter."
    else:
        side.reason = (f"Projects {_amount(side, side.delta_per_week)}, but that's within the uncertainty of the players "
                       f"involved: only {odds}.")

    good, bad = [], []
    if material:
        (good if better else bad).append(f"{_amount(side, side.delta_per_week)} over the rest of the season ({side.delta_pct:+.1%})")
    if side.unit == "categories":
        for change_kind, bucket in (("gained", good), ("improved", good), ("lost", bad), ("weakened", bad)):
            rows = [f"{c['category']} ({c['before']:.0%} to {c['after']:.0%})" for c in side.categories if c["change"] == change_kind]
            if rows:
                what = {"gained": "Becomes a favorite in", "improved": "Stronger in", "lost": "No longer a favorite in",
                        "weakened": "Weaker in"}[change_kind]
                bucket.append(f"{what} {_names(rows)}")
    else:
        for bucket, rows in ((good, [r for r in side.stats if r["delta_per_week"] >= 3]),
                             (bad, [r for r in side.stats if r["delta_per_week"] <= -3])):
            if rows:
                # A stat that costs points (turnovers, missed shots) helps by going down.
                costs = lambda r: ctx.scoring.points.get(r["stat"], 0.0) < 0  # noqa: E731
                bucket.append(f"{'Gains' if bucket is good else 'Loses'} points from " + _names(
                    [f"{('fewer ' if bucket is good else 'more ') if costs(r) else ''}{r['stat']} ({r['delta_per_week']:+.0f} a week)"
                     for r in rows[:3]]))
    floor = 0.05 if side.unit == "categories" else 3.0
    near, ros = side.delta_near_per_week, side.delta_per_week
    if abs(near) >= floor and near * ros < 0:
        (good if near > 0 else bad).append(f"{'Helps' if near > 0 else 'Hurts'} at first ({_amount(side, near)} over the next "
                                           f"{NEAR_WEEKS} weeks), before the rest of the season turns the other way")
    if side.before_title_odds is not None and abs(side.after_title_odds - side.before_title_odds) >= 0.01:
        up = side.after_title_odds > side.before_title_odds
        (good if up else bad).append(f"Title odds {side.before_title_odds:.0%} to {side.after_title_odds:.0%}")
    if side.auto_drops:
        bad.append(f"Has to drop {_names([ctx.proj[p].name for p in side.auto_drops])} to make room")
    side.advantages, side.disadvantages = good, bad

    side.risks = []
    for pid in side.receives:
        pr = ctx.proj[pid]
        if pr.games_lost >= 1:
            side.risks.append(f"{pr.name} {pr.absence()}")
        elif pr.availability < 0.7:
            side.risks.append(f"{pr.name} projects to play {pr.availability:.0%} of his team's games")
        if (pr.games_played or 0) < FEW_GAMES:
            side.risks.append(f"{pr.name} has played {pr.games_played} game{'' if pr.games_played == 1 else 's'} this season, "
                              "so his projection still leans on the preseason")
        elif pr.recent_fp_pg is not None and pr.season_fp_pg and abs(pr.recent_fp_pg - pr.fp_pg) >= 0.15 * pr.fp_pg:
            hot = pr.recent_fp_pg > pr.fp_pg
            side.risks.append(f"{pr.name} has been {'above' if hot else 'below'} his projection lately ({pr.recent_fp_pg:.1f} against "
                              f"{pr.fp_pg:.1f} FP/G), and streaks like that mostly fade")
    return side


class TradeEvaluator:
    WINDOW_CACHE = 512  # projected rosters kept between evaluations

    def __init__(self, ctx: AnalysisContext, base_results: dict[int, WindowResult] | None = None):
        """``base_results``: the league's season_windows, if they've been worked out already."""
        self.ctx = ctx
        self.base = base_results or season_windows(ctx)
        self.values = player_values(ctx)
        self.pool = pickup_pool(ctx)
        self.replacement = ctx.ros_value(self.pool[0]) if self.pool else 0.0  # what a pickup is worth
        self._rosters: dict[int, SeasonRoster] = {}
        self._windows: OrderedDict[tuple, WindowResult] = OrderedDict()
        self._base_sim: dict | None = None
        self._completed: dict[tuple, dict] = {}  # finished trades, scored once per set of league data
        self._seen: TradeEvaluator | None = None  # the same league on the season numbers (seen()), built once
        self._market: _PackageValues | None = None
        self._yard: AllPlay | None = None
        self._per_value: float | None = None
        # Each player's seen FP/G, for the finder; None in a category league.
        self.seen_fp = {pid: seen_fp_pg(pr) for pid, pr in ctx.proj.items()} if ctx.is_points else None
        # One evaluator serves every request for a league, from several threads at once (the trade pages, the
        # board refresh, the assistant): the caches above are read and changed under this lock.
        self._lock = threading.RLock()
        cur = ctx.s.current_matchup_period
        self.this_week = ctx.matchup_days(cur)
        reg = ctx.s.settings.regular_season_matchups
        self.playoff_mps = [mp for mp in ctx.remaining_mps() if mp > reg]

    def seen(self) -> TradeEvaluator | None:
        """An evaluator for the same league on the numbers another manager sees (SeenContext); None in a
        category league, or when this one already is that view."""
        if not self.ctx.is_points or isinstance(self.ctx, SeenContext):
            return None
        with self._lock:
            if self._seen is None:
                self._seen = TradeEvaluator(SeenContext(self.ctx))
            return self._seen

    def yard(self) -> AllPlay:
        """Every team's comparison roster, week by week: what a changed roster is measured against."""
        with self._lock:
            if self._yard is None:
                self._yard = AllPlay(self.ctx, self.base)
                self._per_value = 1.0 if self.ctx.is_points else self._yard.per_value()
            return self._yard

    def baseline(self, team_id: int) -> SeasonRoster:
        """What a trade is compared with: the team's roster for the rest of the season (self.base has its window)."""
        with self._lock:
            if team_id not in self._rosters:
                self._rosters[team_id] = season_roster(self.ctx, team_id, self.ctx.team_roster(team_id), self.pool)
            return self._rosters[team_id]

    def package_values(self) -> _PackageValues:
        with self._lock:
            if self._market is None:
                self._market = _PackageValues(self)
            return self._market

    def _window(self, team_id: int, r: SeasonRoster) -> WindowResult:
        # Keyed by team too: who can stay in an IR slot depends on whose slot he's in.
        key = (team_id, *r.key())
        with self._lock:
            hit = self._windows.get(key)
            if hit is not None:
                self._windows.move_to_end(key)
                return hit
        window = season_window(self.ctx, team_id, r)  # outside the lock: other searches go on
        with self._lock:
            self._windows[key] = window
            self._windows.move_to_end(key)
            while len(self._windows) > self.WINDOW_CACHE:
                self._windows.popitem(last=False)
        return window

    def base_sim(self) -> dict:
        with self._lock:
            if self._base_sim is None:
                self._base_sim = simulate_season(self.ctx, MatchupModel(self.ctx, self.base))
            return self._base_sim

    def _side(self, team_id: int, gives: list[str], receives: list[str], pool: list[str], wait: bool = False,
              going: Collection[str] = ()) -> tuple[TradeSide, SeasonRoster]:
        """One team's side of a trade, and the roster it plays the season out with. ``wait``: everyone changes teams tomorrow.
        ``going``: who the team drops for it, when that's been settled."""
        ctx = self.ctx
        own = ctx.team_roster(team_id)

        def settle(roster: list[str]) -> SeasonRoster:
            r = season_roster(ctx, team_id, roster, pool)
            if wait:
                tomorrow, out = ctx.s.current_period + 1, [p for p in own if p not in roster]
                r.roster += out
                r.leaves |= dict.fromkeys(out, tomorrow)
                r.joins |= {p: tomorrow for p in roster if p not in own}
            return r

        def left_with(roster: list[str], drop: str) -> float:
            """What the team would win with him gone: points, or categories."""
            w = self._window(team_id, settle([p for p in roster if p != drop]))
            return w.mean if ctx.is_points else float(self.yard().categories(team_id, w).sum())

        # The lowest season value isn't always the one a team misses least: positions, schedules and categories count too.
        roster, drops, adds = apply_trade(ctx, team_id, gives, receives, pool, pick=lambda roster, cands: next(
            (p for p in going if p in cands), None) or max(cands[:DROP_CHOICES], key=lambda p: left_with(roster, p)))
        settled, gone = settle(roster), [p for p in own if p not in roster]
        after = self._window(team_id, settled)
        baseline, before = self.baseline(team_id), self.base[team_id]
        if not (gives and receives):
            # A player it gets for nothing can be dropped again, and one it gives away for nothing it could have dropped.
            change = after.mean - before.mean if ctx.is_points else (
                self.yard().categories(team_id, after).sum() - self.yard().categories(team_id, before).sum())
            if change < 0 if receives else change > 0:
                settled, after, gone = baseline, before, []
        moved = {*gives, *receives, *drops}
        spots = [[p, fa] for p, fa in dict(baseline.spots + settled.spots).items() if p in moved]
        # Drops when an injured player comes back that the trade causes: one the team faced anyway isn't news. They're
        # worked out on the players it would really have, not the pickups its spots count as.
        anyway = ctx.roster_cuts(team_id, own)
        return_drops = [[p, back or "", _iso(ctx, day)]
                        for p, (day, back) in sorted(ctx.roster_cuts(team_id, roster).items(), key=lambda x: x[1][0])
                        if anyway.get(p, (None,))[0] != day]
        side = TradeSide(team_id=team_id, team_name=ctx.s.team(team_id).name, gives=list(gives),
                         receives=list(receives), auto_drops=drops, auto_adds=adds, open_spot_adds=baseline.fills,
                         counted_as_pickups=spots, return_drops=return_drops)
        side.incoming = [p for p in settled.roster if p not in baseline.roster]
        side.outgoing = [p for p in baseline.roster if p in gone or p not in settled.roster]
        side.raw_value_delta = (sum(self.values[p]["ros_value"] for p in receives + adds)
                                - sum(self.values[p]["ros_value"] for p in gives + drops))
        as_is = self._window(team_id, SeasonRoster(own))
        if ctx.is_points:
            self._points_change(side, before, after, as_is)
        else:
            self._category_change(side, before, after, as_is)
        moved = [(p, before) for p in side.outgoing] + [(p, after) for p in side.incoming]
        sd = change_sd((w.points.get(p, 0.0) * self._per_value, w.starts.get(p, 0.0), self._game_sd(p)) for p, w in moved)
        # Over the same weeks as delta_per_week: a category league counts matchups, and a two-week one once.
        side.delta_sd_per_week = sd / (_weeks(ctx) if ctx.is_points else max(len(self.yard().mps), 1))
        side.p_gain = chance_of_gain(side.delta_ros, sd)
        return judge(side, ctx), settled

    def _game_sd(self, pid: str) -> float:
        """How much one of his games swings around his average, in the unit trades are measured in."""
        pr = self.ctx.proj[pid]
        if self.ctx.is_points:
            return pr.fp_sd
        return self.ctx.value_pg[pid] * self._per_value * pr.fp_sd / max(pr.fp_pg, 1.0)

    def _points_change(self, side: TradeSide, before: WindowResult, after: WindowResult, as_is: WindowResult) -> None:
        ctx = self.ctx
        weeks = _weeks(ctx)
        week = lambda w, mp: w.by_mp.get(mp, [0.0, 0.0])[0]  # noqa: E731
        side.before_ros, side.after_ros = before.mean, after.mean
        side.delta_ros = after.mean - before.mean
        side.delta_pct = _change_pct(side.delta_ros, before.mean)
        side.delta_per_week = side.delta_ros / weeks
        side.delta_vs_roster_per_week = (after.mean - as_is.mean) / weeks
        side.delta_playoffs = sum(week(after, mp) - week(before, mp) for mp in self.playoff_mps)
        near = self.yard().mps[:NEAR_WEEKS]
        days = sum(len(ctx.matchup_days(mp)) for mp in near)
        side.delta_near_per_week = sum(week(after, mp) - week(before, mp) for mp in near) / max(days / 7, 1e-9) if days else 0.0
        if self.this_week:
            cur = ctx.s.current_matchup_period
            side.delta_this_week = week(after, cur) - week(before, cur)
        was, now = ctx.scoring.breakdown(before.stats), ctx.scoring.breakdown(after.stats)
        side.stats = sorted(({"stat": k, "delta_per_week": (now[k] - was[k]) / weeks} for k in now),
                            key=lambda r: -abs(r["delta_per_week"]))

    def _category_change(self, side: TradeSide, before: WindowResult, after: WindowResult, as_is: WindowResult) -> None:
        """The same in a category league: categories won a week against the rest of the league."""
        ctx, yard = self.ctx, self.yard()
        side.unit = "categories"
        was, now, plain = (yard.categories(side.team_id, w) for w in (before, after, as_is))
        if not len(was):
            return
        gain = (now - was).sum(axis=1)
        side.before_ros, side.after_ros = float(was.sum()), float(now.sum())
        side.delta_ros = float(gain.sum())
        side.delta_pct = _change_pct(side.delta_ros, side.before_ros)
        side.delta_per_week = float(gain.mean())
        side.delta_vs_roster_per_week = float((now - plain).sum(axis=1).mean())
        side.delta_near_per_week = float(gain[:NEAR_WEEKS].mean())
        playoffs = np.array([mp in self.playoff_mps for mp in yard.mps])
        side.delta_playoffs = float(gain[playoffs].sum())
        if self.this_week and yard.mps[0] == ctx.s.current_matchup_period:
            side.delta_this_week = float(gain[0])
        weeks = _weeks(ctx)
        totals = [yard.mm.scale.values(np.array([w.stats.get(k, 0.0) for k in STATS]))[0] for w in (before, after)]
        for i, c in enumerate(ctx.scoring.categories):
            a, b = float(was[:, i].mean()), float(now[:, i].mean())
            change = ("gained" if a < 0.5 <= b and b - a >= CATEGORY_MOVE else "lost" if b < 0.5 <= a and a - b >= CATEGORY_MOVE
                      else "improved" if b - a >= CATEGORY_MOVE else "weakened" if a - b >= CATEGORY_MOVE else "steady")
            per = 1.0 if yard.mm.scale.ratio[i] else weeks
            side.categories.append({"category": c, "before": a, "after": b, "delta": b - a, "change": change,
                                    "before_total": float(totals[0][i]) / per, "after_total": float(totals[1][i]) / per})

    def _locked(self, sends: dict[int, dict[str, int]], sides: Collection[TradeSide] = ()) -> list[str]:
        """The players in a trade, or dropped for it, whose game today has started. ESPN locks them until tomorrow."""
        players = [p for out in sends.values() for p in out] + [p for s in sides for p in s.auto_drops]
        return [p for p in dict.fromkeys(players) if self.ctx.started(p)]

    def _trade_sides(self, teams: list[int], sends: dict[int, dict[str, int]], receives: dict[int, list[str]],
                     drops: dict[int, list[str]] | None = None) -> tuple[list[TradeSide], dict[int, SeasonRoster]]:
        """Every team's side of a trade, and the roster it plays the season out with. A free agent one of them signs for a spot
        the trade opens isn't there for the others. A trade moves everyone in it at once, so when one of them is locked they
        all change teams tomorrow: otherwise one team would have both of tonight's games, and the other neither. ``drops``:
        who each team drops for it, one of them locked."""
        wait = drops is not None or bool(self._locked(sends))
        claimed: set[str] = set()
        by_team, rosters = {}, {}
        for t in sorted(teams):
            pool = [p for p in self.pool if p not in claimed] if claimed else self.pool
            by_team[t], rosters[t] = self._side(t, list(sends[t]), receives[t], pool, wait, (drops or {}).get(t, ()))
            claimed.update(by_team[t].auto_adds)
        sides = [by_team[t] for t in teams]
        if not wait and self._locked(sends, sides):
            return self._trade_sides(teams, sends, receives, {s.team_id: s.auto_drops for s in sides})
        return sides, rosters

    def evaluate(self, team_a: int, team_b: int, a_gives: list[str], b_gives: list[str], with_sim: bool = True) -> dict:
        return self.evaluate_multi({team_a: {p: team_b for p in a_gives}, team_b: {p: team_a for p in b_gives}}, with_sim)

    def evaluate_multi(self, sends: dict[int, dict[str, int]], with_sim: bool = True) -> dict:
        """A trade between two or three teams: sends[team] maps each player it gives to the team that gets him."""
        ctx = self.ctx
        teams = list(sends)
        if not 2 <= len(teams) <= 3:
            raise ValueError("a trade is between two or three teams")
        bad = [p for t, out in sends.items() for p in out if p not in set(ctx.team_roster(t))]
        if bad:
            raise ValueError(f"players not on the giving roster: {', '.join(bad)}")
        if not any(sends.values()):
            raise ValueError("a trade needs at least one player")
        for t, out in sends.items():
            for p, to in out.items():
                if to == t or to not in sends:
                    raise ValueError(f"{ctx.s.players[p].name} has to go to another team in the trade")
        receives = {t: [p for out in sends.values() for p, to in out.items() if to == t] for t in teams}
        idle = [ctx.s.team(t).name for t in teams if not sends[t] and not receives[t]]
        if len(teams) > 2 and idle:
            raise ValueError(f"{', '.join(idle)} must send or get at least one player")
        sides, rosters = self._trade_sides(teams, sends, receives)
        seen = self.seen()
        if seen is not None:
            seen_sides, _ = seen._trade_sides(teams, sends, receives)
            for side, s in zip(sides, seen_sides):
                side.seen_delta_pct, side.seen_delta_per_week = s.delta_pct, s.delta_per_week
                side.seen_before_ros, side.seen_after_ros = s.before_ros, s.after_ros

        if with_sim:
            base = self.base_sim()
            after = {t: self._window(t, r) for t, r in rosters.items()}
            new = simulate_season(ctx, MatchupModel(ctx, {**self.base, **after}))
            yard = self.yard()
            for side in sides:
                side.before_win = yard.win_chance(side.team_id, self.base[side.team_id])
                side.after_win = yard.win_chance(side.team_id, after[side.team_id])
                side.before_playoff_odds = base[side.team_id]["playoff_odds"]
                side.after_playoff_odds = new[side.team_id]["playoff_odds"]
                side.before_title_odds = base[side.team_id]["title_odds"]
                side.after_title_odds = new[side.team_id]["title_odds"]
                judge(side, ctx)

        involved = list(dict.fromkeys([p for out in sends.values() for p in out]
                                      + [p for s in sides for p in s.auto_drops + s.auto_adds]))
        players = [self._player_row(pid) for pid in involved]
        return {
            "teams": teams,
            "moves": [{"player_id": p, "from_team": t, "to_team": to} for t, out in sends.items() for p, to in out.items()],
            "sides": [asdict(s) for s in sides],
            "players": players,
            "math": self._math(sides, sends, self._locked(sends, sides)),
            "summary": _summary(sides),
            "fairness": {**_fairness(sides), "reason": _balanced_reason(sides, ctx.proj, self.values)},
            "package_check": self.package_values().assess(sides),
            "adjusted": bool(ctx.s.overrides),  # scored with this league's projection overrides in it
            "closed": trades_closed(ctx),  # past the league's trade deadline: a what-if only
        }

    def evaluate_completed(self, sends: dict[int, dict[str, int]], with_sim: bool = True) -> dict:
        """A trade that has already gone through, scored on today's rosters.

        evaluate_multi needs each player on the team giving him, which a finished trade no longer has. So this
        scores sending everyone back and reads the result the other way round: what undoing the trade would
        cost a team is what the trade gave it. That's a different calculation from the analyzer's, and rosters
        and stats have moved on since the deal, so the result carries "completed" for whoever shows it to say so.
        """
        key = (with_sim, tuple((home, frozenset(out.items())) for home, out in sends.items()))
        with self._lock:
            if key in self._completed:
                return self._completed[key]
        undo: dict[int, dict[str, int]] = {t: {} for t in sends}
        for home, out in sends.items():
            for p, to in out.items():
                undo[to][p] = home
        ev = self.evaluate_multi(undo, with_sim)
        sides = [_reversed_side(TradeSide(**s), self.ctx) for s in ev["sides"]]
        fairness = {**_fairness(sides), "reason": _balanced_reason(sides, self.ctx.proj, self.values)}
        # The drops and pickups so far are what undoing would force, which isn't part of the trade.
        sides = [judge(replace(s, auto_drops=[], auto_adds=[], open_spot_adds=[], counted_as_pickups=[], return_drops=[]),
                       self.ctx) for s in sides]
        result = {
            **ev,
            "moves": [{"player_id": p, "from_team": t, "to_team": to} for t, out in sends.items() for p, to in out.items()],
            "sides": [asdict(s) for s in sides],
            "math": self._math(sides, sends),
            "summary": _summary(sides),
            "fairness": fairness,
            "completed": True,
        }
        with self._lock:
            self._completed[key] = result
        return result

    def _player_row(self, pid: str) -> dict:
        pr = self.ctx.proj[pid]
        v = self.values[pid]
        p = self.ctx.s.players[pid]
        return {
            "player_id": pid, "name": pr.name, "pro_team": pr.pro_team, "positions": pr.positions,
            "fantasy_team_id": p.fantasy_team_id, "fp_pg": pr.fp_pg, "fp_sd": pr.fp_sd,
            "ros_games": v["ros_games"], "ros_points": self.ctx.ros_points(pid), "vorp": v["vorp"],
            "injury_status": p.injury_status, "games_out": pr.games_out, "games_lost": pr.games_lost,
            "season_fp_pg": pr.season_fp_pg, "recent_fp_pg": pr.recent_fp_pg,
        }

    def _math(self, sides: list[TradeSide], sends: dict[int, dict[str, int]], locked: Collection[str] = ()) -> list[dict]:
        """How each side's numbers came about, in words. ``locked``: the players the trade has to wait for until tomorrow."""
        ctx = self.ctx
        steps = []
        waits = [f"{', '.join(ctx.proj[p].name for p in locked)} can't be moved until tomorrow, because ESPN locks a player "
                 "when his game starts. So the trade counts from tomorrow for everyone in it."] if locked else []
        raw = "points" if ctx.is_points else "value (every category, scaled by how much it swings)"
        for s in sides:
            name = s.team_name
            gave = sum(self.values[p]["ros_value"] for p in s.gives)
            got = sum(self.values[p]["ros_value"] for p in s.receives)
            lines = []
            if len(sides) > 2:  # with three teams, say who each player goes to and comes from
                out = [f"{ctx.proj[p].name} to {ctx.s.team(to).name}" for p, to in sends[s.team_id].items()]
                inc = [f"{ctx.proj[p].name} from {ctx.s.team(t).name}" for t, o in sends.items() for p, to in o.items()
                       if to == s.team_id]
                lines.append(f"Sends {', '.join(out) or 'nobody'}; gets {', '.join(inc) or 'nobody'}.")
            lines += [
                f"Receives {len(s.receives)} player{'' if len(s.receives) == 1 else 's'} worth {got:,.0f} projected ROS {raw} "
                f"({'FP/G' if ctx.is_points else 'value per game'} × expected games), gives {len(s.gives)} worth {gave:,.0f}: "
                f"raw {got - gave:+,.0f}.",
                *waits,
            ]
            named = lambda ps: ", ".join(f"{ctx.proj[p].name} ({self.values[p]['ros_value']:,.0f})" for p in ps)  # noqa: E731
            if s.open_spot_adds:
                lines.append(f"With or without the trade, its open roster spot counts as a typical pickup from the next matchup "
                             f"on, {named(s.open_spot_adds)}, so the trade isn't credited with a spot waivers can fill.")
            if s.auto_drops:
                lines.append(f"Roster is over the limit, so of its {DROP_CHOICES} lowest-value players the one it would miss "
                             f"least is dropped: {named(s.auto_drops)}.")
            for p, fa in s.counted_as_pickups:
                lines.append(f"{named([p])} projects below a typical pickup at his position, {named([fa])}, so he counts for "
                             "the current matchup and his roster spot counts as that pickup after it.")
            if s.auto_adds:
                lines.append(f"A roster spot opens and is filled from free agents (the best after the top {FA_SKIP}, who go "
                             f"fast on waivers): {named(s.auto_adds)}.")
            for p, back, day in s.return_drops:
                when = f"on {day}" if day else "today"
                who = f"When {ctx.proj[back].name} comes back {when}" if back else f"From {day or 'today'}"
                lines.append(f"{who}, the roster is a player over the limit, so its lowest-value player from then on goes, "
                             f"unless somebody else is on IR by then: {named([p])}. An injured player holds an IR slot only "
                             "while he's out.")
            over = f"Optimal daily lineups over the remaining {len(ctx.days)} days"
            if s.unit == "points":
                lines.append(f"{over}: {s.before_ros:,.0f} → {s.after_ros:,.0f} points ({s.delta_ros:+,.0f}, {s.delta_pct:+.1%}). "
                             "The gap between the raw and lineup-adjusted numbers is positional fit, schedule overlap and "
                             "bench depth.")
            else:
                weeks = max(len(self.yard().mps), 1)
                lines.append(f"{over}, each category against every other team: {s.before_ros / weeks:.2f} → "
                             f"{s.after_ros / weeks:.2f} categories won a week ({s.delta_per_week:+.2f}).")
                moved = [f"{c['category']} {c['before']:.0%} → {c['after']:.0%}" for c in s.categories if c["change"] != "steady"]
                if moved:
                    lines.append(f"Weekly chance of winning each category that moves: {', '.join(moved)}.")
            if not (s.gives and s.receives) and not s.delta_ros:
                lines.append("A player a team gets for nothing it can drop again, and one it gives away for nothing it could "
                             "have dropped, so that never counts as a loss or a gain.")
            if s.counted_as_pickups:
                lines.append(f"Against the roster exactly as it is, held all season: {_amount(s, s.delta_vs_roster_per_week)}. "
                             "Each team scores with its own lineup, so one side's loss isn't the other's gain.")
            if self.playoff_mps:
                lines.append(f"Fantasy-playoff weeks only: {s.delta_playoffs:+,.0f} points." if s.unit == "points" else
                             f"Fantasy-playoff weeks only: {s.delta_playoffs:+,.2f} categories.")
            if s.before_playoff_odds is not None:
                lines.append(f"Season simulation ({N_SIMS:,} runs): playoff odds {s.before_playoff_odds:.0%} → "
                             f"{s.after_playoff_odds:.0%}, title odds {s.before_title_odds:.0%} → {s.after_title_odds:.0%}.")
            lines.append(f"How sure: the players who move could turn out better or worse than projected, so the real change is "
                         f"80% likely to land between {_amount(s, s.range_low_per_week)} and {_amount(s, s.range_high_per_week)}. "
                         f"The chance it helps is {s.p_gain:.0%}.")
            lines.append(f"Verdict: {s.grade}. {s.reason}")
            steps.append({"team_id": s.team_id, "team_name": name, "lines": lines})
        return steps


def _summary(sides: list[TradeSide]) -> str:
    return " ".join(f"{s.team_name}: {_amount(s, s.delta_per_week)} ({s.grade})." for s in sides)


_REVERSED = {"gained": "lost", "lost": "gained", "improved": "weakened", "weakened": "improved", "steady": "steady"}


def _reversed_side(s: TradeSide, ctx: AnalysisContext) -> TradeSide:
    """One team's side of a trade read the other way round: what undoing it costs is what it gave."""
    pct = _change_pct(s.before_ros - s.after_ros, s.after_ros)
    seen_pct = None if s.seen_delta_pct is None else _change_pct(s.seen_before_ros - s.seen_after_ros, s.seen_after_ros)
    return judge(replace(
        s, gives=s.receives, receives=s.gives, incoming=s.outgoing, outgoing=s.incoming, before_ros=s.after_ros, after_ros=s.before_ros,
        delta_ros=-s.delta_ros, delta_pct=pct, delta_per_week=-s.delta_per_week,
        delta_vs_roster_per_week=-s.delta_vs_roster_per_week, delta_this_week=-s.delta_this_week,
        delta_playoffs=-s.delta_playoffs, raw_value_delta=-s.raw_value_delta,
        before_playoff_odds=s.after_playoff_odds, after_playoff_odds=s.before_playoff_odds,
        before_title_odds=s.after_title_odds, after_title_odds=s.before_title_odds,
        before_win=s.after_win, after_win=s.before_win, p_gain=1.0 - s.p_gain, delta_near_per_week=-s.delta_near_per_week,
        stats=[{**r, "delta_per_week": -r["delta_per_week"]} for r in s.stats],
        categories=[{**c, "before": c["after"], "after": c["before"], "delta": -c["delta"], "change": _REVERSED[c["change"]],
                     "before_total": c["after_total"], "after_total": c["before_total"]} for c in s.categories],
        seen_delta_pct=seen_pct, seen_before_ros=s.seen_after_ros, seen_after_ros=s.seen_before_ros,
        seen_delta_per_week=None if s.seen_delta_per_week is None else -s.seen_delta_per_week,
    ), ctx)


def _fairness(sides: list[TradeSide]) -> dict:
    # "balanced" whenever every side is a fair trade by its own label, even if every side moves the same way:
    # -0.1% and -0.2% is noise, not "lose-lose". Otherwise win-win, lose-lose, or name who comes out ahead.
    if all(s.verdict == "neutral" for s in sides):
        label = "balanced"
    elif all(s.delta_ros > 0 for s in sides):
        label = "-".join(["win"] * len(sides))
    elif all(s.delta_ros < 0 for s in sides):
        label = "-".join(["lose"] * len(sides))
    else:
        ahead = [s for s in sides if s.delta_ros > 0] or [max(sides, key=lambda s: s.delta_pct)]
        label = "favors " + " and ".join(s.team_name for s in ahead)
    # A rough acceptance likelihood for the other side(s): logistic in each partner's % change, on whichever
    # of Courtside's projection and the season numbers they see (worst_pct) is worse for them, and in a
    # three-team trade both partners have to say yes.
    accept = math.prod(1 / (1 + math.exp(-worst_pct(s) / 0.01)) for s in sides[1:])
    return {"label": label, "partner_accept_likelihood": accept}


def worst_pct(side) -> float:
    """A side's rest-of-season change on Courtside's projection or on the season numbers, whichever is lower:
    a trade has to hold up on both to be one the other manager takes. A TradeSide or its dict."""
    get = side.get if isinstance(side, dict) else lambda k: getattr(side, k)
    seen = get("seen_delta_pct")
    return get("delta_pct") if seen is None else min(get("delta_pct"), seen)


def _balanced_reason(sides: list[TradeSide], proj, values) -> str:
    """Why a balanced trade is balanced, in plain words ("" for any other trade). A plain 1-for-1 names the
    gap between the two players, from the numbers the trade page shows. With drops, pickups or more players,
    roster spots are part of the answer, so comparing players would credit the wrong thing."""
    if not all(s.verdict == "neutral" for s in sides):
        return ""
    # Either nothing big enough moves, or what moves is inside the noise.
    nobody = "neither team" if len(sides) == 2 else "no team"
    line = f"{ADVANTAGE_PCT:.0%} of its rest-of-season points" if sides[0].unit == "points" else (
        f"{ADVANTAGE_CATEGORIES:.1f} categories a week")
    moved = (f"{nobody} gains or loses {line}." if not any(_material(s) for s in sides)
             else f"{nobody} gains or loses more than the players' own uncertainty.")
    plain = len(sides) == 2 and all(
        len(s.gives) == 1 and len(s.receives) == 1
        and not (s.auto_drops or s.auto_adds or s.counted_as_pickups or s.return_drops) for s in sides)
    if not plain:
        return f"After positions, schedules and roster spots, {moved}"
    a, b = sorted((sides[0].gives[0], sides[1].gives[0]), key=lambda p: -proj[p].fp_pg)
    gap = round(proj[a].fp_pg, 1) - round(proj[b].fp_pg, 1)
    games = values[a]["ros_games"] - values[b]["ros_games"]
    players = (f"{proj[a].name} projects {gap:.1f} FP/G more than {proj[b].name}" if gap >= 0.05
               else f"{proj[a].name} and {proj[b].name} project the same FP/G")
    if abs(games) < 2:
        schedule = ", with about the same games left"
    elif gap < 0.05:
        schedule = f", and {proj[a if games > 0 else b].name} has {abs(games):.0f} more games left"
    else:
        schedule = f", {'and has' if games > 0 else 'but has'} {abs(games):.0f} {'more' if games > 0 else 'fewer'} games left"
    return f"{players}{schedule}. After positions and schedules, {moved}"


def _screen_values(ctx: AnalysisContext, ev: TradeEvaluator) -> tuple[dict[str, float], dict[str, float], float]:
    """Raw ROS values, the same with nobody below a pickup (what losing each player costs), and a pickup's value."""
    vals = {pid: ctx.ros_value(pid) for pid in ctx.proj}
    return vals, {pid: max(v, ev.replacement) for pid, v in vals.items()}, ev.replacement


def _seen_screen(ev: TradeEvaluator) -> tuple[dict[str, float], dict[str, float], float] | None:
    """_screen_values on the season numbers another manager sees, or None in a category league."""
    seen = ev.seen()
    return None if seen is None else _screen_values(seen.ctx, seen)


def improves_requester(side: dict) -> bool:
    """Require a projected lineup gain worth the name and protect the team on the season-average estimate."""
    return side["delta_pct"] >= MIN_GAIN_PCT and worst_pct(side) >= 0


def holds_up(me: dict, partner: dict | list[dict], floor: float) -> bool:
    """Whether the requesting team improves and the partners clear their lineup floor on both estimates."""
    partners = partner if isinstance(partner, list) else [partner]
    return improves_requester(me) and all(worst_pct(p) >= floor for p in partners)


def _top(fp: dict[str, float], players) -> float:
    return max((fp[p] for p in players), default=0.0)


@dataclass(frozen=True)
class _PackageValue:
    projected: float
    seen: float
    best_seen: float

    def gap(self, other: _PackageValue) -> str | None:
        if min(self.best_seen, other.best_seen) < (1 - STAR_GAP) * max(self.best_seen, other.best_seen):
            return f"The best players are more than {STAR_GAP:.0%} apart on blended season FP/G."
        for first, second, view in ((self.projected, other.projected, "projections"),
                                    (self.seen, other.seen, "season averages")):
            if min(first, second) <= 0 or min(first, second) < MIN_PACKAGE_SHARE * max(first, second):
                return f"The smaller package carries less than {MIN_PACKAGE_SHARE:.0%} of the larger package's value on {view}."
        return None

    def matches(self, other: _PackageValue) -> bool:
        return self.gap(other) is None


class _PackageValues:
    """Independent of roster fit and schedule volume. Waiver pickups carry no trade value."""

    def __init__(self, ev: TradeEvaluator):
        ctx = ev.ctx
        seen = ev.seen()
        self.names = {p: pr.name for p, pr in ctx.proj.items()}
        self.has_days = bool(ctx.days)
        self.fp = ev.seen_fp
        self.projected = self.above_waivers(ctx)
        self.seen = self.projected if seen is None else self.above_waivers(seen.ctx)

    @staticmethod
    def above_waivers(ctx: AnalysisContext) -> dict[str, float]:
        waiver = replacement_fp(ctx)
        days = set(ctx.days)
        scheduled = {team: len(games & days) for team, games in ctx.team_days.items()}
        values = {}
        for pid, pr in ctx.proj.items():
            games = scheduled.get(pr.pro_team, 0)
            available = pr.availability * max(1 - pr.games_lost / games, 0.0) if games else 0.0
            values[pid] = max(ctx.value_pg[pid] - waiver, 0.0) ** PACKAGE_VALUE_POWER * available
        return values

    def package(self, players: tuple[str, ...]) -> _PackageValue | None:
        if any(not self.has_value(p) for p in players):
            return None
        return _PackageValue(sum(self.projected[p] for p in players), sum(self.seen[p] for p in players),
                             _top(self.fp, players) if self.fp is not None else 0.0)

    def has_value(self, pid: str) -> bool:
        return self.projected[pid] > 0 or self.seen[pid] > 0

    def assess(self, sides: list[TradeSide]) -> dict:
        if not self.has_days:
            return {"comparable": None, "concerns": ["There are no remaining fantasy games to compare."]}
        concerns = []
        # A two-team comparison is symmetric. Each team in a rotation has a different exchange.
        for side in sides[:1] if len(sides) == 2 else sides:
            prefix = f"{side.team_name}: " if len(sides) > 2 else ""
            if not side.gives or not side.receives:
                concerns.append(f"{prefix}This exchange sends players in one direction only.")
                continue
            give, get = self.package(tuple(side.gives)), self.package(tuple(side.receives))
            if give is None or get is None:
                names = ", ".join(self.names[p] for p in side.gives + side.receives if not self.has_value(p))
                concerns.append(f"{prefix}{names} add no projected trade value above waivers at their expected availability.")
            elif gap := give.gap(get):
                concerns.append(prefix + gap)
        return {"comparable": not concerns, "concerns": concerns}


def _mutual_fit(me: dict, partners: list[dict]) -> tuple[float, float]:
    """Prefer trades with a stronger lineup case for every manager."""
    return min(worst_pct(me), *(worst_pct(p) for p in partners)), me["delta_ros"]


def _row(ctx: AnalysisContext, pt: int, give, get, r: dict) -> dict:
    """A finder row for a simulated two-team trade."""
    a, b = r["sides"]
    return {"partner_id": pt, "partner_name": ctx.s.team(pt).name, "give": list(give), "get": list(get),
            "my_delta_ros": a["delta_ros"], "my_delta_per_week": a["delta_per_week"], "my_delta_pct": a["delta_pct"],
            "partner_delta_ros": b["delta_ros"], "partner_delta_pct": b["delta_pct"],
            # on the season numbers each manager sees (None in a category league)
            "my_seen_pct": a["seen_delta_pct"], "partner_seen_pct": b["seen_delta_pct"],
            "fairness": r["fairness"], "summary": r["summary"]}


def _slack(ev: TradeEvaluator, team_id: int, floor: float) -> float:
    """Raw value the quick screen lets a team lose. The lineup simulation often scores a trade better for a team
    than raw value does (positions, schedules), so the screen allows PARTNER_SLACK of the loss the old 0.4%
    floor allowed even when the floor is 0, and the simulation decides."""
    # Raw value is in the lineup's value units: fantasy points, or category value in a category league.
    return PARTNER_SLACK * max(-floor, 0.004) * sum(ev.base[team_id].points.values())


def _open_spots(ctx: AnalysisContext, team_id: int, roster: list[str]) -> int:
    return max(ctx.roster_capacity(team_id, roster) - len(roster), 0)


def _spot_adjust(cost: dict[str, float], replacement: float, roster: list[str], outgoing: tuple, n_in: int,
                 open_spots: int) -> float:
    """Raw value of the roster spots a package frees (a pickup fills each) or costs (an open spot's pickup goes
    first, then the weakest players, none counted below a pickup)."""
    n_out = len(outgoing)
    if n_in > n_out:
        pool = sorted([replacement] * open_spots + [cost[p] for p in roster if p not in outgoing])
        return -sum(pool[: n_in - n_out])
    if n_out > n_in:
        return replacement * (n_out - n_in)
    return 0.0


def find_trades(ctx: AnalysisContext, team_id: int, evaluator: TradeEvaluator | None = None,
                max_give: int = 2, max_get: int = 2, partners: list[int] | None = None,
                candidates: int = 90, limit: int = 12, min_partner_pct: float = MIN_PARTNER_PCT,
                checked: Counter | None = None, exact: bool = False,
                sizes: frozenset[tuple[int, int]] | None = None) -> list[dict]:
    """Search trades with every other team.

    Package sizes: the (give, get) pairs in ``sizes`` (EVEN_SIZES for 1-for-1 and 2-for-2); else with
    exact=True only max_give-for-max_get; else every size up to max_give-for-max_get. Stage 1 scores every
    package pair by raw ROS value (with roster-spot replacement), on Courtside's projection and on the season
    numbers, and keeps exchanges of comparable players. Stage 2 runs the full lineup simulation and
    ranks qualifying deals by how much they help the team that benefits least. If given,
    `checked` counts the packages fully simulated per size ("2-for-1": 22, ...).
    """
    ev = evaluator or TradeEvaluator(ctx)
    market = ev.package_values()
    vals, cost, replacement = _screen_values(ctx, ev)
    seen = _seen_screen(ev)
    svals, scost, srepl = seen or (vals, cost, replacement)
    mine = ctx.team_roster(team_id)
    mine_open = _open_spots(ctx, team_id, mine)
    my_slack = _slack(ev, team_id, 0.0)
    partners = partners or [t.id for t in ctx.s.teams if t.id != team_id]
    if sizes:
        allowed = set(sizes)
    elif exact:
        allowed = {(max_give, max_get)}
    else:
        allowed = {(g, r) for g in range(1, max_give + 1) for r in range(1, max_get + 1)}

    def packages(roster: list[str], counts: set[int]) -> list[tuple[tuple[str, ...], float, float, float, float, _PackageValue]]:
        """Every package of `counts` players with its raw value and what losing it costs, then the same on the
        season numbers, summed once each."""
        out = []
        for n in sorted(counts):
            for p in combinations(roster, n):
                value = market.package(p)
                if value is not None:
                    out.append((p, sum(vals[x] for x in p), sum(cost[x] for x in p),
                                sum(svals[x] for x in p), sum(scost[x] for x in p), value))
        return out

    # 3-for-3 pairs 286 packages a side on a 13-man roster, so this loop stays lean: package values are
    # summed once, and the roster spot math only runs for uneven sizes (even trades free no spot).
    my_pkgs = packages(mine, {g for g, _ in allowed})
    pre: list[tuple[float, int, tuple, tuple]] = []
    for pt in partners:
        theirs = ctx.team_roster(pt)
        theirs_open = _open_spots(ctx, pt, theirs)
        slack = _slack(ev, pt, min_partner_pct)  # raw value the screen lets them lose
        their_pkgs = packages(theirs, {r for _, r in allowed})
        for give, v_out, c_out, sv_out, sc_out, package_out in my_pkgs:
            for get, v_in, c_in, sv_in, sc_in, package_in in their_pkgs:
                if (len(give), len(get)) not in allowed:
                    continue
                # A roster spot the trade frees comes back as a pickup, so it counts for the side that gets it.
                total_in = v_in + replacement * max(len(give) - len(get), 0)
                total_out = v_out + replacement * max(len(get) - len(give), 0)
                if not 0.7 * total_out <= total_in <= 1.6 * total_out or not package_out.matches(package_in):
                    continue
                my_raw, their_raw = v_in - c_out, v_out - c_in
                my_seen, their_seen = sv_in - sc_out, sv_out - sc_in
                if len(give) != len(get):
                    my_raw += _spot_adjust(cost, replacement, mine, give, len(get), mine_open)
                    their_raw += _spot_adjust(cost, replacement, theirs, get, len(give), theirs_open)
                    my_seen += _spot_adjust(scost, srepl, mine, give, len(get), mine_open)
                    their_seen += _spot_adjust(scost, srepl, theirs, get, len(give), theirs_open)
                scale = max(v_out, v_in)
                if min(their_raw, their_seen) < -0.12 * scale or my_raw < -0.15 * scale:
                    continue
                # Prefer trades good for us that hold up for both teams: the full simulation drops anything that
                # costs the partner more than min_partner_pct on the projection or the season numbers, or looks
                # like a loss to us on the season numbers (holds_up), so shortlisting lopsided deals wastes it.
                loss = min(their_raw + slack, 0.0) + min(their_seen + slack, 0.0) + min(my_seen + my_slack, 0.0)
                pre.append((my_raw + PARTNER_LOSS_WEIGHT * loss, pt, give, get))
    pre.sort(key=lambda x: -x[0])

    results = []
    for pt, give, get in _shortlist(pre, candidates, len(allowed), len(partners)):
        if checked is not None:
            checked[f"{len(give)}-for-{len(get)}"] += 1
        try:
            r = ev.evaluate(team_id, pt, list(give), list(get), with_sim=False)
        except ValueError:
            continue
        a, b = r["sides"]
        if not holds_up(a, b, min_partner_pct):
            continue
        results.append((_mutual_fit(a, [b]), _row(ctx, pt, give, get, r)))
    results.sort(key=lambda item: item[0], reverse=True)
    # Diversify: at most 3 suggestions per partner and per outgoing player, and room for every package
    # size the user asked for (half the list at most for any one of 1-for-1, 2-for-1, 2-for-2, ...,
    # unless only one size was asked for).
    shape_cap = limit if len(allowed) == 1 else max(limit // 2, 1)
    counts: Counter = Counter()
    out = []
    for _, r in results:
        keys = [("partner", r["partner_id"]), *(("give", p) for p in r["give"]),
                ("shape", len(r["give"]), len(r["get"]))]
        caps = [3, *(3 for _ in r["give"]), shape_cap]
        if any(counts[k] >= cap for k, cap in zip(keys, caps)):
            continue
        counts.update(keys)
        out.append(r)
        if len(out) >= limit:
            break
    return out


def _shortlist(pre: list[tuple[float, int, tuple, tuple]], candidates: int, n_shapes: int,
               n_partners: int) -> list[tuple[int, tuple, tuple]]:
    """Pick which quick-scored packages get the full simulation, keeping the mix varied.

    The quick score favours one deal plus every possible throw-in ("A + x for B", "A + y for B", ...).
    Taken in score order those near-copies fill the whole shortlist, so other partners and package
    sizes (2-for-2 especially) never get simulated. So cap each package size, each partner, each
    exact package and each player per partner; if that leaves room, top up in score order.
    """
    caps = {"shape": max(candidates // n_shapes, 8), "partner": max(candidates // max(n_partners, 1), 6),
            "package": 2, "player": 4}
    counts: Counter = Counter()
    chosen: list[tuple[int, tuple, tuple]] = []
    picked: set[tuple[int, tuple, tuple]] = set()
    for relaxation in range(3):
        for _, pt, give, get in pre:
            if len(chosen) >= candidates:
                return chosen
            if (pt, give, get) in picked:
                continue
            keys = [("package", pt, "give", give), ("package", pt, "get", get),
                    *(("player", pt, p) for p in give + get)]
            if relaxation == 0:
                keys += [("shape", len(give), len(get)), ("partner", pt)]
            if relaxation < 2 and any(counts[k] >= caps[k[0]] for k in keys):
                continue
            counts.update(keys)
            picked.add((pt, give, get))
            chosen.append((pt, give, get))
    return chosen


def find_offers(ctx: AnalysisContext, team_id: int, targets: list[str], evaluator: TradeEvaluator | None = None,
                give_counts: frozenset[int] = frozenset({1, 2, 3}), candidates: int = 48, limit: int = 10,
                min_partner_pct: float = MIN_PARTNER_PCT, checked: Counter | None = None) -> dict:
    """What to offer for one to three players on another team.

    What you get is fixed. Comparable packages of your players are screened by raw ROS value and
    simulated for both lineups. Offers must improve your projected lineup, protect it on season
    averages and meet the partner's threshold on both estimates. When none qualifies, ``closest``
    can show comparable packages that still help you but narrowly missed the partner's threshold.
    """
    targets = list(dict.fromkeys(targets))
    if not targets:
        raise ValueError("Pick at least one player you want.")
    if len(targets) > 3:
        raise ValueError("Pick up to 3 players you want. Untick one and search again.")
    owner = {e.player_id: t.id for t in ctx.s.teams for e in t.roster}
    for pid in targets:
        name = ctx.s.players[pid].name if pid in ctx.s.players else None
        if name is None:
            raise ValueError("That player isn't in this league anymore. Refresh the page and pick again.")
        if pid not in owner:
            raise ValueError(f"{name} is a free agent, so there's no one to trade with. Add them from the Players page.")
        if pid not in ctx.proj:
            raise ValueError(f"Courtside has no projection for {name} yet, so it can't value a trade for them.")
        if owner[pid] == team_id:
            raise ValueError(f"{name} is already on {ctx.s.team(team_id).name}. Pick a player from another team.")
    partners = {owner[pid] for pid in targets}
    if len(partners) > 1:
        raise ValueError("Pick players from one team. For players on two teams, search each team separately.")
    partner = partners.pop()
    if not give_counts or not give_counts <= {1, 2, 3}:
        raise ValueError("Offer 1, 2 or 3 of your players.")

    ev = evaluator or TradeEvaluator(ctx)
    result = _package_search(ctx, ev, team_id, [partner], targets, False, give_counts, candidates, limit,
                             min_partner_pct, checked)
    return {"partner_id": partner, "partner_name": ctx.s.team(partner).name, "get": targets, **result}


def find_asks(ctx: AnalysisContext, team_id: int, players: list[str], partner: int | None = None,
              evaluator: TradeEvaluator | None = None, get_counts: frozenset[int] = frozenset({1, 2, 3}),
              candidates: int = 48, limit: int = 10, min_partner_pct: float = MIN_PARTNER_PCT,
              checked: Counter | None = None) -> dict:
    """What to ask for one to three of your players from a team that wants them (partner=None: every team).

    What you give is fixed. Comparable returns must also meet both teams' lineup thresholds and
    are ranked by your projected gain.
    """
    players = list(dict.fromkeys(players))
    if not players:
        raise ValueError("Pick at least one of your players to shop.")
    if len(players) > 3:
        raise ValueError("Pick up to 3 of your players. Untick one and search again.")
    mine = set(ctx.team_roster(team_id))
    for pid in players:
        name = ctx.s.players[pid].name if pid in ctx.s.players else None
        if name is None:
            raise ValueError("That player isn't in this league anymore. Refresh the page and pick again.")
        if pid not in mine:
            raise ValueError(f"{name} isn't on {ctx.s.team(team_id).name}. Pick one of your own players.")
        if pid not in ctx.proj:
            raise ValueError(f"Courtside has no projection for {name} yet, so it can't value a trade for them.")
    others = [t.id for t in ctx.s.teams if t.id != team_id]
    if partner is not None and partner not in others:
        raise ValueError("Pick another team in this league.")
    if not get_counts or not get_counts <= {1, 2, 3}:
        raise ValueError("Ask for 1, 2 or 3 players.")

    ev = evaluator or TradeEvaluator(ctx)
    partners = [partner] if partner is not None else others
    # Every team at once screens nine times the packages, so it simulates twice as many.
    result = _package_search(ctx, ev, team_id, partners, players, True, get_counts,
                             candidates if partner is not None else candidates * 2, limit, min_partner_pct, checked)
    return {"partner_id": partner, "partner_name": ctx.s.team(partner).name if partner is not None else None,
            "give": players, **result}


def _package_search(ctx: AnalysisContext, ev: TradeEvaluator, team_id: int, partners: list[int], fixed: list[str],
                    fixed_is_mine: bool, counts: frozenset[int], candidates: int, limit: int, min_partner_pct: float,
                    checked: Counter | None) -> dict:
    """Two-team trades with one side fixed, for find_offers and find_asks.

    With fixed_is_mine, ``fixed`` is what team_id sends and the packages come from each partner's roster;
    otherwise ``fixed`` is what team_id gets and the packages are team_id's own. Close alternatives
    must pass the same player-value and requesting-team checks as accepted packages.
    """
    vals, cost, replacement = _screen_values(ctx, ev)
    seen = _seen_screen(ev)
    views = [(vals, cost, replacement)] + ([seen] if seen is not None else [])
    market = ev.package_values()
    fixed_package = tuple(fixed)
    fixed_value = market.package(fixed_package)
    if fixed_value is None:
        return {"offers": [], "closest": [], "requester_blocked": 0}
    mine = ctx.team_roster(team_id)
    mine_open = _open_spots(ctx, team_id, mine)
    my_slack = _slack(ev, team_id, 0.0)
    pre: list[tuple[float, int, tuple, tuple]] = []
    for pt in partners:
        theirs = ctx.team_roster(pt)
        theirs_open = _open_spots(ctx, pt, theirs)
        slack = _slack(ev, pt, min_partner_pct)  # as in find_trades
        for n in sorted(counts):
            for pkg in combinations(theirs if fixed_is_mine else mine, n):
                value = market.package(pkg)
                if value is None or not fixed_value.matches(value):
                    continue
                give, get = (fixed_package, pkg) if fixed_is_mine else (pkg, fixed_package)
                my_raw, *my_other = (sum(v[x] for x in get) - sum(c[x] for x in give)
                                     + _spot_adjust(c, rep, mine, give, len(get), mine_open) for v, c, rep in views)
                # What the partner loses on the worse of the projection and the season numbers.
                their_raw = min(sum(v[x] for x in give) - sum(c[x] for x in get)
                                + _spot_adjust(c, rep, theirs, get, len(give), theirs_open) for v, c, rep in views)
                # Leave room to simulate packages that hold up for us on season averages too.
                loss = min(their_raw + slack, 0.0) + min(min([my_raw, *my_other]) + my_slack, 0.0)
                score = my_raw + PARTNER_LOSS_WEIGHT * loss
                pre.append((score, pt, give, get))
    pre.sort(key=lambda x: -x[0])

    def varied(pt: int, give: tuple, get: tuple) -> list[tuple]:
        pkg = get if fixed_is_mine else give
        return [("size", len(pkg)), *(("player", p) for p in pkg), ("partner", pt)]

    # The best quick scores, then a mix, so the shortlist isn't one player plus every throw-in (or one team).
    caps = {"size": max(candidates // len(counts), 8), "player": max(candidates // 4, 4),
            "partner": max(candidates // len(partners), 6)}
    chosen = _pick([x[1:] for x in pre], lambda x: varied(*x), caps, candidates)

    accepted, refused = [], []
    requester_blocked = 0
    for pt, give, get in chosen:
        if checked is not None:
            checked[f"{len(give)}-for-{len(get)}"] += 1
        try:
            r = ev.evaluate(team_id, pt, list(give), list(get), with_sim=False)
        except ValueError:
            continue
        a, b = r["sides"]
        partner_pct = worst_pct(b)
        if not improves_requester(a):
            if partner_pct >= min_partner_pct and worst_pct(a) < 0:
                requester_blocked += 1
            continue
        if partner_pct >= min_partner_pct:
            accepted.append(_row(ctx, pt, give, get, r))
        elif partner_pct >= min_partner_pct - CLOSEST_MARGIN:
            refused.append((partner_pct, _row(ctx, pt, give, get, r)))
    accepted.sort(key=lambda x: -x["my_delta_ros"])
    # Diversify as find_trades does: at most 3 built on any one varied player (and, across teams, any one
    # team), and room for every package size asked for.
    offers = _spread(accepted, lambda r: varied(r["partner_id"], tuple(r["give"]), tuple(r["get"])),
                     {"size": limit if len(counts) == 1 else max(limit // 2, 1), "player": 3,
                      "partner": 3 if len(partners) > 1 else limit}, limit)
    # Closest first: the refusals the partner turns down by the least, on its worse set of numbers.
    refused.sort(key=lambda item: (item[0], item[1]["my_delta_ros"]), reverse=True)
    return {"offers": offers, "closest": [] if offers else [row for _, row in refused[:3]],
            "requester_blocked": requester_blocked}


def find_three_team_trades(ctx: AnalysisContext, team_id: int, evaluator: TradeEvaluator | None = None,
                           partners: Collection[int] = (), candidates: int = THREE_TEAM_CANDIDATES, limit: int = 12,
                           min_partner_pct: float = MIN_PARTNER_PCT, checked: Counter | None = None) -> list[dict]:
    """Three-team rotations: team_id sends a player to P, P sends one to Q, and Q sends one back to team_id.

    Everyone gives one player and gets one from a different team, which finds deals no two-team trade can
    (you want Q's player, Q wants P's, P wants yours). Every ordered pair of partners (so both directions)
    is screened by raw ROS value as in find_trades, the most promising are fully simulated for all three
    teams, and the rotations that hold up for all three as find_trades' do (neither partner falls more than
    min_partner_pct on the projection or the season numbers, you don't look like losing on the season numbers,
    and each team gets a comparable player) are ranked by how much they help the team that benefits least. With
    ``partners`` (one or two teams), only rotations that include all of them.
    """
    want = set(partners)
    if len(want) > 2 or team_id in want:
        raise ValueError("Pick up to two other teams")
    ev = evaluator or TradeEvaluator(ctx)
    vals, cost, _ = _screen_values(ctx, ev)
    others = [t.id for t in ctx.s.teams if t.id != team_id]
    market = ev.package_values()
    pools = {t: [(p, value) for p in ctx.team_roster(t) if (value := market.package((p,))) is not None]
             for t in [team_id, *others]}
    slack = {t: _slack(ev, t, min_partner_pct) for t in others}  # as in find_trades

    def plausible(v_in: float, v_out: float, loss: float) -> bool:
        """Gets 70-160% of what it gives and loses no more than `loss` of the bigger side, as find_trades screens."""
        return 0.7 * v_out <= v_in <= 1.6 * v_out and v_in - v_out >= -loss * max(v_in, v_out)

    pre: list[tuple[float, int, int, str, str, str]] = []
    for p, q in permutations(others, 2):
        if not want <= {p, q}:
            continue
        for a, av in pools[team_id]:  # you send a to P
            va = vals[a]
            for b, bv in pools[p]:  # P gets a and sends b to Q
                vb = vals[b]
                if not plausible(va, vb, 0.12) or not av.matches(bv):
                    continue
                for c, cv in pools[q]:  # Q gets b and sends c to you
                    vc = vals[c]
                    if not (plausible(vb, vc, 0.12) and plausible(vc, va, 0.15) and bv.matches(cv) and cv.matches(av)):
                        continue
                    # As in find_trades: what each team gets, less what losing its player costs.
                    partners_raw = min(va - cost[b] + slack[p], 0.0) + min(vb - cost[c] + slack[q], 0.0)
                    pre.append((vc - cost[a] + PARTNER_LOSS_WEIGHT * partners_raw, p, q, a, b, c))
    pre.sort(key=lambda x: -x[0])
    n_pairs = len({frozenset(x[1:3]) for x in pre})
    caps = {"pair": max(candidates // max(n_pairs, 1), 4), "player": 4}
    chosen = _pick([x[1:] for x in pre], lambda x: [("pair", frozenset(x[:2])), *(("player", pid) for pid in x[2:])],
                   caps, candidates)

    results = []
    for p, q, a, b, c in chosen:
        if checked is not None:
            checked["3-team"] += 1
        try:
            r = ev.evaluate_multi({team_id: {a: p}, p: {b: q}, q: {c: team_id}}, with_sim=False)
        except ValueError:
            continue
        me, *them = r["sides"]
        if not holds_up(me, them, min_partner_pct):
            continue
        results.append((_mutual_fit(me, them), {
            "teams": r["teams"], "moves": r["moves"], "give": [a], "get": [c],
            "my_delta_ros": me["delta_ros"], "my_delta_per_week": me["delta_per_week"], "my_delta_pct": me["delta_pct"],
            "my_seen_pct": me["seen_delta_pct"],
            "partners": [{"team_id": s["team_id"], "team_name": s["team_name"], "delta_ros": s["delta_ros"],
                          "delta_pct": s["delta_pct"], "seen_pct": s["seen_delta_pct"]} for s in them],
            "fairness": r["fairness"], "summary": r["summary"],
        }))
    results.sort(key=lambda item: item[0], reverse=True)
    # At most 2 rotations with any one pair of partners (unless both were picked), and 3 built on any one
    # player you send or get.
    return _spread([row for _, row in results],
                   lambda r: [("pair", frozenset(r["teams"][1:])), ("give", r["give"][0]), ("get", r["get"][0])],
                   {"pair": limit if len(want) == 2 else 2, "give": 3, "get": 3}, limit)


def _pick(ranked: list, keys, caps: dict[str, int], n: int) -> list:
    """The first n of ranked, kept varied: the top TOP_SHARE as ranked, then items while every key (kind, ...)
    from keys(item) is under caps[kind], then, if that leaves room, the rest in rank order."""
    chosen = list(ranked[: int(n * TOP_SHARE)])
    picked = set(chosen)
    counts: Counter = Counter(k for x in chosen for k in keys(x))
    for relaxed in (False, True):
        for x in ranked:
            if len(chosen) >= n:
                return chosen
            ks = keys(x)
            if x in picked or (not relaxed and any(counts[k] >= caps[k[0]] for k in ks)):
                continue
            counts.update(ks)
            picked.add(x)
            chosen.append(x)
    return chosen


def _spread(rows: list[dict], keys, caps: dict[str, int], limit: int) -> list[dict]:
    """Up to `limit` rows in order, skipping any whose keys (kind, ...) already reached caps[kind]."""
    used: Counter = Counter()
    out = []
    for r in rows:
        ks = keys(r)
        if any(used[k] >= caps[k[0]] for k in ks):
            continue
        used.update(ks)
        out.append(r)
        if len(out) >= limit:
            break
    return out
