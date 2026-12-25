import type { TeamStrength } from "./types";

const nf0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

export const fmt0 = (x: number | null | undefined) => (x == null || Number.isNaN(x) ? "–" : nf0.format(x));
export const fmt1 = (x: number | null | undefined) => (x == null || Number.isNaN(x) ? "–" : nf1.format(x));
export const pct = (x: number | null | undefined, digits = 0) =>
  x == null ? "–" : `${(x * 100).toFixed(digits)}%`;
/** The other side's share of a two-way chance, so the two shown add up to 100%: 84.5% and 15.5% would both round up. */
export const pctRest = (x: number) => pct(1 - Math.round(x * 100) / 100);
export const signed = (x: number, digits = 1) => {
  if (Math.abs(x) < 0.5 * 10 ** -digits) return (0).toFixed(digits);
  return `${x > 0 ? "+" : "−"}${Math.abs(x).toFixed(digits)}`;
};
export const signedInt = (x: number) => signed(x, 0).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
export const signedPct = (x: number, digits = 1) => `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(digits)}%`;
const GOOD_TRADE = ["strong win", "moderate win", "slight advantage", "advantageous"];
const BAD_TRADE = ["strong loss", "moderate loss", "slight disadvantage", "disadvantageous"];
/** The colour of a trade side's grade, or of the plain verdict an older version saved. */
export const verdictTone = (v: string | null | undefined) =>
  (v && GOOD_TRADE.includes(v) ? "up" as const : v && BAD_TRADE.includes(v) ? "down" as const : undefined);
/** Decimals for a weekly change: points move by whole numbers, categories won by fractions of one. */
export const weekDigits = (kind: string | null | undefined) => (kind === "categories" ? 2 : 1);
export const record = (w: number, l: number, t = 0) => (t ? `${w}–${l}–${t}` : `${w}–${l}`);
export const count = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;
type Projected = { proj_wins: number; proj_ties: number; proj_games: number; byes: number };
/** The projected final record in whole games: expected wins rounded, the rest losses (and the ties so far),
 * so it adds up to the team's games. Rounding wins and losses each on their own could make it a game more. */
export const projRecord = (t: Projected) => {
  const w = Math.round(t.proj_wins);
  return record(w, t.proj_games - t.proj_ties - w, t.proj_ties);
};
/** What a projected record is made of: the expected wins, out of the team's games and bye weeks. */
export const projRecordNote = (t: Projected) =>
  `${fmt1(t.proj_wins)} expected wins in ${count(t.proj_games, "game")}${t.byes ? ` (${count(t.byes, "bye week")})` : ""}`;
/** Who a team's luck comes from: the player running hottest and the one running coldest, in points a week. */
export const luckNote = (players: { name: string; per_week: number }[]) => {
  const byWeek = [...players].sort((a, b) => b.per_week - a.per_week);
  const hot = byWeek[0], cold = byWeek[byWeek.length - 1];
  return [
    hot && hot.per_week >= 0.5 ? `hottest ${hot.name} ${signed(hot.per_week, 0)}` : "",
    cold && cold.per_week <= -0.5 ? `coldest ${cold.name} ${signed(cold.per_week, 0)}` : "",
  ].filter(Boolean).join(", ");
};
/** Which weeks a power score looks at: the next few (what teams are ranked by) or the rest of the season. */
export type PowerView = "near" | "ros";
export const nearLabel = (weeks = 3) => (weeks === 0 ? "Season so far" : weeks === 1 ? "This week" : `Next ${weeks} weeks`);
export const ordinal = (n: number) => {
  const tail = n % 100 >= 10 && n % 100 <= 20 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${tail}`;
};
/** How a power score is made up: the weeks played (all-play, or the record without weekly scores), then the projection. */
export const powerMix = (
  t: Pick<TeamStrength, "wins" | "losses" | "ties" | "season_pct" | "season_basis" | "season_weight" | "near_allplay" | "near_weeks" | "projected_allplay">,
  view: PowerView,
) => {
  const ahead = view === "ros" ? "the rest of the season" : t.near_weeks === 1 ? "this week" : `the next ${t.near_weeks} weeks`;
  const projected = `projected for ${ahead} (${pct(view === "ros" ? t.projected_allplay : t.near_allplay)})`;
  if (!(t.season_weight > 0)) return `All ${projected}`;
  const soFar = t.season_basis === "all_play"
    ? `weekly scores so far (beat ${pct(t.season_pct)} of the league)`
    : `this season's record (${record(t.wins, t.losses, t.ties)})`;
  if (t.near_weeks === 0) return `${pct(t.season_weight)} ${soFar}. No weeks are left to project, so the rest is the same for every team`;
  return `${pct(t.season_weight)} ${soFar}, ${pctRest(t.season_weight)} ${projected}`;
};

