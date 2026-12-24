import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Search } from "../components/Search";
import { leagueTabs } from "../lib/nav";
import type { League } from "../lib/types";

const api = vi.hoisted(() => vi.fn());
vi.mock("../lib/api", () => ({ api }));

const league = {
  id: "L1", settings: { scoring: { kind: "points" } },
  teams: [
    { id: 1, name: "Hoop Dreams", abbrev: "HD", owner_name: "Sam" },
    { id: 2, name: "Tatum Tots", abbrev: "TOT", owner_name: "Alex" },
  ],
} as unknown as League;
const player = (id: string, name: string, fantasy_team_id: number | null = null) =>
  ({ id, name, pro_team: "BOS", positions: ["SF"], injury_status: "ACTIVE", fantasy_team_id });

const opened = vi.fn();
const Where = () => <output data-testid="path">{useLocation().pathname}</output>;
const show = (admin = false) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={["/l/L1"]}>
      <Search league={league} pages={leagueTabs("/l/L1", admin)} openPlayer={opened} />
      <textarea aria-label="A note" />
      <Where />
    </MemoryRouter>
  </QueryClientProvider>,
);
const field = () => screen.getByRole("combobox", { name: /Search players/ });
const type = (value: string) => fireEvent.change(field(), { target: { value } });
/** Lets the pause after typing pass, and whatever the server already answered arrive. */
const settle = async () => {
  await act(() => vi.advanceTimersByTimeAsync(200));
  await act(() => vi.advanceTimersByTimeAsync(10));
};
const options = () => screen.queryAllByRole("option").map((o) => o.firstChild!.textContent);
const path = () => screen.getByTestId("path").textContent;

