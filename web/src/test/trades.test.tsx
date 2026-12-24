import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import TradesPage from "../pages/TradesPage";

const league = vi.hoisted(() => ({ id: "L1", settings: { scoring: { kind: "points" }, trade_deadline: null as string | null }, teams: [] }));
const teams = [{ id: 1, name: "Hoop Dreams" }, { id: 2, name: "Tatum Tots" }];
vi.mock("../lib/api", () => ({ api: () => new Promise(() => {}) }));
vi.mock("../lib/auth", () => ({ useAuth: () => ({ user: { id: "u1" } }) }));
vi.mock("../lib/toast", () => ({ useToast: () => () => {} }));
vi.mock("../lib/queries", () => ({ useActivity: () => ({}), useAiStatus: () => ({}), useTeam: () => ({}) }));
vi.mock("../components/Rulings", () => ({ LeagueRulings: () => null, RulingTag: () => null }));
vi.mock("../components/Votes", () => ({ LeagueVotes: () => null }));
vi.mock("../components/Layout", () => ({
  useLeagueCtx: () => ({ league, myTeamId: 1, teams, teamName: (id: number) => `Team ${id}`, openPlayer: () => {}, isOwner: true }),
}));
afterEach(cleanup);

const show = (tab: string) => {
  cleanup();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[`/l/L1/trades?tab=${tab}`]}><TradesPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  return screen.queryByText(/trade deadline has passed/) !== null;
};

it("says so on every trade search once the league's deadline has passed", () => {
  league.settings.trade_deadline = "2020-03-01T17:00:00Z";
  expect(["find", "target", "shop"].map(show)).toEqual([true, true, true]);
  league.settings.trade_deadline = "2999-03-01T17:00:00Z";
  expect(["find", "target", "shop"].map(show)).toEqual([false, false, false]);
  league.settings.trade_deadline = null; // the league has none
  expect(show("find")).toBe(false);
});
