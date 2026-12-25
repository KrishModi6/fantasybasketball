export interface User {
  id: string;
  email: string;
  display_name: string;
}

export interface LeagueSummary {
  id: string;
  name: string;
  season: number;
  source: "espn" | "demo" | "file" | "flaim";
  role: "owner" | "member";
  team_id: number | null;
  member_count: number;
  team_count: number | null; // null before the first sync
  sync_status: string;
  retry_at?: string | null; // after a failed refresh: when it's tried again on its own
  last_synced_at: string | null;
}

export interface TeamRef {
  id: number;
  name: string;
  abbrev: string;
  owner_name: string | null;
  wins: number;
  losses: number;
  ties: number;
  points_for: number;
  points_against: number;
  claimed_by: string | null;
}

export interface Scoring {
  kind: "points" | "categories";
  points: Record<string, number>;
  categories: string[];
}

export interface League {
  id: string;
  name: string;
  season: number;
  source: LeagueSummary["source"];
  sync: {
    status: string;
    error: string | null;
    last_synced_at: string | null;
    interval_hours: number;
    retry_at?: string | null; // after a failed refresh: when it's tried again on its own
  };
  connector: { espn_league_id: string | null; has_cookies: boolean | null; shared_by: string | null };
  me: { role: "owner" | "member"; team_id: number | null; is_admin: boolean } | null;
  member_count: number;
  teams: TeamRef[];
  settings: {
    scoring: Scoring;
    roster_slots: Record<string, number>;
    team_count: number;
    regular_season_matchups: number;
    playoff_teams: number;
    playoff_round_weeks: number[];
    acquisition_limit_per_matchup: number | null;
    trade_deadline: string | null;
    lineup_lock: string;
    unsupported?: string[]; // what the numbers don't cover in the league's scoring, in whole sentences
    current_matchup_period: number;
    current_period: number;
    today: string | null;
    live_window: [string, string] | null; // today's first tip-off until the last game should be over
    matchup_periods: Record<string, [string | null, string | null]>;
  } | null;
}

export interface TeammateRef {
  id: string;
  name: string;
  games_out: number; // games of his team's he's expected to miss in the next 7 days
  injury_status: string;
}
export interface TeammateEffect {
  pct: number; // change in his expected points over his games in the next 7 days, in %
  out: TeammateRef[]; // teammates whose absence lifts him, biggest part first
  back: TeammateRef[]; // teammates whose return lowers him
}

export interface PlayerRow {
  id: string;
  name: string;
  pro_team: string;
  positions: string[];
  eligible_slots: string[];
  injury_status: string;
  injury_note: string | null;
  fantasy_team_id: number | null;
  on_waivers: boolean;
  age: number | null;
  ownership_pct: number | null;
  fp_pg: number;
  fp_sd: number;
  preseason_fp_pg: number;
  season_fp_pg: number | null;
  recent_fp_pg: number | null;
  xfp_pg: number | null; // expected FP/G this season from NBA.com tracking (xFP); null without tracking
  luck_pg: number | null; // FP/G this season minus xfp_pg
  today_fp: number | null; // today's game so far, once he has played in it
  today_min: number | null;
  games_played: number;
  mpg: number;
  availability: number;
  games_out: number; // his team's games until he's more likely back from an injury than not
  games_lost: number; // how many the absence should cost him in all, which his value counts
  ros_games: number;
  ros_value: number;
  vorp: number;
  value_pg: number;
  rank: number;
  games_next7: number;
  per_game: Record<string, number>;
  fg_pct: number | null;
  ft_pct: number | null;
  flags: string[];
  // Teammates out (or back) moving his next 7 days by 3% or more: the % change and who causes it.
  teammates: TeammateEffect | null;
  week_fp_pg?: number | null; // projected per game over his next 7 days, with who's in and out; null with no game
  week_fp?: number; // ...and in total, over the games he's expected to play
  gscores?: Record<string, number>;
  // team roster extras
  slot?: string;
  exp_starts?: number;
  exp_games?: number;
  pts_per_week?: number;
}

