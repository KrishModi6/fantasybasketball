import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../lib/toast";
import type { TeamDetail, TeamStrength } from "../lib/types";
import LeagueHubPage from "../pages/LeagueHubPage";
import MatchupsPage from "../pages/MatchupsPage";
import { OverviewPage } from "../pages/OverviewPage";
import TeamPage from "../pages/TeamPage";

const strength = (team_id: number, name: string, opponent_id: number): TeamStrength => ({
  team_id, name, abbrev: name.slice(0, 3), owner: null, rank: team_id, power_score: 0.6, near_allplay: 0.6, near_weeks: 3, ros_rank: team_id, ros_score: 0.55,
  projected_allplay: 0.55, season_pct: 0.5, season_basis: "record", season_weight: 0.2, ppw: 4321, ppw_vs_avg: 99, luck_ppw: null, wins: 5, losses: 4, ties: 0,
  proj_wins: 10, proj_losses: 9, proj_ties: 0, proj_games: 19, byes: 0, playoff_odds: 0.5, title_odds: 0.1, avg_seed: 3,
  current: { matchup_period: 10, opponent_id, proj_score: 1234, opp_proj_score: 1235, win_prob: 0.61 }, explanation: { summary: "" } as TeamStrength["explanation"],
});
const kind = vi.hoisted(() => ({ now: "points" }));
const both = [strength(1, "Hoop Dreams", 2), strength(2, "Team Tacos", 1)];
const detail: TeamDetail = {
  id: 1, name: "Hoop Dreams", abbrev: "HD", owner_name: null, record: { wins: 5, losses: 4, ties: 0, points_for: 7777, points_against: 8888 },
  roster: [], strength: both[0]!, upcoming: [], ros_total: 9999, weeks_remaining: 9,
};
vi.mock("../lib/auth", () => ({ useAuth: () => ({ user: { id: "u1" } }) }));
vi.mock("../lib/queries", () => ({
  useMembers: () => ({ data: [] }), useRankings: () => ({ data: { teams: both } }), useTeam: () => ({ data: detail }), useClaimTeam: () => ({}),
  useTeamReport: () => ({}), useActivity: () => ({}), useNews: () => ({}), useAiStatus: () => ({}),
}));
vi.mock("../lib/api", async (original) => ({
  ...(await original<object>()),
  api: (path: string) => (path.endsWith("/matchups") ? Promise.resolve({
    weeks: [{ matchup_period: 10, start: "2026-12-21", end: "2026-12-27", is_current: true, is_playoff: false, is_final: false }],
    matchup_period: 10, final: false, results: [], scoring: kind.now,
    matchups: [{
      home_id: 1, away_id: 2, home_name: "Hoop Dreams", away_name: "Team Tacos", home_proj: 594.2, away_proj: 491.4, home_sd: 90, away_sd: 90,
      home_cats: kind.now === "points" ? null : 5.84, away_cats: kind.now === "points" ? null : 3.02, home_score: 0, away_score: 0, home_win_prob: 0.82,
    }],
  }) : new Promise(() => {})),
}));
vi.mock("../components/GamesPanel", () => ({ GamesPanel: () => null }));
vi.mock("../components/Layout", () => {
  const teams = [{ id: 1, name: "Hoop Dreams", wins: 5, losses: 4, ties: 0, points_for: 7777, points_against: 8888 }];
  return {
    leagueSize: () => "2 teams",
    useLeagueCtx: () => ({
      league: {
        id: "L1", name: "The league", source: "espn", teams, sync: { last_synced_at: null }, me: { role: "member" },
        settings: {
          scoring: { kind: kind.now, points: { PTS: 1 }, categories: ["PTS", "REB"] }, roster_slots: { PG: 1 }, lineup_lock: "daily", regular_season_matchups: 19,
          playoff_teams: 4, playoff_round_weeks: [2, 2], acquisition_limit_per_matchup: 7, trade_deadline: null,
        },
      },
      teams, myTeamId: 1, teamName: () => "", openPlayer: () => {},
    }),
  };
});
afterEach(cleanup);

const show = (league: "points" | "categories") => {
  kind.now = league;
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider><MemoryRouter><OverviewPage /><LeagueHubPage /><TeamPage /></MemoryRouter></ToastProvider>
    </QueryClientProvider>,
  ).container.textContent!;
};
// Points a week, each team's points this week, points for and against, and the rest of the season's.
const TOTALS = ["4,321", "1,234", "1,235", "7,777", "8,888", "9,999"];

describe("the week's matchup list", () => {
  it.each([["points", ["594", "82%", "18%", "491"]], ["categories", ["5.8", "82%", "18%", "3.0"]]] as const)("is in the terms a %s league is won in", async (league, numbers) => {
    kind.now = league;
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><MatchupsPage /></MemoryRouter></QueryClientProvider>);
    const row = (await screen.findByText("Hoop Dreams", { selector: "td" })).closest("tr")!;
    expect([...row.querySelectorAll("td.n")].map((td) => td.textContent)).toEqual(numbers);
  });
});

describe("fantasy point totals", () => {
  it("are on the pages of a points league", () => {
    const text = show("points");
    expect(TOTALS.filter((n) => !text.includes(n))).toEqual([]);
  });

  it("aren't on a category league's, where they decide nothing", () => {
    const text = show("categories");
    expect(TOTALS.filter((n) => text.includes(n))).toEqual([]);
    expect(screen.getAllByText("61%").length).toBeGreaterThan(0); // its odds still are
  });
});
