import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../lib/toast";
import LeagueHubPage from "../pages/LeagueHubPage";
import { OverviewPage } from "../pages/OverviewPage";

const settings = vi.hoisted(() => ({
  scoring: { kind: "points", points: { TF: -2, PTS: 1 }, categories: [] }, roster_slots: { PG: 1 }, lineup_lock: "daily",
  regular_season_matchups: 19, playoff_teams: 4, playoff_round_weeks: [2, 2], acquisition_limit_per_matchup: 7, trade_deadline: null,
  unsupported: undefined as string[] | undefined,
}));
vi.mock("../lib/auth", () => ({ useAuth: () => ({ user: { id: "u1" } }) }));
vi.mock("../lib/queries", () => ({ useMembers: () => ({ data: [] }), useRankings: () => ({}) }));
vi.mock("../components/Layout", () => ({
  leagueSize: () => "10 teams",
  useLeagueCtx: () => ({
    league: { id: "L1", name: "The league", source: "espn", settings, teams: [], sync: { last_synced_at: null }, me: { role: "member" } },
    teams: [], myTeamId: 1, teamName: () => "",
  }),
}));
afterEach(cleanup);

const show = () => render(
  <QueryClientProvider client={new QueryClient()}>
    <ToastProvider><MemoryRouter><OverviewPage /><LeagueHubPage /></MemoryRouter></ToastProvider>
  </QueryClientProvider>,
);

describe("a league whose scoring the numbers don't fully cover", () => {
  it("says so on Overview, and why on the League page", () => {
    settings.unsupported = ["Not projected, so left out of every number: technical fouls."];
    show();
    expect(screen.getAllByText(/don't fully cover your league's scoring/)).toHaveLength(2);
    expect(screen.getByRole("link", { name: "See why" })).toHaveAttribute("href", "/league");
    expect(screen.getByText("Not projected, so left out of every number: technical fouls.")).toBeInTheDocument();
    // What it names is in the points table too, after the usual stats.
    expect(screen.getByRole("table", { name: "Points per stat" })).toHaveTextContent(/PTS\+1TF-2$/);
  });

  it.each([[[]], [undefined]])("says nothing when it's all covered, or an older server doesn't say (%s)", (unsupported) => {
    settings.unsupported = unsupported;
    show();
    expect(screen.queryByText(/fully cover/)).toBeNull();
  });
});