export interface SourceEstimate {
  source: string;
  weight: number;
  mpg: number;
  availability: number | null;
  fp_pg: number;
  per_game: Record<string, number>;
}
export interface Adjustment {
  kind: string;
  label: string;
  detail: string;
  minutes_pct: number;
  games_out: number;
}

export interface PlayerDetail extends PlayerRow {
  sources: SourceEstimate[];
  adjustments: Adjustment[];
  explanation: { factor: string; fp_pg: number }[];
  in_season_weight: number;
  carryover_games: number;
  carryover_weight: number;
  fp_breakdown: Record<string, number>;
  // This season per NBA.com tracking, per game: each stat as it happened and as his chances were worth.
  xfp: { games: number; per_game: Record<string, { actual: number; expected: number }> } | null;
  game_log: { season: number; period: number; date: string | null; team: string; min: number; fp: number; [k: string]: number | string | null }[];
  seasons: { season: number; label: string; team: string; gp: number; mpg: number | null; fp_pg: number | null; [k: string]: number | string | null }[];
  this_season: PlayerDetail["seasons"][number] | null; // this season's per-game line (with MIN), once he has played
  news: NewsItem[];
  trend: { as_of: string; fp_pg: number; mpg: number; games_out: number }[];
  override: { minutes_pct: number; out_games: number | null; note: string } | null;
}

export interface NewsItem {
  id: string;
  headline: string;
  description: string;
  published: string | null;
  link: string | null;
  players?: { id: string; name: string; fantasy_team_id: number | null }[];
}

export interface TeamStrength {
  team_id: number;
  name: string;
  abbrev: string;
  owner: string | null;
  rank: number;
  power_score: number; // over the next near_weeks weeks: what the ranking goes by
  near_allplay: number;
  near_weeks: number; // 3, fewer at the end of the season
  ros_rank: number;
  ros_score: number; // the same score over the rest of the season
  projected_allplay: number;
  season_pct: number | null; // win rate in the weeks played; null before any
  season_basis: "all_play" | "record" | null; // "record" when the league has no weekly scores
  season_weight: number; // how much of both scores season_pct is
  ppw: number;
  ppw_vs_avg: number;
  luck_ppw: number | null; // pts/week its players ran above (+) or below (−) their xFP; null without tracking
  wins: number;
  losses: number;
  ties: number;
  proj_wins: number;
  proj_losses: number;
  proj_ties: number;
  proj_games: number;
  byes: number;
  playoff_odds: number;
  title_odds: number;
  avg_seed: number;
  current: { matchup_period: number; opponent_id: number; proj_score: number; opp_proj_score: number; win_prob: number } | null;
  previous?: { rank: number; ros_rank: number; power_score: number; days_ago: number } | null; // the ranking about a week ago
  recent_form?: number | null; // all-play win rate over the last form_weeks weeks played; not part of the ranking
  form_weeks?: number;
  explanation: {
    summary: string;
    strengths?: { kind: string; text: string }[];
    weaknesses?: { kind: string; text: string }[];
    stat_breakdown?: { stat: string; pts_per_week: number; league_avg: number; diff: number }[];
    category_win_prob?: { category: string; win_prob: number }[];
    // pickup: a typical waiver pickup counted in an open, streamed or IR spot, not one of the team's players
    players: { player_id: string; name: string; per_week: number; share: number; starts: number; games: number; pickup?: boolean }[];
    depth: { empty_slots_per_week: number; league_avg_empty: number; bench_games_per_week: number; league_avg_bench: number };
    injuries: { player_id: string; name: string; status: string; games_lost: number; fp_lost: number }[];
    schedule: { player_games_per_week: number; league_avg: number };
    luck?: { per_week: number | null; players: { player_id: string; name: string; luck_pg: number; per_week: number }[] };
  };
}