beforeEach(() => {
  vi.useFakeTimers();
  api.mockReset().mockResolvedValue({ players: [] });
  opened.mockReset();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("the search bar", () => {
  it("finds players, teams and pages, and asks the server once typing stops", async () => {
    api.mockResolvedValue({ players: [player("7", "Jayson Tatum", 1), player("8", "Someone Tate")] });
    show();
    fireEvent.focus(field());
    type("t");
    type("ta");
    expect(api).not.toHaveBeenCalled();
    await settle();
    expect(api).toHaveBeenCalledTimes(1);
    expect(api).toHaveBeenCalledWith("/api/leagues/L1/players?status=all&q=ta&limit=8");
    expect(options()).toEqual(["Jayson Tatum", "Someone Tate", "Tatum Tots"]);
    expect(within(screen.getByRole("group", { name: "Players" })).getByText("BOS · SF · Hoop Dreams")).toBeInTheDocument();
    expect(screen.getByText("BOS · SF · Free agent")).toBeInTheDocument();
    type("trad");
    await settle();
    expect(options()).toEqual(["Trades"]);
  });

  it("takes names with or without their accents, apostrophes and hyphens", async () => {
    api.mockResolvedValue({ players: [player("77", "Luka Dončić"), player("5", "De'Aaron Fox"), player("9", "Shai Gilgeous-Alexander")] });
    show();
    fireEvent.focus(field());
    for (const [typed, found] of [["doncic", "Luka Dončić"], ["Dončić", "Luka Dončić"], ["deaaron", "De'Aaron Fox"],
      ["De\u2019Aaron", "De'Aaron Fox"], ["gilgeous alex", "Shai Gilgeous-Alexander"]] as const) {
      type(typed);
      await settle();
      expect(options()).toEqual([found]);
    }
    expect(api).toHaveBeenCalledWith("/api/leagues/L1/players?status=all&q=doncic&limit=8");
  });

  it("says who's on waivers, and when the players can't be looked up", async () => {
    api.mockResolvedValue({ players: [{ ...player("8", "Someone Tate"), on_waivers: true }] });
    show();
    fireEvent.focus(field());
    type("tate");
    await settle();
    expect(screen.getByText("BOS · SF · Waivers")).toBeInTheDocument();
    api.mockRejectedValue(new Error("no connection"));
    type("tat");
    await settle();
    expect(screen.getByText("Couldn't look up players. Try again in a moment.")).toBeInTheDocument();
    expect(options()).toEqual(["Tatum Tots"]); // teams and pages are still found
  });

  it("offers only the pages this person can open", async () => {
    show();
    fireEvent.focus(field());
    type("admin");
    await settle();
    expect(screen.getByText('Nothing matches "admin".')).toBeInTheDocument();
    cleanup();
    show(true);
    fireEvent.focus(field());
    type("admin");
    expect(options()).toEqual(["Admin"]);
  });

  it("ignores an answer to something typed earlier", async () => {
    const answers: Record<string, (v: unknown) => void> = {};
    api.mockImplementation((url: string) => new Promise((resolve) => { answers[new URL(url, "http://x").searchParams.get("q")!] = resolve; }));
    show();
    fireEvent.focus(field());
    type("jok");
    await settle();
    type("cur");
    await settle();
    answers.cur!({ players: [player("30", "Stephen Curry")] });
    await settle();
    expect(options()).toEqual(["Stephen Curry"]);
    answers.jok!({ players: [player("15", "Nikola Jokic")] });
    await settle();
    expect(options()).toEqual(["Stephen Curry"]);
    // While the next answer is on its way, a name that no longer matches is gone too.
    type("curx");
    expect(options()).toEqual([]);
    expect(screen.getByText("Searching…")).toBeInTheDocument();
  });

  it("opens with / or Ctrl+K, but not while typing somewhere else", () => {
    show();
    const note = screen.getByLabelText("A note");
    note.focus();
    fireEvent.keyDown(note, { key: "/" });
    fireEvent.keyDown(note, { key: "k", ctrlKey: true });
    expect(field()).not.toHaveFocus();
    note.blur();
    fireEvent.keyDown(document.body, { key: "/" });
    expect(field()).toHaveFocus();
    fireEvent.keyDown(field(), { key: "Escape" });
    expect(field()).not.toHaveFocus();
    fireEvent.keyDown(document.body, { key: "k", metaKey: true });
    expect(field()).toHaveFocus();
  });

  it("moves with the arrow keys and opens the choice with Enter", async () => {
    api.mockResolvedValue({ players: [player("7", "Jayson Tatum", 1)] });
    show();
    fireEvent.focus(field());
    type("tat");
    await settle();
    expect(screen.getByRole("option", { name: /Jayson Tatum/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(field(), { key: "ArrowDown" });
    const team = screen.getByRole("option", { name: /Tatum Tots/ });
    expect(team).toHaveAttribute("aria-selected", "true");
    expect(field()).toHaveAttribute("aria-activedescendant", team.id);
    fireEvent.keyDown(field(), { key: "Enter" });
    expect(path()).toBe("/l/L1/team/2");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(field()).toHaveValue("");
  });

  it("opens a player's card, and a page", async () => {
    api.mockResolvedValue({ players: [player("7", "Jayson Tatum", 1)] });
    show();
    fireEvent.focus(field());
    type("jayson");
    await settle();
    fireEvent.click(screen.getByRole("option", { name: /Jayson Tatum/ }));
    expect(opened).toHaveBeenCalledWith("7");
    expect(path()).toBe("/l/L1"); // the card opens over the page you're on
    fireEvent.focus(field());
    type("rank");
    fireEvent.keyDown(field(), { key: "Enter" });
    expect(path()).toBe("/l/L1/rankings");
  });

  it("closes with Escape or a click elsewhere", () => {
    show();
    fireEvent.focus(field());
    type("trades");
    expect(field()).toHaveAttribute("aria-expanded", "true");
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("listbox")).toBeNull();
    fireEvent.focus(field());
    expect(options()).toEqual(["Trades"]); // still there to come back to
    fireEvent.keyDown(field(), { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(field()).toHaveValue("");
  });
});
