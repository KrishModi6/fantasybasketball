import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QuickMoves } from "../pages/OverviewPage";
import { Improve } from "../pages/TeamPage";
import type { TeamReport } from "../lib/types";

const report = vi.hoisted(() => ({ data: null as unknown }));
vi.mock("../lib/queries", () => ({ useTeamReport: () => report }));
vi.mock("../components/Layout", () => ({ useLeagueCtx: () => ({ league: { id: "L1" }, openPlayer: () => {} }) }));
afterEach(cleanup);

const move = (over: Partial<TeamReport["moves"][number]>): TeamReport["moves"][number] => ({
  add: "1", add_name: "New Guy", drop: null, drop_name: null, to_ir: null, to_ir_name: null,
  delta_ros: 90, delta_per_week: 12.5, delta_this_week: 8, reasons: ["You have an open roster spot"], on_waivers: false, ...over,
});
const stream = (over: Partial<TeamReport["streaming"]["moves"][number]>): TeamReport["streaming"]["moves"][number] => ({
  add: "5", add_name: "Streamer", drop: "6", drop_name: "Deep Bench", on_waivers: false,
  games_this_week: 2, delta_this_week: 31, win_prob_gain: 0.042, ros_cost: 0, ...over,
});
const data: TeamReport = {
  weaknesses: [],
  moves: [move({}), move({ add: "2", add_name: "Second Guy", to_ir: "9", to_ir_name: "Hurt Star" }),
    move({ add: "3", add_name: "Third Guy", drop: "4", drop_name: "Old Guy" })],
  streaming: {
    days_left: 4, acquisition_limit: 7, adds_used: 5, adds_left: 2, win_prob: 0.55,
    moves: [stream({}), stream({ add: "7", add_name: "Costly Add", drop_name: "Good Bench", ros_cost: 40 })],
    plan: {
      steps: [
        { period: 64, date: "2026-12-23", add: "5", add_name: "Streamer", drop: null, drop_name: null, games: 1, on_waivers: false },
        { period: 66, date: "2026-12-25", add: "8", add_name: "Friday Guy", drop: "5", drop_name: "Streamer", games: 1, on_waivers: false },
      ],
      adds: 2, delta_this_week: 44, win_prob_gain: 0.06, ros_cost: 0,
    },
  },
};

const row = (name: string) => screen.getAllByText(name)[0]!.closest("tr")!;

describe("a pickup that drops nobody", () => {
  it("says so on Overview", () => {
    report.data = data;
    const { container } = render(<MemoryRouter><QuickMoves teamId={1} /></MemoryRouter>);
    expect(row("New Guy")).toHaveTextContent("Nobody: open spot");
    expect(row("Second Guy")).toHaveTextContent("Nobody: move Hurt Star to IR first");
    expect(row("Third Guy")).toHaveTextContent("Old Guy");
    expect(container).not.toHaveTextContent("null");
  });

  it("says so on the team page, for moves, streaming and the day-by-day plan", () => {
    report.data = data;
    const { container } = render(<Improve teamId={1} />);
    expect(row("New Guy")).toHaveTextContent("Nobody: open spot");
    expect(row("Second Guy")).toHaveTextContent("Nobody: move Hurt Star to IR first");
    expect(screen.getByText("4 days left in the matchup, 2 of 7 adds left. 55% to win with today's roster.")).toBeInTheDocument();
    // The bench player dropped costs nothing the rest of the season; the other one does.
    expect(within(row("Deep Bench")).getByText("none")).toBeInTheDocument();
    expect(within(row("Deep Bench")).getByText("+4.2%")).toBeInTheDocument();
    expect(within(row("Good Bench")).getByText("−40")).toBeInTheDocument();
    const plan = screen.getByText("Friday Guy").closest("table")!;
    const steps = within(plan).getAllByRole("row").slice(1);
    expect(steps[0]).toHaveTextContent("Wed, Dec 23StreamerNobody: open spot");
    expect(steps[1]).toHaveTextContent("Fri, Dec 25Friday GuyStreamer");
    expect(screen.getByText(/One roster spot, 2 adds: \+44\.0 points this week and \+6\.0% to win\. It costs nothing the rest of the season/)).toBeInTheDocument();
    expect(container).not.toHaveTextContent("null");
  });

  it("starts the day-by-day plan with the move to IR that opens the spot", () => {
    const [first, ...rest] = data.streaming.plan!.steps;
    const plan = { ...data.streaming.plan!, steps: [{ ...first!, to_ir: "9", to_ir_name: "Hurt Star" }, ...rest] };
    report.data = { ...data, streaming: { ...data.streaming, plan } };
    render(<Improve teamId={1} />);
    const steps = within(screen.getByText("Friday Guy").closest("table")!).getAllByRole("row").slice(1);
    expect(steps[0]).toHaveTextContent("Wed, Dec 23StreamerNobody: move Hurt Star to IR first");
  });

  it("copes with a week that has no adds left", () => {
    report.data = { ...data, streaming: { days_left: 3, acquisition_limit: 7, adds_used: 7, adds_left: 0, moves: [], plan: null } };
    render(<Improve teamId={1} />);
    expect(screen.getByText("No adds left this week")).toBeInTheDocument();
    expect(screen.queryByText("Day-by-day plan")).toBeNull();
  });
});