export function relTime(iso: string | null | undefined): string {
  if (!iso) return "never";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

/** "in 4 min" / "in 1h" until an ISO time; "soon" once it's (nearly) due. */
export function untilTime(iso: string, now = Date.now()): string {
  const m = Math.round((Date.parse(iso) - now) / 60_000);
  if (!(m >= 1)) return "soon";
  return m < 60 ? `in ${m} min` : `in ${Math.round(m / 60)}h`;
}

/**
 * The words for a league's refresh state, in the header and the leagues list. A failed refresh that will be
 * tried again on its own says so, instead of a bare "Refresh failed".
 */
export function syncLabel(status: string, lastSyncedAt: string | null, retryAt?: string | null, now = Date.now()): string {
  if (status === "running") return "Refreshing";
  if (status !== "error") return `Synced ${relTime(lastSyncedAt)}`;
  return retryAt ? `Couldn't refresh · trying again ${untilTime(retryAt, now)}` : "Couldn't refresh";
}

/** A pop-up for a refresh someone asked for that didn't work: what happened, and when it's tried again. */
export function syncFailedText(error: string | null | undefined, retryAt?: string | null, now = Date.now()): string {
  let text = (error ?? "").trim() || "The refresh didn't finish.";
  if (!/[.!?]$/.test(text)) text += ".";
  return retryAt ? `${text} Courtside will try again ${untilTime(retryAt, now)}.` : text;
}

/** "Mon 9:40 PM", in the viewer's time zone. */
export function dayTime(iso: string): string {
  return new Date(iso).toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit" });
}

export function shortDate(iso: string | null | undefined, withDay = false): string {
  if (!iso) return "";
  const d = new Date(iso.length === 10 ? `${iso}T12:00:00` : iso);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(withDay ? { weekday: "short" } : {}) });
}

export const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");

export const injuryShort: Record<string, string> = {
  OUT: "O",
  INJURY_RESERVE: "IR",
  DAY_TO_DAY: "DTD",
  QUESTIONABLE: "Q",
  DOUBTFUL: "D",
  SUSPENSION: "SSPD",
};

export const sourceLabel: Record<string, string> = {
  espn: "ESPN",
  demo: "Demo",
  file: "File import",
  flaim: "Flaim",
};

const NAME_SUFFIX = /^(jr|sr|ii|iii|iv|v)\.?$/i;

/** A player's last name, skipping a suffix: "Jaren Jackson Jr." -> "Jackson". */
export function lastName(name: string): string {
  const parts = name.trim().split(/\s+/);
  while (parts.length > 1 && NAME_SUFFIX.test(parts[parts.length - 1])) parts.pop();
  return parts[parts.length - 1] ?? name;
}

/** "Embiid", "Embiid and George", "Embiid, George and Maxey": teammates by last name, for a short label. */
export function lastNames(names: string[]): string {
  const last = names.map(lastName);
  return last.length <= 1 ? (last[0] ?? "") : `${last.slice(0, -1).join(", ")} and ${last[last.length - 1]}`;
}

/** The Players list's note on a teammate effect: "+12% · Embiid out" or "−5% · Embiid back". */
export function teammateLabel(t: { pct: number; out: { name: string }[]; back: { name: string }[] } | null | undefined): string | undefined {
  if (!t) return undefined;
  const who = t.pct > 0 ? t.out : t.back;
  if (!who.length) return undefined;
  return `${t.pct > 0 ? "+" : "−"}${Math.abs(Math.round(t.pct))}% · ${lastNames(who.map((w) => w.name))} ${t.pct > 0 ? "out" : "back"}`;
}

/** The note by an injured player's name: "out ~6g", or "out for the season" once he isn't expected in another game. */
export function outNote(p: { games_out: number; ros_games: number }): string | undefined {
  if (p.games_out < 1) return undefined;
  return p.ros_games > 0 ? `out ~${fmt0(p.games_out)}g` : "out for the season";
}

/** A name as people type it: lower case, no accents, apostrophes or periods, and a space for a hyphen. The server's
 * player search does the same (plain_name in server/app/routers/analysis.py). */
export function plainName(name: string): string {
  return name.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/-/g, " ").replace(/[^\p{L}\p{N} ]/gu, "")
    .replace(/ +/g, " ").trim();
}
