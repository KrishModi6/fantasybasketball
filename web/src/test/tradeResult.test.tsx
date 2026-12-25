import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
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

  it("names the team the lineup fit favors in a plain sentence", () => {
    render(<TradeResult ev={trade({ label: "favors Team 1", partner_accept_likelihood: 0.2, reason: "" }, "advantageous")} />);
    expect(screen.getByText(/Lineup fit/)).toHaveTextContent("Lineup fit favors Team 1.");
  });

  const graded = (over: Partial<TradeSide>): TradeSide => ({
    ...side(1, "advantageous"), delta_per_week: 12.4, unit: "points", grade: "moderate win", p_gain: 0.78,
    range_low_per_week: -8.1, range_high_per_week: 32.9, delta_near_per_week: -4, before_win: 0.52, after_win: 0.55,
    reason: "+12.4 pts/week for the rest of the season, and 78% likely to help once injuries and form play out.",
    advantages: ["Gains points from BLK (+9 a week)"], disadvantages: ["Loses points from AST (-5 a week)"],
    risks: ["A Guy is expected to miss about 3 more games"], stats: [], categories: [], ...over,
  });

  it("leads with the grade, why, the range and the chance it helps", () => {
    const ev = trade({ label: "favors Team 1", partner_accept_likelihood: 0.4, reason: "" }, "neutral");
    ev.sides = [graded({}), graded({ team_id: 2, team_name: "Team 2", grade: "strong loss", verdict: "disadvantageous", p_gain: 0.1 })];
    render(<TradeResult ev={ev} />);
    expect(screen.getByText("moderate win").closest(".tag")).toHaveClass("up");
    expect(screen.getByText("strong loss").closest(".tag")).toHaveClass("down");
    expect(screen.queryByText("advantageous")).toBeNull();
    expect(screen.getAllByText(/78% likely to help/)).toHaveLength(2);
    expect(screen.getAllByText("−8.1 to +32.9")).toHaveLength(2);
    expect(screen.getByText("78%")).toBeInTheDocument();
    expect(screen.getAllByText("52% → 55%")).toHaveLength(2);
    expect(screen.getAllByRole("heading", { name: "Risks" })).toHaveLength(2);
    expect(screen.getAllByText("Gains points from BLK (+9 a week)")).toHaveLength(2);
    expect(screen.queryByText(/deadline/)).toBeNull();
  });

  it("falls back to the verdict on a trade an older version saved", () => {
    render(<TradeResult ev={trade({ label: "win-win", partner_accept_likelihood: 0.5, reason: "" }, "advantageous")} />);
    expect(screen.getAllByText("advantageous")[0]!.closest(".tag")).toHaveClass("up");
    expect(screen.queryByText("Chance it helps")).toBeNull();
    expect(screen.queryByText("80% range")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Risks" })).toBeNull();
  });

  it("shows each category's win chance in a category league, in categories a week", () => {
    const ev = trade({ label: "balanced", partner_accept_likelihood: 0.5, reason: "" }, "neutral");
    const cats: TradeSide["categories"] = [
      { category: "BLK", before: 0.44, after: 0.57, delta: 0.13, change: "gained", before_total: 20, after_total: 24 },
    ];
    ev.sides = [graded({ unit: "categories", delta_per_week: 0.21, categories: cats }), side(2, "neutral")];
    render(<TradeResult ev={ev} />);
    expect(screen.getByText("+0.21")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Team 1 by category" })).getByText("BLK").closest("tr")).toHaveTextContent("BLK44%57%+13%");
    expect(screen.queryByRole("table", { name: "Team 2 by category" })).toBeNull();
  });

  it("says when the trade deadline has passed", () => {
    render(<TradeResult ev={{ ...trade({ label: "balanced", partner_accept_likelihood: 0.5, reason: "" }, "neutral"), closed: true }} />);
    expect(screen.getByText(/trade deadline has passed/)).toHaveTextContent("what-if");
  });
});
