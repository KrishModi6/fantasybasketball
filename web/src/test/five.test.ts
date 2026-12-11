import { describe, expect, it } from "vitest";
import { bestFive } from "../lib/five";

const roster = [
  { id: "combo", positions: ["PG", "SG"], score: 50 },
  { id: "point", positions: ["PG"], score: 45 },
  { id: "wing", positions: ["SG"], score: 30 },
];
const solve = (players: typeof roster) => bestFive(players, p => p.score);

describe("position comparison", () => {
  it("moves the best guard to the other position to maximize the pair", () => {
    expect(solve(roster)).toEqual({ total: 95, slots: { PG: roster[1], SG: roster[0] } });
  });
  it("never fills two slots with the same player and recomputes after a scratch", () => {
    expect(solve(roster.slice(0, 1)).total).toBe(50);
    expect(solve(roster.slice(1)).total).toBe(75);
    expect(solve([])).toEqual({ slots: {}, total: 0 });
  });
  it("still fills a position with a negative category value", () => {
    expect(solve([{ id: "c", positions: ["C"], score: -3 }]).slots.C?.id).toBe("c");
  });
});