export interface WeeklyPoints {
  scoring: string;
  // Weeks already played (final: true, with results) come first, then the current week and the rest.
  weeks: { matchup_period: number; start: string | null; end: string | null; days: number; playoffs: boolean; current: boolean; final: boolean }[];
  teams: {
    team_id: number;
    name: string;
    abbrev: string;
    owner: string | null;
    weeks: {
      matchup_period: number;
      proj: number | null; // null in a played week
      sd: number | null;
      scored: number | null;
      opponent_id: number | null;
      win_prob: number | null;
      final?: number | null; // played weeks: the final score, the opponent's, and W, L or T
      opp_final?: number | null;
      result?: "W" | "L" | "T" | null;
    }[];
  }[];
  as_of: { date: string | null };
}

export interface TeamDetail {
  id: number;
  name: string;
  abbrev: string;
  owner_name: string | null;
  record: { wins: number; losses: number; ties: number; points_for: number; points_against: number };
  roster: PlayerRow[];
  strength: TeamStrength | null;
  upcoming: { matchup_period: number; start: string | null; end: string | null; proj_mean: number; proj_sd: number; opponent_id: number | null; playoffs: boolean }[];
  ros_total: number;
  weeks_remaining: number;
}

/** Who a pickup replaces. drop is null when the roster has an open spot; to_ir is who goes to IR first to open one.
 * also says who else it costs: the player a full team then has to drop when someone comes off IR. */
export interface PickupMove {
  add: string;
  add_name: string;
  drop: string | null;
  drop_name: string | null;
  to_ir?: string | null;
  to_ir_name?: string | null;
  also?: string | null;
  on_waivers: boolean;
}

export interface StreamMove extends PickupMove {
  games_this_week: number;
  delta_this_week: number;
  win_prob_gain?: number | null; // what it adds to the chance to win this week's matchup
  ros_cost: number; // 0 when the player dropped is one the rest of the season doesn't need
}

/** One roster spot streamed through the week: who to add on which day. */
export interface StreamPlan {
  steps: (PickupMove & { period: number; date: string | null; games: number })[];
  adds: number;
  delta_this_week: number;
  win_prob_gain: number | null;
  ros_cost: number;
}

export interface TeamReport {
  weaknesses: { kind: string; severity: number; title: string; detail: string; player_id?: string }[];
  // In a category league delta_ros and delta_per_week are categories won, delta_this_week fantasy points.
  moves: (PickupMove & { delta_ros: number; delta_per_week: number; delta_this_week: number; reasons: string[] })[];
  streaming: {
    days_left: number;
    acquisition_limit?: number | null;
    adds_used?: number | null;
    adds_left?: number | null;
    win_prob?: number | null; // chance to win this week's matchup with the roster as it is
    moves: StreamMove[];
    plan?: StreamPlan | null;
  };
}

export interface LineupDay {
  period: number;
  date: string | null;
  expected: number;
  starters: { player_id: string; name: string; slot: string; projected: number; confidence: number; alternative: string | null }[];
  bench: { player_id: string; name: string; projected: number }[];
  no_game: { player_id: string; name: string }[];
  out?: { player_id: string; name: string }[]; // his team plays without him
  played?: { player_id: string; name: string }[]; // his game today is already over
}

export type TradeGrade =
  | "strong win" | "moderate win" | "slight advantage" | "fair"
  | "slight disadvantage" | "moderate loss" | "strong loss";

/** A category in a trade: the share of the league the team beats in it in an average week, before and after. */
export interface CategoryChange {
  category: string;
  before: number;
  after: number;
  delta: number;
  change: "gained" | "lost" | "improved" | "weakened" | "steady";
  before_total: number;
  after_total: number;
}

