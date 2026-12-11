import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { rememberPath, rememberedPath } from "../lib/nav";
import { readScouts, useWatchlist, WatchProvider } from "../lib/watchlist";

function WatchTest() {
  const watch = useWatchlist()!;
  return <>
    <button onClick={() => watch.update({ id: "7", name: "Guard", note: "check minutes" })}>Save</button>
    <button onClick={() => watch.remove("7")}>Remove</button>
    {watch.saved.map(p => <p key={p.id}>{p.note}</p>)}
    {watch.temporary && <span>Temporary</span>}
  </>;
}

afterEach(() => {
  vi.restoreAllMocks();
  cleanup();
  localStorage.clear();
});

describe("desk storage", () => {
  it("restores notes only for the active league and account", () => {
    const view = (key: string) => <WatchProvider key={key} storageKey={key}><WatchTest /></WatchProvider>;
    const { rerender } = render(view("A"));
    fireEvent.click(screen.getByText("Save"));
    fireEvent.click(screen.getByText("Save"));
    expect(readScouts("A")).toHaveLength(1);
    rerender(view("B"));
    expect(screen.queryByText("check minutes")).toBeNull();
    rerender(view("A"));
    expect(screen.getByText("check minutes")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Remove"));
    expect(readScouts("A")).toEqual([]);
  });
  it("can continue in memory with corrupt or inaccessible storage", () => {
    localStorage.setItem("A", "{");
    expect(readScouts("A")).toEqual([]);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("quota"); });
    render(<WatchProvider storageKey="A"><WatchTest /></WatchProvider>);
    fireEvent.click(screen.getByText("Save"));
    expect(screen.getByText("Temporary")).toBeInTheDocument();
    expect(screen.getByText("check minutes")).toBeInTheDocument();
  });
  it("reopens a matchup without silently carrying over hypothetical absences", () => {
    rememberPath("/l/1/matchups", "?mp=3&a=1&b=2&sit=44&sit=67&player=5");
    expect(rememberedPath()).toBe("/l/1/matchups?mp=3&a=1&b=2");
  });
});
