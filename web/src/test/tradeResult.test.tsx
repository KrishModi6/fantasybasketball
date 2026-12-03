import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import TradesPage, { TradeResult } from "../pages/TradesPage";
import { ToastProvider } from "../lib/toast";
import type { TradeEval, TradeSide } from "../lib/types";

const api = vi.hoisted(() => vi.fn());
vi.mock("../lib/api", () => ({ api }));
vi.mock("../lib/queries", () => ({
  useAiStatus: () => ({ data: { enabled: false } }),
  useTeam: () => ({ data: { roster: [] } }),
}));
vi.mock("../components/Layout", () => ({
  useLeagueCtx: () => ({
    openPlayer: () => {}, teamName: (id: number) => `Team ${id}`, league: { id: "test" }, myTeamId: 1,
    teams: [{ id: 1, name: "Team 1" }, { id: 2, name: "Team 2" }],
  }),
}));

const side = (team_id: number, verdict: TradeSide["verdict"]): TradeSide => ({
  team_id,
  team_name: `Team ${team_id}`,
  gives: [],
  receives: [],
  auto_drops: [],
  auto_adds: [],
  open_spot_adds: [],
  counted_as_pickups: [],
  return_drops: [],
  before_ros: 1000,
  after_ros: 1000,
  delta_ros: 0,
  delta_pct: 0,
  delta_per_week: 0,
  delta_vs_roster_per_week: 0,
  delta_this_week: 0,
  delta_playoffs: 0,
  raw_value_delta: 0,
  before_playoff_odds: null,
  after_playoff_odds: null,
  before_title_odds: null,
  after_title_odds: null,
  verdict,
});

it("tells the manager to hold when their target would only come at a lineup cost", async () => {
  api.mockResolvedValueOnce({
    partner_id: 2, partner_name: "Team 2", get: ["17"], get_names: ["Target Player"],
    offers: [], closest: [], requester_blocked: 36, checked: { "2-for-1": 48 },
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/trades?tab=target&target=17&from=2"]}>
          <TradesPage />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  expect(await screen.findByText("Hold your roster for now")).toBeInTheDocument();
  expect(screen.getByText(/36 packages met the other team's threshold/)).toBeInTheDocument();
  expect(screen.queryByText(/Top qualifying offer/)).not.toBeInTheDocument();
});

const trade = (fairness: TradeEval["fairness"], verdict: TradeSide["verdict"]): TradeEval => ({
  sides: [side(1, verdict), side(2, verdict)],
  players: [],
  math: [],
  summary: "The summary.",
  fairness,
});

describe("TradeResult", () => {
  afterEach(cleanup);

  it("says why a balanced trade is balanced", () => {
    const reason = "A Guy projects 1.4 FP/G more than B Guy, with about the same games left.";
    render(<TradeResult ev={trade({ label: "balanced", partner_accept_likelihood: 0.5, reason }, "neutral")} />);
    expect(screen.getByText(/A Guy projects 1\.4 FP\/G more than B Guy/)).toHaveTextContent("The summary.");
  });

  it("adds nothing to any other trade", () => {
    render(<TradeResult ev={trade({ label: "favors Team 2", partner_accept_likelihood: 0.9, reason: "" }, "advantageous")} />);
    expect(screen.getByText(/The summary\./)).not.toHaveTextContent("projects");
    expect(screen.getByText(/The summary\./)).not.toHaveTextContent("season averages");
  });

  it("shows how the trade looks on the season averages each manager sees", () => {
    const ev = trade({ label: "balanced", partner_accept_likelihood: 0.4, reason: "" }, "neutral");
    ev.sides = [
      { ...ev.sides[0], seen_delta_pct: 0.012, seen_delta_per_week: 16.5 },
      { ...ev.sides[1], seen_delta_pct: -0.017, seen_delta_per_week: -23 },
    ];
    render(<TradeResult ev={ev} />);
    expect(screen.getByText(/The summary\./)).toHaveTextContent(
      /On the season averages each manager sees on ESPN: Team 1 \+16\.5 per week \(\+1\.2%\), Team 2 [−-]23\.0 per week \([−-]1\.7%\)/);
  });

  it("surfaces a player-value gap even when lineup fit is balanced", () => {
    const ev = trade({ label: "balanced", partner_accept_likelihood: 0.5, reason: "" }, "neutral");
    ev.package_check = { comparable: false, concerns: ["The best players are more than 10% apart."] };
    render(<TradeResult ev={ev} />);
    expect(screen.getByText(/Lineup fit is/)).toHaveTextContent("balanced");
    expect(screen.getByText(/fall outside the finder's value limits/)).toBeInTheDocument();
    expect(screen.getByText(/The best players are more than 10% apart/)).toBeInTheDocument();
    expect(screen.queryByText(/sees it as a gain/)).not.toBeInTheDocument();
  });
});