export interface TradeSide {
  team_id: number;
  team_name: string;
  gives: string[];
  receives: string[];
  auto_drops: string[];
  auto_adds: string[];
  open_spot_adds: string[]; // free agents the team's open spots get, with or without the trade
  counted_as_pickups: [string, string][]; // [player, free agent]: traded away or dropped, valued as that pickup
  return_drops: [string, string, string][]; // [dropped, returning IR player or "", ISO date]: when he's back the roster is over its limit
  before_ros: number;
  after_ros: number;
  delta_ros: number;
  delta_pct: number;
  delta_per_week: number;
  delta_vs_roster_per_week: number; // against the roster as it is, without the waiver swaps counted_as_pickups makes
  delta_this_week: number;
  delta_playoffs: number;
  raw_value_delta: number;
  before_playoff_odds: number | null;
  after_playoff_odds: number | null;
  before_title_odds: number | null;
  after_title_odds: number | null;
  verdict: "advantageous" | "neutral" | "disadvantageous";
  /** The same trade on the season averages each manager sees on ESPN; null in a category league. */
  seen_delta_pct?: number | null;
  seen_delta_per_week?: number | null;
  // From 7.4 on. A trade saved by an older version has none of these, only the verdict.
  unit?: "points" | "categories"; // what the per-week and rest-of-season numbers are in
  grade?: TradeGrade;
  reason?: string;
  p_gain?: number; // the chance the trade helps this team
  range_low_per_week?: number; // the change per week, 8 times in 10
  range_high_per_week?: number;
  delta_near_per_week?: number; // over this week and the next two
  before_win?: number | null; // chance to win an average week
  after_win?: number | null;
  advantages?: string[];
  disadvantages?: string[];
  risks?: string[];
  stats?: { stat: string; delta_per_week: number }[];
  categories?: CategoryChange[];
}

export interface TradeMove {
  player_id: string;
  from_team: number;
  to_team: number;
  name?: string; // set by the three-team finder
}

/** One team's line of Courtside's numbers beside a ruling. A trade scored by an older version can lack any of them. */
export interface RulingSide {
  team_id: number;
  team_name: string | null;
  delta_per_week: number | null;
  delta_pct: number | null;
  before_playoff_odds: number | null;
  after_playoff_odds: number | null;
  before_title_odds: number | null;
  after_title_odds: number | null;
  verdict: TradeSide["verdict"] | null;
  // missing on trades scored before 7.4
  grade?: TradeGrade | null;
  p_gain?: number | null;
  unit?: "points" | "categories" | null;
}

export interface RulingNumbers {
  sides: RulingSide[];
  fairness: { label: string; reason: string };
  summary: string;
  completed: boolean; // worked out by undoing a finished trade, not the analyzer's before-and-after
  adjusted?: boolean; // the admin's projection overrides went into these numbers
}

export interface RuledTrade {
  teams: { id: number; name: string }[];
  moves: { player_id: string; name: string; from_team: number; to_team: number }[];
  text: string;
}

export type RulingCall = "fair" | "unfair";

/** The league admin's call on a trade, with a copy of Courtside's numbers from when it was made. */
export interface Ruling {
  key: string;
  ruling: RulingCall;
  note: string;
  trade: RuledTrade;
  numbers: RulingNumbers | null;
  decided_at: string;
  pending: boolean; // saved here, not yet sent to the rest of the league
}

export interface ReviewTrade {
  key: string;
  at: string;
  on_espn: boolean;
  post: { id: number; author: string; note: string } | null;
  status: "open" | "done" | "stale" | "gone";
  status_note: string | null;
  trade: RuledTrade;
  numbers: RulingNumbers | null;
  ruling: Ruling | null;
}

/** A trade that went through, with the league's count and this member's own vote. */
export interface VoteTrade extends ReviewTrade {
  votes: { open: boolean; fair: number; unfair: number; mine: RulingCall | null };
}

export interface TradeVotes {
  reach: "league" | "members" | "this_copy";
  trades: VoteTrade[];
}

export interface TradeReview {
  reach: "league" | "members" | "this_copy";
  trades: ReviewTrade[];
}

