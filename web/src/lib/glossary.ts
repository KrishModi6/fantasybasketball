/** Plain-English definitions for the numbers Courtside shows. `Term` shows one on hover; the Glossary page lists them all. */
export interface GlossaryEntry {
  term: string;
  def: string;
}

export const GLOSSARY_SECTIONS: { title: string; keys: TermKey[] }[] = [
  { title: "Players", keys: ["fp_pg", "value_pg", "fp_sd", "season", "last10", "mpg", "ros", "ros_games", "over_repl", "next7", "availability", "teammates_out", "rostered", "today"] },
  { title: "Advanced stats", keys: ["xfp", "luck", "team_luck", "xfp_expected"] },
  { title: "NBA games", keys: ["game_model"] },
  { title: "Breakouts", keys: ["breakout", "breakout_chance", "breakout_last", "breakout_line", "breakout_backtest"] },
  { title: "How a projection is built", keys: ["source_weight", "games_pct", "preseason_blend"] },
  { title: "Your team", keys: ["pts_wk_team", "pts_wk_player", "vs_avg", "starts_wk", "confidence", "move_wk", "this_week", "move_ros", "ros_cost", "week_sd"] },
  { title: "Rankings and the season", keys: ["power", "power_ros", "power_so_far", "proj_record", "playoffs", "title", "share", "starts_ros", "player_games_wk", "empty_slots", "bench_games", "pts_lost", "stat_diff"] },
  { title: "Matchups", keys: ["win_prob", "range80", "margin", "player_games", "tie", "sim_games", "sim_starts", "sim_pts", "swing"] },
  { title: "Trades", keys: ["verdict", "fit", "change_wk", "vs_roster", "trade_ros", "playoff_weeks", "raw_value", "odds_change", "you_wk", "you_ros", "partner_pct"] },
];

