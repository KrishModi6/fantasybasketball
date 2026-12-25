import { describe, expect, it } from "vitest";
import {
  count, fmt1, luckNote, nearLabel, ordinal, outNote, pct, pctRest, powerMix, projRecord, projRecordNote, record, signed, signedPct, syncFailedText, syncLabel, untilTime,
  verdictTone,
} from "../lib/format";

describe("outNote", () => {
  it("counts the games an injured player should miss, and says when he's done for the season", () => {
    expect(outNote({ games_out: 6.4, ros_games: 30 })).toBe("out ~6g");
    expect(outNote({ games_out: 53, ros_games: 0 })).toBe("out for the season");
    expect(outNote({ games_out: 0.5, ros_games: 40 })).toBeUndefined();
  });
});

describe("refresh status", () => {
  const now = Date.parse("2026-11-16T22:00:00Z");
  const inMin = (m: number) => new Date(now + m * 60_000).toISOString();
  it("says a failed refresh will be tried again, instead of a bare Refresh failed", () => {
    expect(syncLabel("error", inMin(-90), inMin(4), now)).toBe("Couldn't refresh · trying again in 4 min");
    expect(syncLabel("error", inMin(-90), inMin(0.2), now)).toBe("Couldn't refresh · trying again soon");
    expect(syncLabel("error", inMin(-90), null, now)).toBe("Couldn't refresh");
    expect(syncLabel("running", inMin(-90), inMin(4), now)).toBe("Refreshing");
    expect(syncLabel("ok", new Date(Date.now() - 20 * 60_000).toISOString())).toBe("Synced 20m ago");
  });
  it("counts down to the retry", () => {
    expect(untilTime(inMin(5), now)).toBe("in 5 min");
    expect(untilTime(inMin(60), now)).toBe("in 1h");
    expect(untilTime(inMin(-3), now)).toBe("soon");
    expect(untilTime("not a time", now)).toBe("soon");
  });
  it("tells someone who pressed Refresh what happened and when it's tried again", () => {
    expect(syncFailedText("Couldn't reach ESPN: it took too long to answer.", inMin(5), now))
      .toBe("Couldn't reach ESPN: it took too long to answer. Courtside will try again in 5 min.");
    expect(syncFailedText("Unexpected error while syncing: KeyError('x')", inMin(5), now))
      .toBe("Unexpected error while syncing: KeyError('x'). Courtside will try again in 5 min.");
    expect(syncFailedText(null, null, now)).toBe("The refresh didn't finish.");
  });
});

describe("format", () => {
  it("formats signed numbers with a true minus sign", () => {
    expect(signed(3.14)).toBe("+3.1");
    expect(signed(-2)).toBe("−2.0");
    expect(signed(0.01)).toBe("0.0");
  });
  it("formats percentages and records", () => {
    expect(pct(0.256)).toBe("26%");
    for (const x of [0, 0.045, 0.155, 0.5, 0.845, 0.996, 1]) expect(parseInt(pct(x)) + parseInt(pctRest(x))).toBe(100);
    expect(signedPct(-0.0123)).toBe("−1.2%");
    expect(record(7, 3)).toBe("7–3");
    expect(record(7, 3, 1)).toBe("7–3–1");
    expect(fmt1(null)).toBe("–");
  });
  it("rounds a projected record so it adds up to the team's games", () => {
    // 8.5–8.5 would show 9–9 with wins and losses each rounded: one game too many.
    expect(projRecord({ proj_wins: 8.5, proj_ties: 0, proj_games: 17, byes: 2 })).toBe("9–8");
    expect(projRecord({ proj_wins: 12.49, proj_ties: 0, proj_games: 16, byes: 3 })).toBe("12–4");
    expect(projRecord({ proj_wins: 9.5, proj_ties: 1, proj_games: 16, byes: 3 })).toBe("10–5–1");
    expect(projRecordNote({ proj_wins: 12.49, proj_ties: 0, proj_games: 16, byes: 3 })).toBe("12.5 expected wins in 16 games (3 bye weeks)");
    expect(projRecordNote({ proj_wins: 10, proj_ties: 0, proj_games: 19, byes: 0 })).toBe("10.0 expected wins in 19 games");
  });
  it("names the players behind a team's luck", () => {
    const players = [{ name: "Jamal Murray", per_week: -24.3 }, { name: "Fred VanVleet", per_week: 18.6 }, { name: "Paul Reed", per_week: 0.2 }];
    expect(luckNote(players)).toBe("hottest Fred VanVleet +19, coldest Jamal Murray −24");
    expect(luckNote([{ name: "Paul Reed", per_week: 0.2 }])).toBe("");
    expect(luckNote([])).toBe("");
  });
  it("says what a power score is made of", () => {
    const t = { wins: 1, losses: 5, ties: 0, near_allplay: 0.31, near_weeks: 3, projected_allplay: 0.43, season_pct: 0.367, season_weight: 0.21 };
    expect(powerMix({ ...t, season_basis: "all_play" }, "near")).toBe("21% weekly scores so far (beat 37% of the league), 79% projected for the next 3 weeks (31%)");
    expect(powerMix({ ...t, season_basis: "all_play" }, "ros")).toBe("21% weekly scores so far (beat 37% of the league), 79% projected for the rest of the season (43%)");
    expect(powerMix({ ...t, season_basis: "record", near_weeks: 1 }, "near")).toBe("21% this season's record (1–5), 79% projected for this week (31%)");
    expect(powerMix({ ...t, season_basis: "all_play", near_weeks: 0 }, "near")).toBe("21% weekly scores so far (beat 37% of the league). No weeks are left to project, so the rest is the same for every team");
    expect(powerMix({ ...t, season_basis: null, season_pct: null, season_weight: 0 }, "near")).toBe("All projected for the next 3 weeks (31%)");
  });
  it("names the weeks ahead and a rank", () => {
    expect([nearLabel(3), nearLabel(1), nearLabel(undefined), nearLabel(0)]).toEqual(["Next 3 weeks", "This week", "Next 3 weeks", "Season so far"]);
    expect([1, 2, 3, 4, 11, 12, 21].map(ordinal)).toEqual(["1st", "2nd", "3rd", "4th", "11th", "12th", "21st"]);
  });
  it("colours a trade's grade, and the plain verdict of an older one", () => {
    expect(["strong win", "moderate win", "slight advantage", "advantageous"].map(verdictTone)).toEqual(["up", "up", "up", "up"]);
    expect(["strong loss", "moderate loss", "slight disadvantage", "disadvantageous"].map(verdictTone)).toEqual(["down", "down", "down", "down"]);
    expect(["fair", "neutral", null].map(verdictTone)).toEqual([undefined, undefined, undefined]);
  });
  it("counts with a plural", () => {
    expect(count(1, "team")).toBe("1 team");
    expect(count(7, "team")).toBe("7 teams");
  });
});