export interface TradeEval {
  /** Two teams, or three for a three-team trade; sides are in the same order. */
  teams?: number[];
  moves?: TradeMove[];
  sides: TradeSide[];
  players: {
    player_id: string;
    name: string;
    pro_team: string;
    positions: string[];
    fantasy_team_id: number | null;
    fp_pg: number;
    fp_sd: number;
    ros_games: number;
    ros_points: number;
    vorp: number;
    injury_status: string;
    games_out: number;
    games_lost: number;
    season_fp_pg: number | null;
    recent_fp_pg: number | null;
  }[];
  math: { team_id: number; team_name: string; lines: string[] }[];
  summary: string;
  /** reason: why a balanced trade is balanced, in plain words; empty for any other trade. */
  fairness: { label: string; partner_accept_likelihood: number; reason: string };
  package_check?: { comparable: boolean | null; concerns: string[] };
  closed?: boolean; // the league's trade deadline has passed: a what-if only
}

export interface TradeDraftInput {
  team_a: number;
  team_b: number;
  a_gives: string[];
  b_gives: string[];
  team_c?: number;
  c_gives?: string[];
  send_to?: Record<string, number>;
}

export type AssistantTradeContext =
  | { kind: "analysis"; trade: TradeDraftInput }
  | { kind: "target" | "shop"; team_id: number; partner_id: number | null; players: string[]; counts: number[] };

export interface TradeSuggestion {
  partner_id: number;
  partner_name: string;
  give: string[];
  get: string[];
  give_names: string[];
  get_names: string[];
  my_delta_ros: number;
  my_delta_per_week: number;
  my_delta_pct: number;
  partner_delta_ros: number;
  partner_delta_pct: number;
  /** The same changes on the season averages each manager sees on ESPN; null in a category league. */
  my_seen_pct?: number | null;
  partner_seen_pct?: number | null;
  fairness: { label: string; partner_accept_likelihood: number };
  summary: string;
}

/** A row of the offer and ask finders: a whole two-team trade, one side of which was picked. */
export type TradeOffer = TradeSuggestion;

/** Lineup-improving offers, with near misses and packages rejected because they cost your team. */
export interface TradeOffers {
  partner_id: number;
  partner_name: string;
  get: string[];
  get_names: string[];
  offers: TradeOffer[];
  closest: TradeOffer[];
  requester_blocked?: number;
  checked: Record<string, number>;
}

/** What to ask for your players from a team that wants them (partner_id null: from every team). */
export interface TradeAsks {
  partner_id: number | null;
  partner_name: string | null;
  give: string[];
  give_names: string[];
  offers: TradeOffer[];
  closest: TradeOffer[];
  requester_blocked?: number;
  checked: Record<string, number>;
}

/** A three-team rotation: you send a player to one team, it sends one to the third, and that one sends one back. */
export interface ThreeTeamSuggestion {
  teams: number[]; // you first, then the team you send to, then the team you get from
  moves: TradeMove[];
  give: string[];
  get: string[];
  give_names: string[];
  get_names: string[];
  my_delta_ros: number;
  my_delta_per_week: number;
  my_delta_pct: number;
  my_seen_pct?: number | null;
  partners: { team_id: number; team_name: string; delta_ros: number; delta_pct: number; seen_pct?: number | null }[];
  fairness: { label: string; partner_accept_likelihood: number };
  summary: string;
}

export interface Member {
  user_id: string;
  display_name: string;
  role: "owner" | "member";
  team_id: number | null;
  joined_at: string;
}

export interface Invite {
  code: string;
  url: string;
  uses: number;
  max_uses: number | null;
  expires_at: string | null;
  revoked: boolean;
  created_at: string;
}