export const GLOSSARY = {
  fp_pg: { term: "Proj FP/G", def: "Projected fantasy points per game: what Courtside expects him to average from here on, under your league's scoring. It is a forecast, not what he has scored so far. For his actual average this season, see Season." },
  value_pg: { term: "Value/G", def: "In a categories league: how much a player helps across all your categories per game, on a fantasy-points scale so players can be compared." },
  fp_sd: { term: "± game", def: "How much his score swings from game to game. About two games in three land within this many points of his average: 30 ± 8 usually means 22 to 38." },
  season: { term: "Season", def: "What he has actually averaged this season so far." },
  last10: { term: "Last 10", def: "His average over his last 10 games: recent form. Early in the season it reaches back into last season's final games." },
  mpg: { term: "MPG", def: "Minutes per game. More minutes means more chances to score." },
  ros: { term: "ROS", def: "Rest of season: the fantasy points he's projected to score from today to the end of the season (points per game × the games he's expected to play)." },
  ros_games: { term: "ROS games", def: "Games he's expected to play for the rest of the season, after injuries and the games players typically miss." },
  over_repl: { term: "Over repl.", def: "Over replacement: how many more rest-of-season points he's worth than a player you could pick up from free agents. Zero or below means a free agent would do about as well." },
  next7: { term: "Next 7", def: "Games he's expected to play in the next 7 days, from his team's schedule and his injury status." },
  availability: { term: "Availability", def: "The share of his team's games he's expected to play, based on how often he has played in the past." },
  teammates_out: { term: "Teammate out", def: "When a teammate who takes a big share of his team's points is expected to sit, Courtside projects him higher on those nights, bench and role players most (a 12-minute player gets about twice the lift of a 24-minute one). In four past seasons teammates scored about 9% more when their team's top scorer sat. It works the other way too: a player who filled in is projected a little lower once the star is back. The % is the change over his next 7 days." },
  rostered: { term: "Rostered", def: "The share of ESPN leagues where he's on a team. A rough measure of how popular he is." },
  today: { term: "Today", def: "Fantasy points he has scored so far today. During games it refreshes every few minutes." },

  xfp: { term: "xFP/G", def: "Expected fantasy points per game this season: what his chances were worth, from NBA.com player tracking. Every shot is priced by where and how it was taken, and his passes, rebound chances, deflections and contests by how often he has converted them over the last two seasons." },
  luck: { term: "Luck", def: "Fantasy points per game this season minus xFP/G. Well above zero means he's scoring more than his chances were worth (a sell-high candidate); well below means less (a buy-low). The projection already expects part of the gap to close." },
  team_luck: { term: "Team luck", def: "Points a week a team's players have been scoring above (+) or below (−) what their chances were worth this season, counting each player's Luck as often as its best lineups will start him. Well above zero means the roster is running hot and likelier to cool off; well below, likelier to pick up. The projection already expects part of the gap to close." },
  xfp_expected: { term: "Expected", def: "A stat as his chances were worth: made shots from the shots he took, assists from his potential assists, rebounds from his rebound chances, steals from deflections and blocks from contested shots." },

  game_model: { term: "Game model", def: "Courtside's forecast for real NBA games, apart from fantasy. It weighs each team's strength over the last few seasons, its scoring and defence this season, recent form, rest, home court, and who is out, and gives a chance to win and a predicted score. In testing on seasons it hadn't seen it picked about two winners in three, a little better than team ratings alone. While a game is on, its live chance starts from those odds and moves with the score and the time left. It isn't meant for betting." },

  breakout: { term: "Breakout season", def: "A season where a player's fantasy points per game rise by at least 5 over his last season, to at least 20, over at least 30 games (ESPN default points). About one player in nine has one each year." },
  breakout_chance: { term: "Chance", def: "The chance he has a breakout season, from what was known before it started: his minutes, usage, efficiency, age and years in the league, and what ESPN and the stat baseline project. It doesn't change during the season, and it is the same in every league." },
  breakout_last: { term: "Last season", def: "His fantasy points per game last season, in ESPN default points: the level he would be breaking out from." },
  breakout_line: { term: "Line", def: "The fantasy points per game that would make this a breakout season for him: 5 more than last season, and at least 20." },
  breakout_backtest: { term: "Backtest", def: "How many of the model's 25 most likely players really broke out, on average, in past seasons it had not seen. It ranked breakouts better than ESPN's own projected gains in every season tested, and its chances matched how often players broke out." },

  source_weight: { term: "Weight", def: "How much each source counts in his preseason projection. The weights come from testing which mix predicted past seasons best." },
  games_pct: { term: "Games %", def: "The share of his team's games that source expects him to play." },
  preseason_blend: { term: "Preseason blend", def: "The sources combined: his projection before this season's games are added in. After 15 games this season it no longer counts." },

  pts_wk_team: { term: "Pts/wk", def: "Projected fantasy points per week, with the best possible lineup set every day." },
  pts_wk_player: { term: "Pts/wk", def: "The fantasy points per week this player adds to your lineup. Only games where he'd be in your starting lineup count." },
  vs_avg: { term: "vs avg", def: "Points per week above (+) or below (−) the average team in your league." },
  starts_wk: { term: "Starts/wk", def: "Games per week he's expected to be in your starting lineup rather than on the bench." },
  confidence: { term: "Confidence", def: "The chance this starter outscores the best bench player who could take his spot today. Low means it's close to a coin flip." },
  move_wk: { term: "Pts/wk (add/drop)", def: "How many points per week the add/drop adds to your lineup, with the best lineup set every day." },
  move_ros: { term: "Rest of season (add/drop)", def: "How many points the add/drop adds over the rest of the season." },
  this_week: { term: "This week", def: "How many points the move adds to your score in this week's matchup." },
  ros_cost: { term: "ROS cost", def: "Rest-of-season points you give up by dropping that player to make the move." },
  week_sd: { term: "± sd", def: "How far the weekly score typically lands from the projection. About two weeks in three are within this many points; the bar shows that range." },

  power: { term: "Power score", def: "A 0–100% rating of team strength: how often the team beats every other team in a week (its all-play win rate). Most of it is projected over this week and the next two; the weeks already played count for more as the season goes on, up to half. Teams are ranked by it, so it's how good they are right now. Who a team happened to play doesn't matter." },
  power_ros: { term: "Rest of season", def: "The power score over every week left in the regular season instead of the next three, with the team's rank by it. A team with good players due back from injury ranks higher here." },
  power_so_far: { term: "Season so far", def: "How often the team's weekly scores beat every other team's in the weeks played. Leagues without weekly scores use the win rate instead. It counts for half the share of the season played, in both power scores." },
  proj_record: { term: "Proj.", def: "Projected final record: the record so far plus the wins expected from simulating the rest of the regular season, in whole games. With an odd number of teams one team sits out each week (a bye), so teams with more byes play fewer games." },
  playoffs: { term: "Playoffs", def: "Chance to make the playoffs, from 5,000 simulated seasons." },
  title: { term: "Title", def: "Chance to win the championship, from 5,000 simulated seasons." },
  share: { term: "Share", def: "The share of the team's weekly fantasy points that comes from this player." },
  starts_ros: { term: "Starts", def: "Games he's expected to start (not sit on the bench) for this team for the rest of the season." },
  player_games_wk: { term: "Player-games per week", def: "How many games the team's players play in an average week. More games usually means more points." },
  empty_slots: { term: "Empty starting slots", def: "Lineup spots per week with nobody available to fill them. Fewer is better." },
  bench_games: { term: "Playable games on bench", def: "Games per week where a healthy player sits because the lineup is full: depth you can't use." },
  pts_lost: { term: "Pts lost", def: "Fantasy points the team loses while the player is out injured." },
  stat_diff: { term: "Diff", def: "Points per week this team gets from a stat, minus what the average team gets from it." },

  win_prob: { term: "Win", def: "Chance to win the matchup: the share of 10,000 simulated matchups the team wins. Each simulation plays out every game, with players having good and bad nights." },
  range80: { term: "80% range", def: "Where the score lands in 80% of the simulations. One time in 10 it's lower than the first number, one time in 10 higher than the second. A wide range means an unpredictable week." },
  margin: { term: "Expected margin", def: "The average gap between the two teams' scores across the simulations (first team minus second). Its 80% range shows how lopsided the matchup could get either way." },
  player_games: { term: "Player-games left", def: "Games each team's players have left this week. A team with more games has more chances to score." },
  tie: { term: "Tie", def: "Chance the matchup ends in a tie." },
  sim_games: { term: "G", def: "Games he's expected to play this week." },
  sim_starts: { term: "Starts", def: "Of those games, how many he's expected to be in the starting lineup." },
  sim_pts: { term: "Pts", def: "Fantasy points he's expected to score for the team this week (starts only)." },
  swing: { term: "Swing", def: "How much he can decide the matchup: how much more often the team wins when he has a big week (his best quarter of outcomes) than a quiet one (his worst quarter)." },

  verdict: { term: "Verdict", def: "Advantageous if the trade raises that team's rest-of-season points by 1% or more, disadvantageous if it lowers them by 1% or more, neutral in between." },
  fit: { term: "Lineup fit", def: "How the trade changes projected lineup production. Balanced means every team moves by less than 1%. Win-win means every team gains and at least one gains 1% or more." },
  change_wk: { term: "Change per week", def: "How many points per week the team's lineup gains or loses with the trade, compared with what it could do on waivers instead: a player who projects below a free agent counts as that free agent." },
  vs_roster: { term: "Against today's roster", def: "The change per week compared with the roster as it is, without swapping anyone for a free agent first. The two sides of a trade still don't cancel out: each team scores only with its own daily lineup, so the same player is worth more to a team that would start him." },
  trade_ros: { term: "Rest of season", def: "The total change in the team's points for the rest of the season, and that as a % of everything it would have scored." },
  playoff_weeks: { term: "Fantasy playoff weeks", def: "The change in points during the fantasy playoff weeks only." },
  raw_value: { term: "Raw value change", def: "The change in the players' combined projected points, before checking who would actually start. The lineup-based numbers above are the ones that count." },
  odds_change: { term: "Playoff and title odds", def: "The team's chances before → after the trade, from simulating the rest of the season both ways." },
  you_wk: { term: "You/wk", def: "Points per week the trade adds to (or costs) your lineup." },
  you_ros: { term: "You ROS", def: "The change in your rest-of-season points, as a %." },
  partner_pct: { term: "Partner", def: "The change in the other team's rest-of-season points, as a %, on Courtside's projections. Underneath (avg): the same on the season averages its manager sees on ESPN. The trade finders only list trades where both are zero or better." },
} satisfies Record<string, GlossaryEntry>;

export type TermKey = keyof typeof GLOSSARY;
