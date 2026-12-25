import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import RankingsPage from "../pages/RankingsPage";
import type { TeamStrength } from "../lib/types";

const data = vi.hoisted(() => ({ teams: [] as unknown[] }));
vi.mock("../lib/queries", () => ({
  useRankings: () => ({ data: { scoring: "points", teams: data.teams } }),
  useWeekly: () => ({ data: { scoring: "points", weeks: [], teams: [], as_of: { date: null } } }),
}));
vi.mock("../components/Layout", () => ({
  useLeagueCtx: () => ({ league: { id: "L1", settings: {} }, myTeamId: 1, teamName: (id: number) => `Team ${id}`, openPlayer: () => {} }),
}));
afterEach(cleanup);

const team = (team_id: number, name: string, over: Partial<TeamStrength>): TeamStrength => ({
  team_id, name, abbrev: name, owner: null, rank: 1, power_score: 0.6, near_allplay: 0.6, near_weeks: 3, ros_rank: 1, ros_score: 0.6,
  projected_allplay: 0.6, season_pct: 0.5, season_basis: "all_play", season_weight: 0.2, ppw: 1400, ppw_vs_avg: 20, luck_ppw: null,
  wins: 5, losses: 4, ties: 0, proj_wins: 10, proj_losses: 9, proj_ties: 0, proj_games: 19, byes: 0, playoff_odds: 0.5, title_odds: 0.1,
  avg_seed: 3, current: null, previous: null, recent_form: null, form_weeks: 0,
  explanation: {
    summary: "The summary.", stat_breakdown: [], players: [], strengths: [], weaknesses: [], injuries: [],
    depth: { empty_slots_per_week: 0, league_avg_empty: 0, bench_games_per_week: 0, league_avg_bench: 0 },
    schedule: { player_games_per_week: 40, league_avg: 40 },
  },
  ...over,
});

it("shows who moved, recent form, strengths and weaknesses, and labels a typical pickup", () => {
  const base = team(1, "Hoop Dreams", {});
  data.teams = [
    team(1, "Hoop Dreams", {
      rank: 1, ros_rank: 3, previous: { rank: 4, ros_rank: 2, power_score: 0.5, days_ago: 7 }, recent_form: 0.72, form_weeks: 3,
      explanation: {
        ...base.explanation,
        strengths: [{ kind: "stat", text: "Best in the league at blocks" }], weaknesses: [{ kind: "injury", text: "Two starters are hurt" }],
        players: [{ player_id: "fa", name: "Wire Guy", per_week: 60, share: 0.05, starts: 20, games: 40, pickup: true }],
      },
    }),
    team(2, "Team Tacos", { rank: 2, ros_rank: 1 }),
  ];
  render(<MemoryRouter><RankingsPage /></MemoryRouter>);
  const mine = screen.getByText("Hoop Dreams").closest("tr")!;
  // Once in the Move column and once under the rank, for phones.
  for (const move of within(mine).getAllByText("▲ 3")) expect(move).toHaveAttribute("title", "Was 4th 7 days ago");
  expect(within(mine).getByText("72%")).toHaveAttribute("title", "Last 3 weeks played");
  expect(screen.getByText("Best in the league at blocks")).toBeInTheDocument();
  expect(screen.getByText("Two starters are hurt")).toBeInTheDocument();
  expect(screen.getByText("Wire Guy").closest("tr")).toHaveTextContent("typical pickup");
  // Ordered by rest of season, the movement is by that rank too.
  fireEvent.click(screen.getByRole("button", { name: "Rest of season" }));
  expect(within(screen.getByText("Hoop Dreams").closest("tr")!).getAllByText("▼ 1")[0]).toHaveAttribute("title", "Was 2nd 7 days ago");
});
