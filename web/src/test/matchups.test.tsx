import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OddsByDay, WeekResults, weekLabel } from "../pages/MatchupsPage";
import type { OddsHistory, OddsPoint, WeekResult } from "../lib/types";

vi.mock("../components/Layout", () => ({ useLeagueCtx: () => ({}) }));
afterEach(cleanup);

const row = (over: Partial<WeekResult>): WeekResult => ({
  home_id: 1, away_id: 2, home_name: "Hoop Dreams", away_name: "Team Tacos",
  home_score: 1412.5, away_score: 1358, winner: "HOME", consolation: false, ...over,
});

describe("past weeks on the Matchups page", () => {
  it("are in the week picker, marked final", () => {
    const week = { matchup_period: 3, start: "2026-11-02", end: "2026-11-08", is_current: false, is_playoff: false, is_final: true };
    expect(weekLabel(week)).toBe("Week 3 (Nov 2–Nov 8), final");
    expect(weekLabel({ ...week, matchup_period: 5, is_current: true, is_final: false })).toMatch(/, live$/);
  });

  it("show the final scores, the winner in bold and how your week went", () => {
    render(<WeekResults title="Week 3 results" points myTeamId={1} rows={[
      row({}),
      row({ home_id: 3, away_id: 4, home_name: "Bench Mob", away_name: "Paint Kings", home_score: 1200, away_score: 1250.5, winner: "AWAY" }),
    ]} />);
    expect(screen.getByText("You beat Team Tacos, 1,412.5 to 1,358.0.")).toBeInTheDocument();
    const mine = screen.getByText("Hoop Dreams (you)").closest("tr")!;
    expect(mine).toHaveClass("mine");
    expect(within(mine).getByText("1,412.5")).toHaveClass("strong");
    expect(within(mine).getByText("54.5")).toBeInTheDocument(); // the margin
    expect(screen.getByText("Paint Kings")).toHaveClass("strong");
    expect(screen.getByText("Bench Mob")).not.toHaveClass("strong");
  });

  it("say so when you lost or tied, and mark consolation games", () => {
    const { rerender } = render(<WeekResults title="Playoffs results" points myTeamId={2} rows={[row({ consolation: true })]} />);
    expect(screen.getByText("You lost to Hoop Dreams, 1,358.0 to 1,412.5.")).toBeInTheDocument();
    expect(screen.getByText(/consolation/)).toBeInTheDocument();
    rerender(<WeekResults title="Week 4 results" points={false} myTeamId={1} rows={[row({ home_score: 4, away_score: 4, winner: "TIE" })]} />);
    expect(screen.getByText("You tied Team Tacos, 4 to 4.")).toBeInTheDocument();
    expect(screen.getByText("Tie")).toBeInTheDocument();
  });
});

const point = (at: string, a_win: number, a_score = 0, b_score = 0): OddsPoint => ({
  at, period: 1, a_win, b_win: 1 - a_win, tie: 0, a_score, b_score,
});

// Week 1 runs from opening night, Tue Oct 20, to Sun Oct 26 (US Eastern): odds saved going into its first two
// days, nothing for the third.
const history = (over: Partial<OddsHistory> = {}): OddsHistory => {
  const mon = point("2026-10-20T13:00:00+00:00", 0.55);
  const tue = point("2026-10-21T03:30:00+00:00", 0.63, 210.5, 150);
  return {
    matchup_period: 1, team_a: 1, team_b: 2, scoring: "points", scheduled: true,
    start: "2026-10-20T00:00:00-04:00", end: "2026-10-27T00:00:00-04:00",
    points: [mon, tue],
    days: [
      { period: 1, date: "2026-10-20", odds: mon },
      { period: 2, date: "2026-10-21", odds: tue },
      { period: 3, date: "2026-10-22", odds: null },
    ],
    result: null,
    ...over,
  };
};