export interface ActivityItem {
  id: number;
  kind: string;
  message: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface ModelCard {
  trained: boolean;
  trained_at?: string;
  trained_through?: number;
  train_rows?: number;
  scoring?: string;
  report_seasons?: number[];
  espn_report_seasons?: number[];
  summary_all?: Record<string, { fppg_mae: number; fppg_rmse: number; total_mae: number; total_spearman: number; fppg_spearman: number }>;
  data_audit?: { excluded_espn_seasons: number[]; adp_missing_seasons: number[]; espn_by_season: Record<string, { mean_gp: number; fppg_mae: number | null }> };
  summary?: Record<string, { fppg_mae: number; fppg_rmse: number; total_mae: number; total_spearman: number; fppg_spearman: number }>;
  by_season?: Record<string, { n_players: number; methods: Record<string, { fppg_mae: number; total_spearman: number }> }>;
  ensemble_weights?: Record<string, Record<string, number>>;
  prior_minutes?: Record<string, { low: number; high: number; split: number }>;
  overdispersion?: Record<string, number>;
  fp_game_cv?: number;
  feature_importance?: Record<string, [string, number][]>;
}

export interface WeekOption {
  matchup_period: number;
  start: string | null;
  end: string | null;
  is_current: boolean;
  is_playoff: boolean;
  is_final?: boolean; // already played: the week shows its results
}

/** A finished week's matchup: ESPN's final scores (points, or categories won). */
export interface WeekResult {
  home_id: number;
  away_id: number;
  home_name: string;
  away_name: string;
  home_score: number;
  away_score: number;
  winner: "HOME" | "AWAY" | "TIE";
  consolation: boolean;
}

/** One saved reading of a matchup's odds, from team A's side (A is the first team asked for). */
export interface OddsPoint {
  at: string;
  period: number;
  a_win: number;
  b_win: number;
  tie: number;
  a_score: number;
  b_score: number;
}

/** GET /matchups/odds: the odds saved at each refresh, and the odds going into each day played so far. */
export interface OddsHistory {
  matchup_period: number;
  team_a: number;
  team_b: number;
  scoring: string;
  scheduled: boolean; // false when the two teams don't meet that week
  start: string | null; // midnight (US Eastern) of the week's first day
  end: string | null; // ...and after its last
  points: OddsPoint[];
  // after_tip: with no odds saved before a day's games, the first saved once they'd started (if any)
  days: { period: number; date: string | null; odds: OddsPoint | null; after_tip?: OddsPoint | null }[];
  result: { a_score: number; b_score: number; winner: "A" | "B" | "TIE" } | null;
}

export interface WeekMatchup {
  home_id: number;
  away_id: number;
  home_name: string;
  away_name: string;
  home_proj: number;
  away_proj: number;
  home_sd: number;
  away_sd: number;
  home_cats: number | null; // categories each should win; null in a points league
  away_cats: number | null;
  home_score: number;
  away_score: number;
  home_win_prob: number;
}

export interface SimPlayer {
  player_id: string;
  name: string;
  pro_team: string;
  positions: string[];
  injury_status: string;
  excluded: boolean;
  games: number;
  starts: number;
  mean: number;
  p10: number;
  p90: number;
  swing: number;
  pickup?: boolean; // a typical waiver pickup counted in an open, streamed or IR spot
}

export interface SimTeam {
  team_id: number;
  name: string;
  abbrev: string;
  owner: string | null;
  win_prob: number;
  accrued: number | null;
  mean: number;
  sd: number;
  p10: number;
  p25: number;
  median: number;
  p75: number;
  p90: number;
  hist: number[];
  games: number;
  starts: number;
  players: SimPlayer[];
  by_day: { period: number; date: string | null; mean: number; games: number; starts: number }[];
  opportunities?: StreamMove[]; // the pickups that raise its chance to win the most
}

export interface SimCategory {
  category: string;
  a_mean: number;
  b_mean: number;
  a_win: number;
  b_win: number;
  tie: number;
  modelled?: boolean; // false: Courtside doesn't project it, so it counts as a coin flip
  a_p10?: number;
  a_p90?: number;
  b_p10?: number;
  b_p90?: number;
  decides?: number; // share of the simulated weeks where a different result in it would change who wins
}

export interface SimResult {
  matchup_period: number;
  is_current: boolean;
  is_playoff: boolean;
  days_simulated: number;
  start: string | null;
  end: string | null;
  sims: number;
  scoring: "points" | "categories";
  tie_prob: number;
  excluded: string[];
  bins: number[];
  teams: [SimTeam, SimTeam];
  margin: { mean: number; p10: number; p90: number; bins: number[]; hist: number[] };
  precision?: { standard_error: number; half_gap: number; converged: boolean }; // how far the win odds could be off from chance alone
  key_players?: { team_id: number; player_id: string; name: string; swing: number; mean: number }[];
  categories?: {
    rows: SimCategory[];
    most_competitive?: string[]; // closest to a coin flip
    deciding?: string[]; // the ones the week turns on most
    a_cats_won_dist: number[];
    a_cats_mean: number;
    b_cats_mean: number;
  };
}

export interface AiStatus {
  mode: "direct" | "proxy" | "off";
  enabled: boolean;
  model: string;
  presets: string[];
  own_key: boolean;
  own_key_hint: string | null;
  shared: boolean;
}

export interface AiAnswer {
  answer: string;
  response_id: string;
  tools_used: { name: string; args: Record<string, unknown>; ok: boolean }[];
  seconds: number;
  quota: { device_used: number; device_limit: number; resets_at: string } | null;
  trade_advice?: { action: "send" | "counter" | "hold"; reason: string };
}

export interface BreakoutRow {
  id: string;
  rank: number;
  name: string;
  pro_team: string;
  positions: string[];
  injury_status: string;
  fantasy_team_id: number | null;
  on_waivers: boolean;
  age: number | null;
  years: number | null; // seasons in the league, counting this one
  probability: number; // chance of a breakout season, set before the season
  last_fp_pg: number;
  last_mpg: number;
  breakout_line: number; // the FP/G that would make this a breakout season
  espn_fp_pg: number | null;
  proj_fp_pg: number | null; // Courtside's rest-of-season projection
  season_fp_pg: number | null;
  season_mpg: number | null;
  games_played: number;
  on_pace: boolean; // past his breakout line over 8+ games this season
  reasons: { factor: string; effect: number; direction: "up" | "down" }[];
}

export interface BreakoutModelCard {
  definition: { min_prior_games: number; min_games: number; min_gain: number; min_level: number; scoring: string };
  base_rate: number;
  backtest_seasons: number[];
  auc: number;
  top_n: number;
  top_hits: number;
  espn_auc: number | null;
  espn_top_hits: number | null;
  auc_same_players: number | null;
  top_hits_same_players: number | null;
  brier: number;
  brier_base_rate: number;
}

export interface Breakouts {
  season: number;
  players: BreakoutRow[];
  total: number;
  on_pace: number;
  model: BreakoutModelCard | null;
}

export interface NbaGame {
  id: string;
  tip: string | null; // tip-off, ISO
  status: "scheduled" | "live" | "final";
  neutral: boolean;
  home: string;
  away: string;
  home_win: number; // the game model's chance the home team wins, from before tip-off
  home_score: number | null; // predicted
  away_score: number | null;
  home_range: [number, number] | null; // where the score lands in 8 simulated games out of 10
  away_range: [number, number] | null;
  home_pts: number | null; // the real score so far, once the game has started
  away_pts: number | null;
  period?: number | null; // while the game is on, from ESPN's scoreboard: 1-4, then 5 for overtime and up
  clock?: string | null; // "Q3 4:12", "Halftime", "End of Q3", "OT 2:00"
  live_home_win?: number | null; // the home team's chance from here, from the score, the time left and the pregame odds
  factors: { factor: string; points: number }[]; // percentage points of home win chance, by kind of evidence
  home_out: string[];
  away_out: string[];
  home_questionable: string[];
  away_questionable: string[];
}

export interface NbaGames {
  available: boolean;
  generated_at?: string | null;
  data_through?: string | null;
  injuries?: boolean; // whether ESPN's injury report was applied
  backtest?: { games: number | null; accuracy: number | null; elo_accuracy: number | null; home_accuracy: number | null };
  days?: { date: string; games: NbaGame[] }[];
}