describe("win chance by day", () => {
  it("shows the odds going into each day and how much they moved", () => {
    render(<OddsByDay data={history()} aName="skibdi bap bap" bName="Team Tacos" />);
    const mon = screen.getByText("Tue, Oct 20").closest("tr")!;
    expect(within(mon).getByText("55%")).toBeInTheDocument();
    expect(within(mon).getByText("45%")).toBeInTheDocument();
    const tue = screen.getByText("Wed, Oct 21").closest("tr")!;
    expect(within(tue).getByText("63%")).toBeInTheDocument();
    expect(within(tue).getByText("+8%")).toHaveClass("pos");
    expect(within(tue).getByText("210.5 – 150.0")).toBeInTheDocument();
    expect(within(screen.getByText("Thu, Oct 22").closest("tr")!).getByText("Not refreshed")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "skibdi bap bap's chance to win through the week" })).toBeInTheDocument();
  });

  it("ends a finished week with its result", () => {
    render(<OddsByDay data={history({ result: { a_score: 1167, b_score: 1237, winner: "B" } })} aName="Me" bName="Them" />);
    const final = screen.getByText("Final").closest("tr")!;
    expect(within(final).getByText("Lost")).toBeInTheDocument();
    expect(within(final).getByText("Won")).toBeInTheDocument();
    expect(within(final).getByText("1,167.0 – 1,237.0")).toBeInTheDocument();
  });

  it("shows the nearest saved reading on hover or tap, with each team's actual odds and score", () => {
    const data = history();
    data.points[1] = { ...data.points[1]!, b_win: 0.35, tie: 0.02 };
    render(<OddsByDay data={data} aName="Me" bName="Them" />);
    const chart = screen.getByRole("img", { name: "Me's chance to win through the week" });
    vi.spyOn(chart, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 600, 120));
    fireEvent(chart, new MouseEvent("pointermove", { bubbles: true, clientX: 84, clientY: 45 }));
    const reading = within(screen.getByRole("tooltip"));
    expect(reading.getByText("63%")).toBeInTheDocument();
    expect(reading.getByText("35%")).toBeInTheDocument();
    expect(reading.getByText("210.5 – 150.0")).toBeInTheDocument();
    fireEvent(chart, new MouseEvent("pointermove", { bubbles: true, clientX: 500, clientY: 50 }));
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
    fireEvent.click(chart, { clientX: 32, clientY: 54 });
    expect(within(screen.getByRole("tooltip")).getByText("55%")).toBeInTheDocument();
  });

  it("lets the keyboard explore the first, next and live readings", () => {
    render(<OddsByDay data={history()} aName="Me" bName="Them" now={{ a_win: 0.58, b_win: 0.42, a_score: null, b_score: null }} />);
    const chart = screen.getByRole("img", { name: "Me's chance to win through the week" });
    fireEvent.focus(chart);
    expect(within(screen.getByRole("tooltip")).getByText("Now · live simulation")).toBeInTheDocument();
    expect(within(screen.getByRole("tooltip")).queryByText("Score")).not.toBeInTheDocument();
    fireEvent.keyDown(chart, { key: "Home" });
    expect(within(screen.getByRole("tooltip")).getByText("55%")).toBeInTheDocument();
    fireEvent.keyDown(chart, { key: "ArrowRight" });
    expect(within(screen.getByRole("tooltip")).getByText("63%")).toBeInTheDocument();
    fireEvent.keyDown(chart, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });

  it("ends a week in progress with the live simulation", () => {
    render(<OddsByDay data={history()} aName="Me" bName="Them" now={{ a_win: 0.58, b_win: 0.42, a_score: 400, b_score: 380 }} />);
    const now = screen.getByText("Now").closest("tr")!;
    expect(within(now).getByText("58%")).toBeInTheDocument();
    expect(within(now).getByText("−5%")).toHaveClass("neg"); // from Tuesday's 63%
    expect(within(now).getByText("400.0 – 380.0")).toBeInTheDocument();
  });

  it("explains a week with nothing saved, and stays out of the way for teams that don't meet", () => {
    const { container, rerender } = render(<OddsByDay data={history({ points: [], days: history().days.map((d) => ({ ...d, odds: null })) })} aName="Me" bName="Them" />);
    expect(screen.getByText("No odds saved for this week")).toBeInTheDocument();
    rerender(<OddsByDay data={history({ scheduled: false, points: [], days: [] })} aName="Me" bName="Them" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("can be picked from a finished week's results", () => {
    const onSelect = vi.fn();
    const other = row({ home_id: 3, away_id: 4, home_name: "Bench Mob", away_name: "Paint Kings" });
    render(<WeekResults title="Week 1 results" points myTeamId={1} rows={[row({}), other]} selected={[1, 2]} onSelect={onSelect} />);
    expect(screen.getByText(/Select a row to see how its odds moved/)).toBeInTheDocument();
    expect(screen.getByText("Hoop Dreams (you)").closest("tr")).toHaveClass("mine", "selected");
    fireEvent.click(screen.getByText("Bench Mob"));
    expect(onSelect).toHaveBeenCalledWith(other);
  });
});
