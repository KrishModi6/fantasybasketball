# Methodology & model card

Courtside answers three questions: *how good is each player for the rest of the season*, *how strong is each fantasy team*, and *what does a roster move or trade change*. The guiding rule is **statistics first**. Box-score rates and published projections drive every number; machine learning is included only because a rolling backtest shows it lowers error; news enters only through small, capped, labelled adjustments.

The live version of this page (with the current model's numbers) is in the app under **Methodology**. The raw figures are in `server/data/model/metrics.json`.

---

## 1. Player projections

### 1.1 Statistical baseline: SPS

The baseline follows Basketball-Reference's *Simple Projection System* [1], itself modelled on Tango's Marcel [2].

- **Rates, not totals.** The model projects per-minute rates for 14 stats: REB, AST, STL, BLK, TO, FG made, FG missed, FT made, FT missed, 3PM, 3P missed, DD, TD and PF. Attempts are makes + misses, and points = 2·FGM + 3PM + FTM, so shooting efficiency and volume stay consistent.
- **Weighting.** The last two seasons are weighted 6 / 2: for 2026‑27, that's 2025‑26 and 2024‑25, and nothing older. SPS itself uses three seasons at 6 / 3 / 1; dropping the oldest was slightly more accurate in the backtest (season-total error 448 → 446, §2).
- **Regression to the mean.** The baseline adds 1,000 minutes of league-average production, at each season's league rate, weighted the same way. A rookie with 300 minutes is pulled strongly toward average; a veteran with 8,000 barely moves.
- **Aging.** Rates are multiplied by `1 + (28 − age) × 0.004` below 28 and `1 + (28 − age) × 0.002` above. The sign is reversed for misses, turnovers and fouls.
- **Minutes and availability.** SPS deliberately doesn't project these. Courtside uses the same weighting with priors: minutes shrink toward 18 MPG with 6 weighted games of prior weight; availability is games played ÷ team games, shrunk toward 76%.

### 1.2 Published projections: ESPN

ESPN's preseason projection for each player, converted to per-minute rates, minutes and availability. It appears in the data pull as `statSourceId = 1`. Other projection sources can be added the same way, as `ExpertProjection` records.

### 1.3 Machine learning: LightGBM residual model

One gradient-boosted model per target [3] (minutes, availability and each of the 14 rates) predicts the **residual from the SPS baseline**. With no signal it falls back to the statistics. Features, all knowable before the season:

- the SPS projection
- last season's and two seasons ago per-36 rates and minutes
- games-played fractions
- weighted minutes of history
- age and years in the league
- ESPN's projected rates, minutes and games

Training uses per-row weights (minutes or games played) and conservative hyperparameters: 15 leaves, learning rate 0.03, 260 rounds, L2 regularisation of 3.

**Draft position (ADP) is deliberately excluded.** It is market opinion, not statistics. ESPN also overwrites it once a season ends: every 2025‑26 player now shows the "undrafted" value of 140. A model that leaned on ADP failed badly in exactly that season.

### 1.4 Ensemble

For each target, the three sources (SPS, ESPN, ML) are combined with **convex weights**: non-negative and summing to 1. The weights are fitted to minimise weighted squared error on *out-of-fold* predictions, i.e. stacking [4] over forecast combination [5]. When a source is missing for a player (no ESPN projection), the remaining weights are renormalised.

Current weights:

| Target | SPS | ESPN | ML |
|---|---|---|---|
| Minutes | 7% | 30% | 64% |
| Games played (availability) | 10% | 4% | 86% |
| Rebounds | 10% | 60% | 29% |
| Assists | 7% | 54% | 39% |
| Steals | 38% | 20% | 42% |
| Blocks | 18% | 60% | 22% |
| 3PM | 47% | 24% | 29% |
| Turnovers | 22% | 29% | 49% |

These match intuition. Steals and threes are noisy year to year, so the heavily regressed baseline earns weight there. ESPN knows about roles, so it dominates rebounds, assists and blocks. ML is best at minutes and durability.

In the UI, each source also gets a single "effective weight": the per-target weights averaged by each target's share of fantasy points under your league's scoring.

### 1.5 In-season updating (Bayesian shrinkage)

During the season, each rate is updated as a Gamma–Poisson posterior [6]:

```
rate = (K · preseason_rate + Σ w_g · stat_g) / (K + Σ w_g · minutes_g)
```

- `w_g = 0.5^(games_ago / 25)` is the exponential recency weight.
- Early in a season the sum also includes the player's **last 10 games of last season** (ESPN returns each player's last 20 team games, which reach back across the summer), behind this season's games and at a quarter of the weight: `w_g = 0.25 · 0.5^(games_ago / 25)`. Those games are already part of last season's line in the preseason projection, hence the discount. They fade out as this season's games pile up.
- From a player's **15th game** this season, last season stops counting: `K` is 0 and last season's games drop out, so rates, minutes per game and game-to-game volatility come from this season's games alone (still recency-weighted). The preseason projection is built from last season's stats, so it drops out too. Availability (share of games played) still comes from the preseason projection. This is a product choice, not the most accurate setting: in the recency backtest below it raised the error at 15 games from 4.11 to 4.86 FP/G (2025‑26) and from 3.61 to 4.38 (2024‑25), and at 35 games by 3-4%.
- `K` is the **prior strength in minutes**, estimated per stat from the ensemble's own backtest errors by method of moments: `K = mean_rate / (Var(actual − projected) − φ · E[rate / minutes])`.
- φ is the measured overdispersion of game counts relative to Poisson (from 2025‑26 game logs).
- Established players, with more weighted history, get a stronger prior than young or low-minute players.

| Stat | K (young / low data) | K (established) |
|---|---|---|
| Rebounds | 150 min | 393 min |
| Assists | 150 | 232 |
| Steals | 599 | 1,140 |
| Blocks | 191 | 606 |
| 3PM | 164 | 423 |
| Turnovers | 296 | 564 |

Steals need about 3× more minutes than rebounds before this season's sample dominates. Minutes per game update faster: 8 games of prior weight with a 10-game half-life, because roles change. A player's minutes in his first games of a season, and in his first games back from an absence, count scaled back up by the opening and return dips (§1.5.2, the opening dip deeper for a rookie and for a second-year player in a small role), so a short first week doesn't lower his level.

How quickly old evidence fades is tested, not assumed. `scripts/backtest_recency.py` replays every game of 2024-25 and 2025-26: each player starts from the preseason projection the app would have made (ML refit on earlier seasons only), sees the closing games of the season before, takes in his first 0 to 35 games, and is scored on his rest-of-season FP/G. Fading faster (12- and 5-game half-lives) was about 0.4-0.5% less accurate, and no recency weighting was 0.9-2.3% less accurate. Adding last season's last 10 games at a quarter weight cut the error by 0.8% overall and 1.1% over a player's first 0-3 games (2025‑26: 4.51 → 4.45 FP/G; 2024‑25: 3.87 → 3.86). Half weight, or all 20 games, did better in 2025‑26 but worse in 2024‑25.

Game-to-game volatility of fantasy points is the player's recent standard deviation, shrunk toward the population coefficient of variation (0.51, measured).

### 1.5.1 Expected fantasy points (xFP)

NFL Next Gen Stats, F1 Insights and the NBA's own Inside the Game stats (all built on AWS) follow the same pattern. Tracking data describes each opportunity, a model prices it, and the gap between actual and expected is treated as luck. Courtside applies this to the stats that drive fantasy points, using NBA.com's public tracking dashboards and every shot in its shot log (`fbb/xfp.py`):

| Stat | Opportunity (NBA.com) | Priced at |
|---|---|---|
| FGM, 3PM | Every shot: distance, court x/y, shot type (layup, step-back...), zone, period and clock | A LightGBM shot model for a league-average shooter, scaled to this season's league make rate, plus the player's own shot-making above the model |
| FTM | Free-throw attempts | His FT% |
| AST | Potential assists (passes that led to a shot) | His assists per potential assist |
| REB | Rebound chances (within 3.5 ft of the ball) | His rebounds per chance |
| STL | Deflections | His steals per deflection |
| BLK | Contested two-pointers | His blocks per contest |

"His" rate means his last two seasons (the older one at half weight), shrunk toward the league rate by a pseudo-count of opportunities (400 shots, 300 threes, 150 free throws, 200 potential assists, 300 rebound chances, 120 deflections, 300 contests), so a rookie converts at the league rate. Like the shot model, those rates are then scaled so the whole league's expected free throws, assists, rebounds, steals and blocks add up to what happened this season (`calibrate_lines`). NBA.com's counts drift between seasons: rebounds per rebound chance held near 0.58 for years, climbed to 0.70 during 2025‑26 and are back near 0.53, which, unscaled, made every player's rebounds look 27% unlucky and pushed rebound projections up. That drift is nobody's luck. On each season's unseen shots, the shot model beats league FG% by zone (log loss 0.636 vs 0.658).

During the season, before the update in 1.5, this season's makes, assists, rebounds, steals and blocks move part of the way from what happened toward expected. Attempts, minutes and turnovers stay as they happened. The weights are fitted by `scripts/backtest_xfp.py`: FG 0.70, 3P 1.00, FT 0.90, AST 0.50, REB 0.95, STL 0.75, BLK 0.25. A weight of 1 means only the opportunities count. Threes and rebounds are almost all opportunity; blocks are mostly skill.

The backtest replays 2023‑24, 2024‑25 and 2025‑26 at six points (7 to 91 days after opening night). Every player with 40+ games is projected the way the app would have done it at that date, and the projection is scored on his rest-of-season FP/G. Each season's weights are fitted on the other two seasons, and its shot model is trained on earlier seasons only:

| Season | Without xFP | With xFP | Change | At day 42 |
|---|---|---|---|---|
| 2023‑24 | 4.25 FP/G | 4.15 | −2.5% | −4.5% |
| 2024‑25 | 3.92 | 3.79 | −3.3% | −9.5% |
| 2025‑26 | 4.41 | 4.27 | −3.2% | −5.0% |

The gain is largest after a player's 15th game, when the preseason prior drops out and this season's sample stands alone. Across 5,033 player-dates, each FP/G a player ran above his xFP so far was followed by 0.83 FP/G less over the rest of the season. Of the players 3+ FP/G above xFP, 69% scored less the rest of the way (40% of all players did). Of those 3+ below, 79% scored more (60% of all players). The player list shows xFP/G and luck (FP/G minus xFP/G), and the AI assistant gets both. `scripts/xfp_report.py` prints this season's luck board.

stats.nba.com does not answer cloud hosts (AWS, Azure, GitHub Actions), so tracking is fetched during a league sync on the desktop app or a home server. Each sync downloads only days not already cached. Where NBA.com can't be reached, projections are what they were without xFP.

### 1.5.2 A player's first games of a season and back from an absence (the opening and return dips)

Opening-week projections used to run 6–11% above what players scored, per game, in 2023‑24 to 2025‑26. The preseason level was not the problem: it was 0.98–0.99 of the same players' FP/G over the whole season. Their first games were. Week 1 ran 8–11% below those players' rest-of-season FP/G (0.906, 0.891 and 0.924 of it in 2023‑24, 2024‑25 and 2025‑26). In 2022‑23 to 2025‑26 box scores, players who played their team's opener scored, against the preseason projection the app would have made: 0.91 in game 1, 0.93 in games 2 and 3, 0.97 in games 4 and 5, 0.975 in games 6 to 8, and about 1 after that. About three fifths of the gap is minutes, the rest is output per minute.

So in his *n*-th game of the season (1 = his first), a player is projected at a share of his level:

```
minutes × (1 − 0.07·e),  output per minute × (1 − 0.05·e),  e = exp(−(n − 1) / 2)
```

| Game of the season | 1 | 2 | 3 | 4 | 5 | 6 | 8 |
|---|---|---|---|---|---|---|---|
| Expected FP vs his level | 0.88 | 0.93 | 0.96 | 0.97 | 0.98 | 0.99 | 1.00 |

- **Weekly windows, the matchup simulator and the daily lineup** (§3–5) scale each day's expected points by his factor for that game. The count starts from the games he has played, after any games he's expected to miss.
- **The update (§1.5)** counts his first games' minutes scaled back up by the dip, so a slow start doesn't lower his level for the weeks after. Output per minute counts as it happened: scaling it up too raised projections once the preseason prior drops out (game 15) and made the 2025‑26 rest-of-season error worse (4.58 vs 4.57 FP/G).
- **Rest-of-season value** (§7) counts each game at its factor too: 0.3 games' worth of points over a season for most players, about 4 for a rookie on opening night (below).

This changes the level of the first games, not how much weight the preseason projection gets. Giving the preseason projection less weight had already been tried, and it made rest-of-season projections less accurate.

Checked on the weekly projections `scripts/backtest_sims.py` makes for its synthetic leagues (preseason ML refit on earlier seasons, each week projected from earlier games only), against what each player who played scored that week. Per game, projected / actual, 16,330 player-weeks:

| Week | 2023‑24 before | after | 2024‑25 before | after | 2025‑26 before | after | All three before | after |
|---|---|---|---|---|---|---|---|---|
| 1 | 1.090 | **1.001** | 1.109 | **1.019** | 1.061 | **0.976** | 1.087 | **0.999** |
| 2 | 1.021 | 1.010 | 1.026 | 1.016 | 1.012 | 1.002 | 1.020 | 1.009 |
| 3 | 1.032 | 1.036 | 1.009 | 1.014 | 0.997 | 1.001 | 1.012 | 1.017 |
| 4 | 0.995 | 1.001 | 0.950 | 0.955 | 0.969 | 0.974 | 0.971 | 0.977 |
| 8 | 0.975 | 0.980 | 1.023 | 1.027 | 1.001 | 1.005 | 1.000 | 1.004 |

Over weeks 1–19 the average distance from 1 fell from 0.022 to 0.016 and per-game error from 7.08 to 7.05 FP (weeks 1–3: 7.45 to 7.31). The 150 most valuable players moved the same way (week 1: 1.083 to 0.995). In the recency backtest the dip lowered rest-of-season error in every season: 4.225 → 4.208 FP/G (2023‑24), 4.006 → 3.997 (2024‑25), 4.568 → 4.567 (2025‑26).

Tried and dropped:
- **The dip in the windows only**, with early games taken at face value in the update: the same week 1, but a slow start then pulled the level down for the rest of the season (rest-of-season error 4.228 / 4.004 / 4.569).
- **A longer, gentler dip** (10% fading over 3–8 games): fitted the game-by-game numbers worse and under-projected week 2 (0.975 with an 8-game fade).

**First games back from an absence (the return dip).** The offseason is one absence; every other absence does the same on a smaller scale. In the same weekly projections, a player's first game back mid-season, against his projection that week, after missing *L* straight team games:

| Team games missed | 1 | 2 | 3–4 | 5–6 | 7–9 | 10–14 | 15–19 | 20–29 |
|---|---|---|---|---|---|---|---|---|
| First game back vs projection | 0.96 | 0.91 | 0.89 | 0.89 | 0.85 | 0.83 | 0.83 | 0.75 |

Nearly all of it is minutes. After a long absence it also lasts longer: after 20–29 games his second and third games were 0.74 and 0.70. Players whose season starts late, mostly back from an injury, have both dips. In their first game they scored 0.67 of their projection, and over their first five games 0.86; the opening dip alone projected 0.88 and 0.94.

So in his *j*-th game back after missing *L* straight team games, a player is projected at

```
1 − 0.07 · ln(1 + L) · exp(−(j − 1) · 8 / L)
```

of his level, times the opening dip in his first games of the season. The dip fades over one game for every 8 he missed:

| Games missed \ game back | 1 | 2 | 3 | 5 | 8 |
|---|---|---|---|---|---|
| 1 | 0.95 | 1.00 | 1.00 | 1.00 | 1.00 |
| 3 | 0.90 | 0.99 | 1.00 | 1.00 | 1.00 |
| 10 | 0.83 | 0.92 | 0.97 | 0.99 | 1.00 |
| 25 | 0.77 | 0.83 | 0.88 | 0.94 | 0.98 |

Absences are counted in his team's games (the NBA schedule) between the games in his ESPN game log, which reaches back about 20 team games. The absence he is in now counts the games he has missed plus those the injury report says he'll miss, and the dip starts after them. It is used wherever the opening dip is: the windows, the simulator and the daily lineup scale his days by it, the update counts his first games back with their minutes scaled back up, and rest-of-season value counts them at their dip (§7).

Fitted on mid-season returns in the weekly projections (each first-to-tenth game back after each length of absence, weighted squared error 4,151 with no dip, 3,094 with it). Fitted on two seasons and scored on the third, 0.07 was the best depth every time, and it lowered the held-out error in all three. Against the opening dip alone, in the weekly projections (projected / actual per game; error per player-game):

| | Before | After |
|---|---|---|
| Late joiners, games 1–8 | 1.022 | **1.007** |
| Late joiners, error | 10.98 FP | **10.82** |
| Back mid-season, games 1–8 | 0.993 | **0.997** |
| Weeks 1–19, average distance from 1 | 0.018 | **0.016** |

In the recency backtest it lowered rest-of-season error in every season, and the bias moved toward 0: 4.208 → 4.198 FP/G (2023‑24), 3.997 → 3.984 (2024‑25), 4.567 → 4.565 (2025‑26).

**Rookies.** A player with no NBA minutes in the last two seasons (a rookie, mostly) has a deeper, longer dip of his own, on top of the one above:

```
minutes × (1 − 0.30·s·r),  output per minute × (1 − 0.20·r),  r = exp(−(n − 1) / 8)
```

| Game of the season | 1 | 2 | 3 | 5 | 8 | 10 | 15 | 20 | 30 |
|---|---|---|---|---|---|---|---|---|---|
| A rookie's expected FP vs his level, before his first game | 0.49 | 0.56 | 0.62 | 0.71 | 0.80 | 0.84 | 0.91 | 0.95 | 0.99 |

*s* is how much of the minutes dip is still to come. It is 1 before his first game. Once he has played, it goes by his minutes so far against his preseason projection: 1 if they fall short of it by 30% or more, 0 if he's already playing it, in between linearly. A rookie playing a full role from opening night has nothing left to climb in minutes. His output per minute still dips.

Rookies' preseason minutes aren't low. Over every rookie who played in 2023‑24 to 2025‑26 (287 of them), the preseason projection was 1.05 of the minutes they averaged over the season, and 1.09 of their FP/G. It looks low, 0.92, on the backtests' player pool, but that pool is the 350 most-rostered players at the end of the season, so it keeps the rookies who broke out. The 183 left out of it had been projected at 1.40 of their minutes.

Their first games are low, though, and they take weeks to climb, not days. Every rookie, against the projection with no games seen:

| Games of the season | 1 | 2–3 | 4–5 | 6–10 | 11–20 | 21–30 |
|---|---|---|---|---|---|---|
| Minutes | 0.52 | 0.66 | 0.73 | 0.82 | 0.89 | 0.98 |
| Fantasy points | 0.43 | 0.59 | 0.65 | 0.75 | 0.84 | 0.92 |

With only the general dip, the update read those games as the role he'd keep: after 5, 10 and 20 games, rookies' rest-of-season FP/G was projected at 0.92, 0.90 and 0.86 of what they then scored. The rookie dip works like the general one. The update counts every rookie's early minutes scaled back up by the full minutes dip (output per minute as it happened), and the weekly windows project his next games lower.

Checked on every rookie's games (ESPN game logs for the 1,000 most-rostered players, not just the season-end pool), from the projection the app would have made after *c* games of his:

| After *c* games | 0 | 2 | 4 | 8 | 12 |
|---|---|---|---|---|---|
| Next 4 games, projected / actual: all rookies, before | 1.65 | 1.36 | 1.24 | 1.09 | 1.05 |
| after | **1.03** | **1.07** | **1.08** | **1.05** | **1.06** |
| Rookies projected for 20+ minutes, before | 1.35 | 1.33 | 1.20 | 1.06 | 0.99 |
| after | 0.84 | **1.12** | **1.09** | **1.05** | **1.02** |

Per-game error over those games fell from 9.12 to 8.25 FP (rookies projected for 20+ minutes: 11.39 to 10.64). By how many minutes a rookie played in his first 5 games, projected / actual over his next 10, with the per-game error:

| Minutes in games 1–5 | under 15 | 15–22 | 22–28 | 28+ |
|---|---|---|---|---|
| Rookies | 149 | 39 | 19 | 9 |
| Before | 1.20 (5.17) | 1.08 (5.12) | 1.02 (5.97) | 0.90 (5.61) |
| After | **1.09 (4.83)** | 1.08 (5.17) | 1.08 (5.94) | **0.94 (5.25)** |
| The same dip for every rookie (*s* = 1) | 1.08 (4.84) | 1.01 (4.99) | 0.98 (5.88) | 0.85 (6.25) |

Rest-of-season FP/G error, averaged over 0 to 20 games seen, fell in every season: 5.24 → 5.00 (2023‑24), 4.31 → 4.01 (2024‑25), 4.62 → 4.39 (2025‑26), and for rookies projected for 20+ minutes 5.42 → 5.24, 4.54 → 4.37, 5.19 → 4.69. After 5, 10 and 20 games, rest-of-season projections now come to 0.97, 0.96 and 0.94 of what rookies scored.

In the app's rest-of-season backtest (`scripts/backtest_recency.py`, every player with 40+ games in the season-end pool), error fell in every season: 4.565 → 4.536 FP/G (2025‑26), 3.984 → 3.968 (2024‑25), 4.198 → 4.184 (2023‑24). In the weekly check above (`scripts/backtest_sims.py`'s projections, per game), rookies' per-game error fell from 7.18 to 7.06 FP (weeks 1–6: 7.99 to 7.62), and their average distance from 1 over weeks 1–19 from 0.069 to 0.058. Veterans' projections don't change, and all players' per-game error fell from 7.051 to 7.039. Week 1 is the exception. The pool's rookies, the ones still rostered at the end of the season, went from 1.30 to 0.78 of what they scored, so all players' week 1 moved from 0.997 to 0.973. Veterans alone stay at 0.984. Before a rookie's first game, nothing yet says which kind of rookie he is.

Tried and dropped:
- **The same dip for every rookie** (*s* = 1 throughout). Its next-four-game projections were the closest to 1 over all rookies (1.00–1.03 after 2 to 12 games), with the same rest-of-season error (4.48 vs 4.47 FP/G, averaged over the three seasons). But it projected rookies already playing big minutes well below what they went on to score (0.85 for 28+ minutes in games 1–5), and those are the rookies fantasy teams roster and start. On a live 2026‑27 league after 5 or 6 games, it cut the next week's projections for the top rostered rookies by 9–26%, to well under what they had been scoring.
- **Scaling the whole rookie dip by *s*, in the update too.** The near-term numbers held up, but rest-of-season error came back up to 4.56, because rookies whose early minutes look normal still climb later.
- **A deeper minutes dip (0.45).** It had the lowest rest-of-season error over all rookies when every rookie got it (4.47), and it was the pick in every season when each was scored with the setting chosen on the other two. But it projected rookies' first four games at 0.86 of what they scored, 0.70 for rookies projected for 20+ minutes, and dragged week‑1 projections for all players to 0.967 of what they scored, per game. 0.30 is the setting that does best on all rookies' and the 20+ minute rookies' rest-of-season error together.
- **Letting rookies' minutes move faster** (a minutes prior of 4 or 2 games instead of 8): the update followed the low early minutes sooner, and rest-of-season projections after 5 games fell further below what rookies scored (0.89 and 0.86).

**Second-year players.** A player with NBA minutes last season but none the season before (a second-year player, mostly) has a minutes dip of his own, on top of the general one, by how small his role is:

```
minutes × (1 − 0.40·s·r),  r = exp(−(n − 1) / 5)
```

*s* is 1 for a preseason projection of 15 minutes or less, 0 from 28 minutes, in between linearly. Output per minute has only the general dip.

| Game of the season | 1 | 2 | 3 | 5 | 8 | 10 | 15 | 20 |
|---|---|---|---|---|---|---|---|---|
| Minutes vs his level, projected for 15 or less | 0.56 | 0.64 | 0.71 | 0.81 | 0.90 | 0.93 | 0.98 | 0.99 |
| Projected for about 21.5 (*s* = ½) | 0.74 | 0.80 | 0.84 | 0.90 | 0.95 | 0.97 | 0.99 | 1.00 |

Measured on every second-year player's games in ESPN's game logs for the 1,000 most-rostered players, 2023‑24 to 2025‑26 (193 player-seasons), not just the season-end pool. Their preseason minutes aren't low: 0.98 of what they averaged over the season. Their rest-of-season projection before the first game was 0.98 of what they scored. But their first games fall short of their own level, the more the smaller the role. Each player's minutes against his minutes in the middle of his season (30–70% of his team's games):

| Games of the season | 1 | 2–3 | 4–5 | 6–8 | 9–12 |
|---|---|---|---|---|---|
| Veterans | 0.94 | 0.97 | 0.99 | 0.99 | 1.01 |
| Second-year players | 0.76 | 0.86 | 0.91 | 0.94 | 0.99 |
| projected for under 15 minutes | 0.45 | 0.71 | 0.79 | 0.93 | 0.89 |
| 15–22 | 0.74 | 0.84 | 0.91 | 0.89 | 1.04 |
| 22–28 | 0.95 | 0.92 | 0.93 | 0.98 | 0.98 |
| 28+ | 0.93 | 1.01 | 1.04 | 1.01 | 1.03 |

With only the general dip the update read those games as the role he'd keep. After 3, 5, 10 and 20 games, second-year players' rest-of-season FP/G was projected at 0.93, 0.92, 0.91 and 0.92 of what they then scored (veterans 1.00–1.02). The second-year dip works like the rookie one. The update counts his early minutes scaled back up by it, and the weekly windows project his next games lower. Unlike rookies, second-year players' preseason minutes already match their season, dip included. So the level the update starts from is his preseason minutes divided by his dip's average over the games he's projected to play. Before his first game, his rest-of-season projection stays what it was.

From the projection the app would have made after *c* of his games, against what he then scored:

| After *c* games | 0 | 3 | 5 | 10 | 20 |
|---|---|---|---|---|---|
| Rest of season, projected / actual: before | 0.98 | 0.93 | 0.92 | 0.91 | 0.92 |
| after | 0.97 | **0.98** | **0.97** | **0.96** | **0.96** |
| Next 10 games: before | 1.16 | 1.04 | 1.02 | 0.97 | 0.95 |
| after | **1.06** | 1.05 | 1.05 | **1.02** | **0.99** |

Averaged over those five points, second-year players' rest-of-season error fell from 4.28 to 4.16 FP/G and next-10-game error from 4.72 to 4.63, in every season (rest of season 3.73 → 3.69 in 2023‑24, 4.03 → 3.91 in 2024‑25, 4.89 → 4.71 in 2025‑26). A paired bootstrap over player-seasons puts the rest-of-season change at −0.13 FP/G (95% interval −0.23 to −0.02) and next-10 at −0.10 (−0.15 to −0.04). By preseason role (rest of season / next 10, error in brackets):

| Preseason minutes | under 15 | 15–22 | 22–28 | 28+ |
|---|---|---|---|---|
| Second-year players | 76 | 72 | 25 | 20 |
| Before | 0.80 (4.57) / 0.97 (4.52) | 0.96 (4.20) / 1.08 (4.79) | 0.96 (4.57) / 1.03 (4.68) | 0.98 (3.59) / 1.02 (5.29) |
| After | **0.86 (4.25)** / 0.97 **(4.42)** | **1.02 (4.14)** / 1.08 **(4.67)** | **0.98 (4.48)** / 1.03 **(4.64)** | unchanged |

Rookies and third-year players don't change. Veterans hardly do (3.829 → 3.832 FP/G): the few with a season missed two years ago get the dip too. All 1,573 player-seasons together: 4.052 → 4.040 (−0.013, 95% interval −0.025 to −0.001).

In the app's rest-of-season backtest (`scripts/backtest_recency.py`), error fell in every season: 4.536 → 4.514 FP/G (2025‑26), 3.968 → 3.962 (2024‑25), 4.184 → 4.174 (2023‑24). In the weekly check above (`scripts/backtest_sims.py`'s projections, per game), it is about even: second-year players' per-game error 7.022 → 7.032 FP (weeks 1–3: 7.700 → 7.662, 4–6: 7.483 → 7.430; the change is within noise, 95% interval −0.026 to +0.045), all players' 7.038 → 7.039, and for the 150 most valuable players 7.413 → 7.409. Week 1 is the cost, as with rookies: the pool's second-year players, the ones still rostered at the end of the season, went from 0.98 to 0.88 of what they scored in week 1, and all players' week 1 from 0.973 to 0.964. From week 4 on they're closer to 1 than before (week 6: 0.95 → 0.98, week 8: 0.95 → 0.98).

Tried and dropped:
- **The same dip for every second-year player.** Established second-year starters have no dip to climb out of: projected 28+ minutes, it put their next 10 games at 0.88 of what they scored after no games seen. Scaling by role keeps them where they were.
- **Leaving the starting level at the preseason projection.** The dip then lowered every small-role second-year player's rest-of-season projection before the first game, to 0.93 of what they scored.
- **Fading over 8 games instead of 5** (or 3), and a 0.30 depth. 8 games gained about as much on the wide sample (4.16 / 4.61), but missed more in the weekly windows (second-year per-game error 7.051, weeks 7 and 10 worse); 3 games and 0.30 gave up more of the gain (4.18–4.19 / 4.63–4.66).

**Years in the league.** Rookies and second-year players were the visible part of a wider pattern. The app now knows each player's first NBA season (`Player.first_season`: the earliest season in the bundled history or his debut year, counted before his history is trimmed to two seasons), and his years in the league shape his whole season. Each player against his own games 21–40, so who keeps playing can't bias it (ESPN's game logs for the 1,000 most-rostered players, 2023‑24 to 2025‑26):

| Fantasy points, games of the season | 1–10 | 11–20 | 21–40 | 41–60 | 61–82 |
|---|---|---|---|---|---|
| Year 1 | 0.77 | 0.93 | 1 | 1.11 | 1.17 |
| Year 2 | 0.83 | 0.95 | 1 | 1.01 | 1.13 |
| Year 3 | 0.89 | 0.94 | 1 | 1.14 | 1.16 |
| Year 4 | 0.94 | 0.97 | 1 | 1.04 | 1.09 |
| Years 5–6 | 0.95 | 1.00 | 1 | 1.02 | 1.05 |
| Year 7+ | 0.97 | 1.01 | 1 | 0.98 | 1.00 |

Players who drop out of a rotation reach game 61 less often, so these climbs are somewhat overstated. That's part of why the climb below is smaller than the table. Three changes follow, all from the same count of years:

- **A climb.** A player's output rises by *c* from his game 20 to his game 60 and then holds, with *c* = 0.15 × (7 − *y*) / 6 in his *y*-th season: 0.15 for a rookie, 0.025 in year 6, none from year 7. His own game count rises by his availability per team game, so a player expected to miss games climbs later. The climb is relative to the update's read of his games so far, which trails the game he's on because recent games count most: the read is his place on the climb averaged over those games, 60% at the minutes half-life and 40% at the rate half-life (from games 21–40 to games 61+, about 60% of the climb was minutes). It reaches rest-of-season value, weekly windows, matchup odds and trades through the same daily form as the dips. A preseason projection is a season average with the climb in it, so his level before any games is that average over the climb's average across his team's season, and his projection before his first game stays what it was.
- **An opening dip for years 3 and 4:** half and a quarter of a second-year player's, by role in the same way.
- **Veterans' minutes × 0.98 from year 7 and × 0.97 from year 11.** Their minutes ran 2–4% below projection in every season, and every minutes role from 15 up ran at or above 1.

Rest of season, projected / actual, for every player with 10 games left (1,485 player-seasons). Each projection is made over his team's games left, knowing nothing about which of them he plays:

| After *c* games | 3 | 10 | 20 | 35 | 50 |
|---|---|---|---|---|---|
| Year 1: before | 1.01 | 0.98 | 0.94 | 0.91 | 0.89 |
| after | 1.02 | 1.00 | 1.00 | 0.99 | 0.95 |
| Year 2: before | 0.98 | 0.95 | 0.95 | 0.96 | 0.92 |
| after | 0.99 | 0.98 | 1.02 | 1.03 | 0.98 |
| Year 3: before | 0.93 | 0.91 | 0.90 | 0.88 | 0.92 |
| after | 0.95 | 0.94 | 0.96 | 0.93 | 0.97 |
| Year 4: before | 0.95 | 0.96 | 0.95 | 0.95 | 0.94 |
| after | 0.96 | 0.98 | 1.00 | 0.99 | 0.97 |
| Years 5–6: before | 0.97 | 0.97 | 0.98 | 0.97 | 0.97 |
| after | 0.97 | 0.98 | 0.99 | 0.99 | 0.99 |
| Years 7–10: before | 1.03 | 1.01 | 1.02 | 1.02 | 1.00 |
| after | 1.01 | 0.99 | 1.00 | 1.00 | 0.98 |
| Year 11+: before | 1.05 | 1.03 | 1.03 | 1.03 | 1.02 |
| after | 1.02 | 1.00 | 0.99 | 1.00 | 0.99 |

They're closer to 1, not all at it. Across these groups, from 0 to 35 games seen, the average gap from 1.00 fell from 0.041 to 0.019 and the widest from 0.122 to 0.069. Year 3 stays the lowest.

Averaged over 0–50 games seen, all players' rest-of-season error fell from 4.212 to 4.181 FP/G (−0.030, 95% interval −0.052 to −0.009) and next-10-game error from 4.820 to 4.801 (−0.024, −0.037 to −0.010). Rest of season by season: +0.012 in 2023‑24, −0.038 in 2024‑25, −0.061 in 2025‑26. For players projected for 20+ minutes, it fell from 4.057 to 4.018.

Each change did a different job, measured alone against the app before them:

| Change | Rest of season | Next 10 | Average gap from 1.00 | Widest |
|---|---|---|---|---|
| Veterans' minutes | −0.034 | −0.022 | 0.034 | 0.122 |
| Year 3–4 dips | −0.003 | +0.003 | 0.038 | 0.118 |
| Climb | +0.005 | −0.005 | 0.028 | 0.075 |
| All three | −0.030 | −0.024 | 0.019 | 0.069 |

Nearly all of the error gain is the veterans': −0.082 (−0.124 to −0.042) in years 7–10 and −0.114 (−0.188 to −0.041) from year 11. Young players' error didn't move beyond noise (year 1 +0.004, year 2 +0.039, year 3 −0.037, year 4 +0.007, years 5–6 +0.013, each ±0.03–0.08). The climb is there because their projections ran low as a season went on, and it fixes that without lowering their error.

In the app's rest-of-season backtest (`scripts/backtest_recency.py`, players with 40+ games), error was 4.513 → 4.445 FP/G in 2025‑26, 3.963 → 3.899 in 2024‑25, and slightly worse in 2023‑24, 4.170 → 4.181.

These settings were chosen on 2023‑24 to 2025‑26, so that table flatters them. To check, each of those seasons was held out in turn: the climb size and veterans' minutes were picked on the other two, by closest to 1.00, and scored on the one left out. The picks landed close to what shipped (climb 0.15–0.20, years 7–10 at 0.97–0.99, year 11+ at 0.96–0.97). Alignment beat the old app in all three seasons (average gap 0.033 → 0.026, 0.053 → 0.039, 0.047 → 0.029). Rest-of-season error moved +0.034, −0.041 and −0.034 FP/G, none clearly different from zero alone.

The exact code against the app before these changes, season by season, on a second harness (its next-10 count differs a little from the one above: −0.030 for 2023‑26 where that one has −0.024):

| Season | Rest of season | Next 10 |
|---|---|---|
| 2025‑26 | −0.062 (−0.099 to −0.027) | −0.037 (−0.062 to −0.012) |
| 2024‑25 | −0.040 (−0.077 to +0.001) | −0.033 (−0.057 to −0.007) |
| 2023‑24 | +0.013 (−0.025 to +0.051) | −0.019 (−0.042 to +0.006) |
| 2022‑23, not used to choose, no ESPN in the blend | +0.020 (−0.017 to +0.056) | −0.012 (−0.036 to +0.011) |
| 2021‑22, used only to check settings | −0.044 (−0.082 to −0.005) | −0.052 (−0.077 to −0.028) |
| 2020‑21, used only to check settings | −0.008 (−0.043 to +0.029) | −0.030 (−0.054 to −0.006) |

Alignment improved in all six seasons (average gap 0.034 → 0.016 pooled). Error was flat in 2020‑21 and 2022‑23 and lower in 2021‑22; among the three recent seasons it was lower in 2024‑25 and 2025‑26 and flat in 2023‑24. Pooled over all six, rest of season −0.021 (−0.036 to −0.006) and next 10 −0.031 (−0.041 to −0.021); over the last four, −0.018 (−0.037 to +0.001) and −0.026 (−0.037 to −0.013).

So the older seasons aren't as clean a win as the recent ones. Year 3 stays about 4% low (0.93 → 0.96 over all six). Veterans' ratios vary by season: in 2022‑23 they weren't running high, and the trim took them too low (years 7–10 0.98 → 0.96, year 11+ 1.01 → 0.98). ESPN's projections for that season fail our audit and aren't in its blend, which may be part of it; that hasn't been checked. In 2020‑21 the worst group got further off (0.048 → 0.068), as year 1 ran high that season and went higher.

Early in a season these changes run a little low by design. Young players' opening level comes down so their season average holds, and veterans' minutes are trimmed, so over the first 17 days all players' projections went from 1.007 to 0.982 of what they scored, across those six seasons. Error there barely moved (−0.022, with no single season's interval clearing zero). The first 17 days of 2026‑27 went from 1.061 to 1.033, with error 5.288 → 5.156 (−0.132, −0.219 to −0.044). That's mostly this season's players running 6% under projection so far, which favors any trim, and the climb hasn't started, so it's weak support at best.

Matchup and playoff odds barely moved. On AWS Lambda, 300 synthetic leagues (100 per season) ran each way, old and new projections forecasting the same rosters and real results, once with managers trusting the old projections and once the new. Weekly win-odds Brier went 0.1864 → 0.1858 and 0.1869 → 0.1869. Playoff Brier went 0.1355 → 0.1359 (+0.0004, −0.0001 to +0.0009) and 0.1360 → 0.1362 (+0.0002, −0.0003 to +0.0007). Projected weekly scores moved about 0.9% closer overall (real against projected, −2.3% → −1.4%), and the 80% range held 79.6% → 79.2% and 79.3% → 79.0% of real scores. By season, 2025‑26 got a little better and 2023‑24 a little worse (playoff Brier +0.0014 and +0.0007; its scores already ran above projection and now run further above). Every league in a season shares the same real games, so these intervals understate the uncertainty: three seasons is the real sample.

Tried and dropped:
- **Counting the climb over the games he really played.** This first version looked much better (−0.052 rest of season), but it knows the future: a player who ended with 25 games got almost no climb and one who ended with 80 got all of it. Counted the way the app first did, with him playing every team game left, error rose 0.027 (+0.003 to +0.052) and rookies' went from 4.82 to 4.99. The app and `scripts/backtest_recency.py` now share one count, `climb_factors`.
- **A flat multiplier by years in the league.** Fitted on two seasons and scored on the third, it brought totals to about 1.00, but error rose (+0.017 rest of season, +0.083 next 10): it pushed early-season projections further above what young players were about to score. Their shortfall is about timing, and partly that players who beat their projection get more games, which a multiplier can't separate. Splitting it by role was worse.
- **Other climb sizes.** A rookie climb of 0.075, 0.1125, 0.15 or 0.20 changed rest-of-season error by −0.038, −0.035, −0.030 or −0.019, close enough to be noise, with average gaps of 0.024, 0.021, 0.019 and 0.018. 0.15 takes nearly all of the alignment; 0.20 adds little and gives back error, most of all in 2023‑24.
- **A climb table by year** (year 3 at 0.15 instead of 0.10). It lifted year 3 by about a point, and year 3's error got worse in 2020‑21 (4.06 → 4.11). Not worth six separate numbers.
- **Veterans' minutes × 0.97 from year 7.** About the same error as the split (−0.034), with 2023‑24 worse (+0.017), and no better than 0.98 for years 7–10 in the older seasons.

### 1.5.3 Teammates who sit (the teammate factor)

When a team's best player sits, the others score more. In the 2022‑23 to 2025‑26 box scores, on nights a team's top fantasy scorer (25+ games, 28+ minutes) missed and every other regular (24+ minutes) played, outside the team's last 12 games, his teammates scored **8.8% more** than in their own games beside him within 15 team games either side. About half was minutes (+4.7%), half output per minute (+3.9%). It held in every season (+9.0%, +8.1%, +6.9%, +10.5%) and leaned toward the bench: +12% at 12–20 minutes, +9% at 20–26, +7% at 26 or more. With rest nights and end‑of‑season tanking left in, the lift reads +14%, because several regulars sit together; the app's absences add up teammate by teammate, so that case is covered without the inflated number.

`AnalysisContext.teammates` (fbb/context.py) turns that into a per‑day factor on each player's projection, multiplied into `form` with the opening and return dips, so lineups, the matchup simulator, rest‑of‑season values and add/drop advice all see it:

- Each teammate *t* carries a share *s_t* of his team's output: his FP/G over the sum of the team's top 10.
- On day *d*, *t* sits with probability *q_t(d)* = 1 − his chance of playing (his injury status and games out, or the everyday chance of missing).
- A player in a role of *m* minutes is projected at × (1 + 0.45 · r · Σ *s_t q_t(d)*) / (1 + 0.45 · r · Σ *s_t w_t(d)*), r = 24 / *m* (at most 2.5), the factor kept within 1/1.35 and 1.35.
- *w_t(d)* is what his projection already holds of *t* sitting. From his own recent games: how often *t* sat in them, over his last games fading with a 10‑game half‑life, shrunk 40% toward *t*'s season miss rate. With nothing to go on, *t*'s everyday chance of sitting that day with any known absence taken out, worth 3 games. So a team with nobody hurt comes out even, a player is lifted on the days a teammate is expected out, and a player who has been filling in for a star is projected lower once the star is back, though not all the way, since fill‑ins keep part of the role.

Scored on `scripts/backtest_sims.py`'s weekly projections (weeks 1–19 of 2023‑24 to 2025‑26, 49,581 player‑games, each game projected as at the start of its week against what the player scored):

| Games | Projected / scored, before → after |
|---|---|
| A teammate out (factor above 1.03, 11,372 games) | 0.944 → 0.991 |
| A teammate back (factor below 0.97, 3,952 games) | 1.036 → 0.981 |
| All games | 0.988 → 0.998 |

RMSE went 13.352 → 13.335 FP per game and mean absolute error 10.562 → 10.555, lower in each season (13.330 → 13.315, 13.363 → 13.356, 13.363 → 13.334) and in week 1, weeks 2–4 and weeks 5 on. Strengths 0.35–0.55, role powers 0.4–1.0 and a cap of 0.25 scored within 0.01 of it.

Tried and dropped:
- **Letting a player's whole recent rate count.** Returns stayed at 0.962 of what fill‑ins scored: they keep more of the role than that assumes.
- **Scaling the recent rate down.** It also cancels the everyday chance that someone sits, so every player rose, all games to 1.05–1.13.
- **The season miss rate as the starting point with no games.** Healthy players rarely miss their next games, so the factor fell below 1 for everyone early on: week 1 went from 0.938 to 0.914 of what players scored.
- **The next week's everyday chance for every day.** Week 1 was right, but later days rose with the season miss rate, and all games ran 1.012.

Unlike the team‑minutes budget the app dropped (section 1.6), which ran about 7% high because teammates' recent games already showed who absorbs an absence and it counted that again, the factor moves a player only by how far his teammates' expected absences differ from what his recent games already hold.

### 1.6 Bounded adjustments (the "news" layer)

Only structured signals change numbers, and each has a cap:

| Signal | Effect | Bound |
|---|---|---|
| ESPN injury status / return date | Games missed only (rates untouched). Defaults: OUT 4 games, IR 12, suspension 3, day-to-day 0.5. A return date that has already passed is ignored: the default or the injury note applies | Never more than the team's games left |
| Return-time phrase in the official injury note ("3-to-4 months", "season-ending") | Games missed only, used if longer than the default | Same |
| New team since last season | Game-to-game uncertainty ×1.15; rates unchanged | — |
| League override by a member (logged to the feed) | Minutes, optional games out | ±15% minutes |
| **All minutes adjustments combined** | | **−20% / +15%** |

Free-text news headlines are shown for context only and are never parsed into numbers.

There is no team minutes budget. An earlier version scaled each NBA team's healthy players toward 236 minutes a game (±8%) so that injuries would hand out playing time. On 28,526 player-games in 2023‑24 to 2025‑26, projections were unbiased before that step (real/projected 0.99–1.01) and about 7% too high after it for the players it raised the most (real/projected 0.93 at the cap). Teammates' recent games already show who absorbs an absence, so the step counted it twice (`scripts/backtest_sims.py`).

## 2. Backtest

Rolling origin: the model for season *T* is trained only on seasons before *T*. The ensemble weights used to score *T* are fitted only on folds before *T*. Error is in fantasy points under ESPN default H2H points, the reference league's settings.

**Head-to-head with ESPN.** Players with 20+ games and a genuine ESPN preseason projection; test seasons 2021‑22, 2023‑24, 2024‑25 and 2025‑26.

| Method | FP/G MAE | FP/G RMSE | Season-total MAE | Rank ρ (season FP) |
|---|---|---|---|---|
| Last season repeated | 4.80 | 6.08 | 514 | 0.668 |
| SPS baseline | 4.56 | 5.83 | 469 | 0.704 |
| ESPN preseason | 4.57 | 5.79 | 507 | 0.736 |
| LightGBM alone | 4.41 | 5.60 | 456 | 0.729 |
| **Ensemble** | **4.33** | **5.49** | **446** | **0.737** |

**All players with 20+ games, all five test seasons** (ESPN not required):

| Method | FP/G MAE | FP/G RMSE | Season-total MAE | Rank ρ |
|---|---|---|---|---|
| Last season | 5.18 | 6.60 | 506 | 0.657 |
| SPS | 4.97 | 6.33 | 470 | 0.685 |
| LightGBM | **4.55** | **5.73** | 437 | 0.739 |
| **Ensemble** | 4.56 | **5.73** | **428** | **0.742** |

By season, the ensemble's FP/G MAE vs ESPN's: 4.30 vs 4.46 (2021‑22), 4.20 vs 4.48 (2023‑24), 4.10 vs 4.48 (2024‑25), 4.72 vs 4.84 (2025‑26). It beat ESPN in every season.

**Interpretation.** ML measurably helps on per-game accuracy and on season totals. It does not improve the *ranking* of players over ESPN alone; that difference is within noise. This is why ML is one input to a blend rather than the projection.

### Data audit

ESPN keeps a single "projection" per past season. For **2019‑20** and **2022‑23** it was evidently refreshed in-season:
- In 2022‑23, projected games average 37.5, a rest-of-season count.
- In both seasons, errors are about 40% below every other year.

Using them would leak in-season information into training and flatter ESPN, so the training script detects and drops them automatically. The rule: mean projected games < 65% of a season, or error < 75% of the median season. Earlier versions of this model that did not do this reported a misleadingly large ML advantage.

## 3. Team strength

1. **Daily lineups.** For every remaining day, the optimal legal lineup is solved exactly. A player's value doesn't depend on which slot he fills, so the startable sets form a transversal matroid. Greedy-by-value with Kuhn augmenting paths [7] is optimal, equivalent to the Hungarian method on the assignment problem but faster.
2. **Weights.** Each player's lineup weight is expected fantasy points × probability of playing that day: 0 during an injury window, otherwise his availability. A healthy player's next games are more likely than that: the injuries that would keep him out are mostly on the report already. His chance of missing his next game is 30% of his season miss rate, and it climbs back to the season rate over about 9 team games (`exp(−games ahead / 9)`). In 2023‑24 to 2025‑26 game logs, healthy rotation players missed 8% of their next two games and 24% over a season. Players back from an injury keep the season rate. At the start of a season, with the injury report fresh from training camp, healthy players miss even less: 0.76–0.85 as often as the ramp says in their team's 2nd to 6th games, and as often from about the 7th. So in his team's *n*-th game of the season (0 = the opener) a healthy player's chance of missing is also scaled by `1 − 0.6 · exp(−n / 2)`: 0.40 at the opener, 0.78 in game 2, 0.92 in game 4. In 2026‑27 all 90 rostered players ESPN listed as active before their team's opener played it. The ramp alone expected 6.9 of them to sit; with the season-start factor, 2.8. Today, a game in progress counts only the minutes he hasn't played yet, and a finished game counts nothing: what he scored is already in the matchup total. Each NBA team's own tip-off time tells which games are over; older data with only the day's first and last tip-off can tell only once every game is.
3. **Depth.** When a starter sits, the best playing bench player fills the expected vacancy, so depth has value.
4. **Roster limits and pickups.** A team holds its active slots plus one IR slot per injured player it can put there (OUT or IR, or already in its IR slot), and only while he's out. The day an IR player is back, a full team is a player over the limit, and its lowest-value player from then on is dropped. Without this, the returning player and everyone else played the rest of the season: a phantom extra player worth 35–50 points a week. A pickup plays from the day his waiver claim clears (ESPN's processing date, else the league's waiver period) and never in a game that has already tipped off. The player dropped for a waiver claim plays until it clears.
5. **Weekly distribution.** Mean = sum of expected starts × FP/G, lower in a player's first games of the season and his first games back from an absence (§1.5.2). Variance = sum of `q·σ² + q(1−q)·μ²` over starts (game volatility plus play/no-play), plus two swings that last a whole week: each player's level (10% of his expected points that week, squared) and the whole roster's (6% of the team's expected total, squared). The roster's swing grows in over the season's first weeks, as `6% × (1 − exp(−g / 8))` with *g* the league's games per team so far: 0 in week 1, about 2% in week 2, 4% in week 4 and nearly the full 6% by week 8. Early in a season rosters don't run hot or cold together (§4, calibration). Games aren't independent within a week: role, form and the projection's own error carry over from one game to the next. Points leagues only. A sum of ~35 player-games is close to Normal.
6. **Matchups.** `P(A beats B) = Φ((μA − μB) / √(σA² + σB²))`. The current week adds points already scored. Category leagues use Normal per-category totals (percentages via the delta method) and a Poisson-binomial count of categories won.
7. **Power score.** `w × all-play win% so far + (1 − w) × projected all-play win%`, with `w = 0.5 × weeks played / regular-season weeks`. All-play is every team against every other team in the same week, ties as half a win, so both parts leave out schedule luck. There are two scores, which differ only in the weeks projected:
   - **Next 3 weeks:** this week (points already scored included) and the next two. Teams are ranked by this one, so the ranking is how good a team is right now, injuries and all. At the end of the season it covers the weeks that are left, playoff rounds included.
   - **Rest of season:** every regular-season week after this one, with the team's rank by it.

   The part so far uses the real weekly scores; a team on a bye sits that week out. Week 1 is all projection, halfway the results are a quarter, and by the end they're half. Category leagues and sources without weekly scores use the record win% for the part so far, at the same weight.

   Until 7.2.1 there was one score: the head-to-head record at the full share of the season played, and the rest-of-season projection. The record let the schedule move teams, and the long view ranked a team missing its stars for a month as if they were playing. The test was 900 synthetic 10-team leagues (300 a season, the league builder of `scripts/backtest_sims.py`) on real box scores. Every formula was scored at the start of weeks 2 to 17 on the share of team pairs it put in the right order by real all-play win rate:

   | Formula | Next 3 weeks: 2023‑24 | 2024‑25 | 2025‑26 | All | Rest of season: all |
   |---|---|---|---|---|---|
   | Record × share played, rest of season (before) | 64.4% | 64.3% | 64.9% | 64.5% | 63.9% |
   | **Rest of season**: all-play so far × half the share | 66.5% | 66.8% | 67.0% | 66.8% | 66.1% |
   | Next 3 weeks' projection only | 68.8% | 68.9% | 68.7% | 68.8% | 66.1% |
   | **Next 3 weeks**: all-play so far × half the share | 69.1% | 68.8% | 68.5% | 68.8% | 66.4% |
   | Next 3 weeks: all-play so far × the full share | 68.0% | 67.5% | 67.1% | 67.5% | 65.5% |

   The weeks so far add next to nothing to the projection here, but these managers always set their best lineup. In a real league the scores so far also show who doesn't. The order can turn on the horizon when teams are close: looking 2 or 4 weeks ahead scored about the same (68.5% and 68.3%).
8. **Season simulation.** 5,000 runs of the real remaining schedule, then seeding (win percentage, tiebreak by strength) and your bracket, including two-week rounds and byes. Seeding goes by win percentage because with an odd number of teams some play a game fewer: counting wins gave each extra game about 8 points of playoff odds. In points leagues each run also draws every team a level for the rest of the season (mean 1, SD 10%) that scales its projected points every week, for injuries, trades and form that last. Without it the weekly swings average out over a season and the odds come out far too sure. Only points still to be played are scaled: what a team has already scored this week, or in a finished week whose result hasn't posted, is fixed. Once ESPN lists the playoff bracket, the playoffs are played from where they stand: the teams still in it, the games as ESPN paired them (consolation games don't count), and the results so far, so a team that has been knocked out has no title odds. The outputs are projected record, playoff odds, title odds and average seed.
9. **Explanation.** Each rank is explained by:
   - fantasy points per week from each scoring stat vs the league average;
   - each player's expected contribution;
   - empty starting slots and bench-stuck games;
   - schedule volume;
   - points lost to injuries.

## 4. Matchup simulator

The season-long model uses the Normal approximation above. The **Matchups** page instead plays a single week out 10,000 times (`fbb/matchup_sim.py`).

1. **Each player-game.** The player plays with his availability probability (0 inside an injury window, or if you toggle him to sit). He then gets a role shock `S ~ Gamma(mean 1)` that scales every stat together (minutes, usage, foul trouble). In his first games of the season or back from an absence its mean is his opening and return dip instead of 1 (§1.5.2). Finally, independent Poisson counts are drawn for 2s made/missed, 3s made/missed, FTs made/missed, rebounds, assists, steals, blocks, turnovers and fouls, with means `rate × S`. A double-double or triple-double is drawn once per game at the projected rate, so a player gets at most one a game and a team's week adds them up. Poisson thinning makes makes and misses independent given `S`, so shooting percentages emerge from simulated attempts.
2. **Calibration.** For fantasy points (linear in those counts), `Var(FP) = Var_Poisson + μ²·Var(S)` exactly. `Var(S)` is solved per player so the simulated spread equals his projected game-to-game SD. Checked: Jokić 65.1 ± 24.1 projected vs 65.1 ± 24.2 simulated. In points leagues each player's shocks are also multiplied by a level for the week (`Gamma`, mean 1, SD 10%) and the whole roster's by another (SD 6%, smaller in a season's first weeks), the week-level swings of §3.
3. **Lineups.** Each day's lineup is set from expected values, as a manager would set it. Because lineups lock at tip-off, a starter who doesn't play is replaced by the best *eligible* bench player who does.
4. **Scoring.** Points leagues sum fantasy points and add points already scored this week (ESPN's live total). Category leagues compare every category, with percentages from simulated makes/attempts and accrued category totals added where ESPN provides them. Ties count half.
5. **Outputs.** Win, loss and tie probabilities; score and margin distributions with 80% ranges; per-day expected points and player-games; each player's expected contribution, 80% range and *swing* = P(win | his week in the top quarter) − P(win | bottom quarter).
6. **What-ifs.** A fixed random seed is used per request, so sitting a player is a clean before/after comparison.

The simulator's team means land within ~1% of the analytic weekly projection. The small gap is because the simulator respects slot eligibility for fill-ins and the analytic shortcut doesn't. Win probabilities agree within ~1 point.

### Calibration against real seasons

`scripts/backtest_sims.py` asks the app's own code the questions it answers in the app and scores the answers against real games. It builds synthetic 10-team leagues on 2023‑24 to 2025‑26 box scores: ESPN default points scoring and roster, daily lineups, 19 matchup weeks and 4-team playoffs. Managers draft and make weekly pickups. Projections at each week's start see only earlier games. The study ran 192 league-seasons (18,240 weekly matchups) on AWS Lambda; settings that tie went to the simpler one.

| Weekly matchups | Before (0.5.3) | Now |
|---|---|---|
| Log loss of win odds (lower is better) | 0.578 | **0.561** (−0.017, 95% CI −0.021 to −0.012) |
| Brier score | 0.197 | **0.191** |
| Calibration slope (1 = calibrated, below 1 = too sure) | 0.90 | **0.97** |
| Scores inside the 80% range | 69% | **80%** |
| Real score vs projected | +6.4% | −2.1% |
| Player-games started per team-week (real: 39.2) | 34.3 | 39.9 |

| Playoff odds, all checkpoints | Before | Now |
|---|---|---|
| Brier score | 0.157 | **0.142** |
| Calibration slope | 0.49 | **0.93** |
| Title-odds Brier score | 0.094 | **0.085** |

Each change, tested alone and in combination:
- **Healthy players' next games (§3).** Without the ramp, teams started 5 fewer player-games a week than they really did. The ramp alone, with the team minutes budget still on, overshot: −9% bias.
- **Team minutes budget removed (§1.6).** Taken together with the ramp, the bias is −2%.
- **Week-level swings.** Without them the odds were too sure (slope 0.75) and 80% ranges held 70% of the time. Team swings of 4% were too small; 6% and 8% tied. Adding the 10% player swing made the calibration best. Scaling every game's role shock by 1.4 instead helped less.
- **Next-game miss rate.** 45% of the season rate instead of 30% was worse (log loss +0.002).
- **Season level for playoff odds.** 0.10 and 0.15 tied on Brier score; 0.10 is better calibrated (slope 0.93 vs 1.17). Odds before week 4 were still too sure (slope 0.5 at week 1; 0.64 on the local run below, 0.95 after the week-1 fixes there).
- **Opening dip (§1.5.2)**, on a separate local run of 96 league-seasons. Week-1 team scores had been projected 12.4% above real (9.6%, 15.3% and 12.1% by season), and 80% ranges held only 65% of week-1 scores. With the dip: 3.3% above (0.7%, 6.0%, 3.2%), and 80%. Points per player-game started in week 1 went from 1.081 to 0.993 of real. What was left was starts: simulated teams started 4% more player-games in week 1 than real teams did (next bullet). Over the season: log loss 0.5662 → 0.5658, Brier unchanged (0.1925), playoff-odds Brier 0.142 → 0.134 (slope 0.90 → 1.06), title Brier unchanged (0.086).
- **Week-1 starts, season start and return dip (§1.5.2, §3)**, on the same 96 league-seasons. The 4% was the study's, not the app's. Mid-season, the study stands in for the injury report with how long absences like each one lasted, but before week 1 nobody has missed a game, so it had no injury report at all. Players who would miss their team's opener were simulated as healthy: 2,740 week-1 games, where they played 263. Now a player who missed his team's opener stands in for one the report lists, out for as long as season-opening absences lasted in the other seasons (about 15 games on average). The app gets this from ESPN. That alone took week-1 starts to 0.966 of real. The rest was healthy players: they miss less at the start of a season than the ramp says (§3 step 2).

| 96 league-seasons | Before | Injury report in week 1 | + season start | + return dip (now) |
|---|---|---|---|---|
| Week-1 player-games started vs real | 1.040 | 0.966 | 0.996 | **0.996** |
| Week-1 team score, projected vs real | +3.3% | −4.7% | −1.6% | **−1.7%** |
| Week-1 Brier | 0.225 | 0.162 | 0.160 | **0.160** |
| Log loss, all weeks | 0.5658 | 0.5579 | 0.5576 | **0.5567** |
| Brier, all weeks | 0.1925 | 0.1892 | 0.1891 | **0.1881** |
| Playoff-odds Brier | 0.134 | 0.133 | 0.133 | 0.136 |
| Title-odds Brier | 0.086 | 0.086 | 0.086 | **0.084** |
| Week-1 playoff odds, calibration slope | 0.64 | 0.77 | 0.78 | **0.95** |

  The return dip changes projections, and so every draft and pickup, so its leagues aren't the same leagues: on 96 league-seasons its differences are within noise (log loss −0.0009, 95% interval −0.010 to +0.008; playoff Brier +0.002, −0.005 to +0.010). What it does to players is measured directly in §1.5.2.
- **The roster-wide swing in a season's first weeks (§3 step 5)**, on the same 96 league-seasons. With the week-1 bias gone, the early ranges were too wide: 80% ranges held 90% of real week-1 scores and 86% of week 2's, and win odds in weeks 1–3 were too timid (calibration slope 1.33). Week 1's errors were about what the players' own swings add up to, with nothing left for a roster-wide one. With the swing growing in over the league's first 8 games per team:

| | Week 1 | Week 2 | Week 3 | Weeks 4–6 | Weeks 7–19 |
|---|---|---|---|---|---|
| In the 80% range, full swing | 0.90 | 0.86 | 0.83 | 0.83 | 0.79 |
| In the 80% range, growing in | **0.83** | **0.79** | **0.78** | **0.80** | 0.79 |

  The win-odds calibration slope went from 1.33 to 1.15 in weeks 1–3 and from 1.03 to 0.97 in weeks 4–6, and stayed 0.89 after. Weekly log loss fell 0.5567 → 0.5558 (paired −0.0009, 95% interval −0.0016 to −0.0003), Brier 0.1881 → 0.1879, and week-1 Brier 0.160 → 0.158. Playoff and title odds didn't move. A 4-game ramp did less (−0.0005), and a 12-game one was worse than 8 (+0.0006, 95% +0.0001 to +0.0012), with weeks 4–19 too sure. Week 1 is still a little wide (83%): the projected game-to-game spread runs high early in a season (§8).
- **The rookie dip (§1.5.2) on top**, on the same 96 league-seasons. Like the return dip it changes projections, and so drafts and pickups. 80% ranges held 0.82 of real week-1 scores, 0.78 of week 2's and week 3's, and 0.79 after (0.83, 0.79, 0.78 and 0.79 without it). The win-odds calibration slope went from 1.14 to 1.06 in weeks 1–3, 0.97 to 0.91 in weeks 4–6 and 0.88 to 0.92 after. Weekly log loss 0.5558 → 0.5523 (−0.0035, 95% interval −0.013 to +0.007 by league-season), playoff Brier 0.1356 → 0.1378 (+0.002, −0.007 to +0.011): within noise.

The same check runs every morning on this season's finished weeks (`scripts/daily_sims.py`, docs/AWS.md §4).

## 5. Improvement suggestions

- **Add/drop.** The top 30 free agents (by rest-of-season value, healthy) are each simulated in place of each of your 4 lowest-value players. The player in your IR slot is never one of them: dropping him frees only the IR slot, which a healthy pickup can't take. Only lineup-adjusted gains are shown, as per week, this week, and rest of season.
- **Streaming.** For the current matchup's remaining days, the expected gain from each healthy free agent, with the rest-of-season cost of the drop shown. A player on waivers counts only the games after his claim clears.
- **Weak spots**, ranked by points at stake:
  - unfilled starting slots vs league average
  - bench overflow, which suggests consolidation trades
  - sub-replacement players
  - injuries (including IR housekeeping)
  - weakest categories in category leagues
- **Lineup confidence.** `P(starter outscores best eligible bench alternative)` from both players' means and standard deviations.

## 6. Trades

- **Evaluation.**
  - Both rosters are re-simulated over the rest of the season with the trade applied.
  - Roster size is enforced: a team over the limit drops its lowest-value player (never one it just received), and an open spot is filled by the best healthy free agent. IR slots hold OUT players, plus whoever is already in a team's IR slot: ESPN leaves a player there after he's upgraded to day-to-day, but the team that gets him in a trade can't put him on IR. An injured player a team gets goes in an empty IR slot instead of costing a drop, but never opens a spot for a pickup, and holds the slot only until he's back: then the team drops its lowest-value player from that day (step 4 of Team strength), and the calculation names him and the date. A team already over its limit isn't charged a drop for that by a trade.
  - Outputs per team: change in rest-of-season points, per week, this week and in playoff weeks, plus playoff and title odds before and after (3,000-run simulation).
  - Verdict: **advantageous** at ≥ +1% of rest-of-season output, **disadvantageous** at ≤ −1%, otherwise **neutral**.
  - Fairness label: **balanced** if every verdict is neutral (even when every team moves the same way by less than 1%), else **win-win** if every team gains, **lose-lose** if every team loses, otherwise **favors** the team(s) that gain. A balanced trade also says why in plain words: a plain 1-for-1 gives the gap between the two players' FP/G and expected games, and any trade with more players, or a drop or pickup, says only that no team moves 1% after positions, schedules and roster spots, because comparing players would credit the wrong thing. Partner acceptance likelihood is a logistic curve in their % change, on the worse for them of Courtside's projection and the season numbers they see (below).
- **Finder.**
  - Each player contributes their per-game production above the league's waiver level, raised to the power of 1.35 and multiplied by their expected share of games available. The exponent gives extra weight to scarce production. A player at or below waivers on both estimates is excluded from suggested packages.
  - The smaller package needs at least 72% of the larger package's value on both estimates. In points leagues those estimates use projected FP/G and season FP/G, with five games of projection blended into the season average. The best players on both sides must also be within 10% of each other by that blended average. Category leagues use projected category value per game.
  - The finder shortlists comparable packages by rest-of-season value and then simulates both lineups, including roster spots and actual schedules. The season-average simulation uses the same lineups without opening dips, return dips, rookie growth or teammate adjustments.
  - All suggestions require a projected gain for your team and a nonnegative change on season averages. Partners must clear their threshold on both estimates. General suggestions and three-team rotations rank by the smallest lineup benefit across teams and estimates.
  - Targeted results rank by your projected gain. A close alternative needs comparable player value and the same improvement for your lineup. It can miss the partner's lineup threshold by at most 0.4 percentage points.

## 7. Valuation measures

- **Points leagues.** Rest-of-season value = FP/G × expected games, with a player's first games of the season and first games back from an absence each counted at its opening and return dips (§1.5.2). VORP uses the replacement level: the median FP/G of the five best healthy free agents in *your* league.
- **Category leagues.** G-scores [8]: `(x − μ) / √(σ² + τ²/G)`, where σ is the spread of per-game means across rosterable players and τ² is the per-game variance (overdispersed Poisson; binomial for percentages). G ≈ 3.5 games per week. Percentages use volume-weighted impact: makes − attempts × league %.

### 7.1 Breakout candidates

The **Breakouts** page ranks players by their chance of a breakout season (`fbb/breakout.py`).

- **What counts.** A season where a player's fantasy points per game rise by at least 5 over his last season, to at least 20, over at least 30 games, in ESPN default points. Only players with 20+ games the season before can have one: a rookie has no level to break out from. About one qualifying player in nine has one each year (390 of 3,441 player-seasons, 2018‑19 to 2025‑26).
- **The model.** A LightGBM classifier over what is known before the season starts, in five kinds of evidence:
  - *minutes*: last season's minutes, the change from the season before, and the minutes ESPN and the stat baseline project;
  - *usage*: shots, free throws and turnovers used per 36 minutes, and their change;
  - *efficiency*: true shooting and fantasy points per 36 minutes, and their change;
  - *development*: age, years in the league, and how far last season fell short of his best before it;
  - *projections*: the FP/G ESPN and the stat baseline (§1.1) project against last season's.

  Its scores are turned into probabilities by a logistic fit on out-of-fold predictions. The page shows the kinds of evidence that move each player's odds most (TreeSHAP [9], summed within each kind).
- **Backtest.** Rolling origin, as in §2: the model for season *T* is trained on seasons before *T*. Over 2021‑22 to 2025‑26 it is compared with ranking the same players by youth, by the minutes ESPN adds, and by the gain the stat baseline or ESPN projects. Seasons whose stored ESPN projection was refreshed in-season (§2, data audit) have their ESPN features left blank.

  | Ranking | AUC | Average precision | Breakouts in its top 25 |
  |---|---|---|---|
  | Youngest first | 0.669 | 0.211 | 6.0 |
  | Biggest gain the stat baseline projects | 0.600 | 0.155 | 4.2 |
  | Most minutes added by ESPN | 0.638 | 0.248 | 7.0 |
  | Biggest gain ESPN projects | 0.656 | 0.268 | 9.0 |
  | **Breakout model** (same players as the ESPN rows) | **0.751** | **0.337** | **9.8** |

  It ordered players better than ESPN's projected gains in each of the four seasons with a genuine ESPN projection (AUC 0.742 vs 0.696, 0.785 vs 0.618, 0.729 vs 0.615, 0.749 vs 0.696). At the very top the two are close: 9.8 against 9.0 breakouts in the top 25, with ESPN ahead in one of the four seasons and level in another. The probabilities mean what they say: players given 20–35% broke out 26% of the time, those given under 5%, 3% (Brier score 0.0875 against 0.0959 for always saying the base rate).
- **During the season.** The chance is a preseason number and doesn't move. Beside it the page shows this season's FP/G against the player's breakout line, and marks him **on pace** once he is past it over 8 or more games.
- **Limits.** Five test seasons is a small sample. The model sees box-score seasons only: no depth charts, coaching changes or trades. It is trained in ESPN default points, so in a league with very different scoring it ranks the right kind of player but the 5 and 20 FP/G lines are in default points.

Retrain with `python -m scripts.train_breakout` (writes `data/model/breakout_model.joblib` and `breakout_metrics.json`).

### 7.2 NBA game predictions

The **NBA games** panel on Overview shows the game predictor's picks. The predictor is a separate program (`game-predictor/`, with [its own README](../game-predictor/README.md)) and has nothing to do with the fantasy projections: it doesn't read them and they don't read it.

- **The model.** For each game: both teams' Elo ratings, season and recent efficiency, rest, home court, and who is available, all as they stood before tip-off. A logistic regression and an XGBoost classifier are averaged for the chance to win; two XGBoost models give the margin and the total, which become the predicted score.
- **How good it is.** Tested season by season on 7,393 games it hadn't seen, it picked the winner 67.0% of the time (log loss 0.6053), against 65.2% for Elo alone and 55.1% for always picking the home team. It has not been compared with betting lines and isn't meant for betting.
- **How it reaches the app.** The desktop app can't run the predictor (it ships without pandas, scikit-learn and XGBoost). A scheduled job (`.github/workflows/game-predictions.yml`) runs `python -m gamepred publish` at 10 a.m. and 2 p.m. Eastern and every hour from 5 to 10 p.m., and publishes one small file; the engine reads it (`app/services/games.py`), keeps only the fields it knows, and serves it at `GET /api/games`.
- **Before tip-off only.** A game is predicted again on each run, with the latest injury report, until it tips off. From then on it keeps the last prediction published before it started, so the "right" or "wrong" beside a finished game is never judged against a prediction that knew the result.
- **Live during the game.** While a game is on, the engine reads ESPN's scoreboard for that day (at most every 20 seconds) and lays the score, period and clock over the published game; the page asks for it every 30 seconds. It also gives a live chance to win: the final margin is taken as the lead now plus the share of the pregame expected margin still to play, give or take 14 points (the backtest's miss, one standard deviation) times the square root of the share of the game left. The pregame expected margin is the one that makes the pregame chance come out, so at tip-off the live chance is the pregame odds and it settles to 0 or 100% at the buzzer. It doesn't know about fouls, possession or who is on the floor. The pregame pick and its right-or-wrong stay as published.
- **Limits.** Players ESPN lists as out are counted out; day-to-day players are counted as playing. A star sitting moves the odds less than it should, because the team's ratings were earned with him. The newest run can be a few hours old in the morning and afternoon, and GitHub often starts scheduled runs late. Live scores need ESPN's scoreboard; when it can't be read, the last score read stays.

## 8. Limitations

- Lineups assume an attentive manager who sets the optimal lineup daily.
- A player's projected game-to-game spread includes his level drifting from week to week, and early in a season his last season's closing games, so it overstates the spread within a week: in the weekly projections, real within-week variance was 0.68 of the projected one in week 1, 0.76 in weeks 2–3 and 0.87 after. His level, meanwhile, moves more than the 10% week swing: about 21% in week 1 and 15% later. The week-level swings were fitted to the team totals, which balance the two.
- The rookie dip (§1.5.2) is measured on three rookie classes, and only 9 rookies played 28+ minutes in their first 5 games. Before his first game every rookie gets the full dip, which projects rookies who go on to big roles low in week 1. Rookies who outplayed a small projection early (22–28 minutes) are still projected about 8% above their next games. The second-year dip is measured on 193 player-seasons, and it costs the season-end pool's second-year players in week 1 (0.88 of what they scored). Second-year players projected under 15 minutes are still projected at 0.86 of their rest of season, and young players' late-season climb (second- and third-year players' minutes ran 1.06–1.20 of their mid-season level in the last fifth of the season, veterans 1.02) isn't modeled. Neither are third-year players: the app keeps two seasons of history, so it can't tell them from veterans.
- The weekly distribution treats player games as independent. In reality there's some correlation, e.g. blowouts and pace.
- Category-league support is complete but less battle-tested than points.
- Accrued category totals for percentage categories are only added when ESPN reports the underlying makes and attempts.
- Simulated player-games are independent apart from each player's own role shock: no shared pace or blowout effects.
- Seeding tiebreaks approximate H2H record with team strength. Seeding by win percentage in leagues with byes is assumed, not confirmed against ESPN.
- When ESPN doesn't give a player's waiver processing date, his claim is assumed to clear after the league's waiver period (48 hours unless the league says otherwise).
- Trade acceptance is a model of the partner's *projected* interest, not of human psychology.

## References

1. Basketball-Reference, "Simple Projection System." https://www.basketball-reference.com/about/projections.html
2. T. Tango, "Marcel the Monkey Forecasting System." https://www.tangotiger.net/archives/stud0346.shtml
3. G. Ke et al. (2017). "LightGBM: A Highly Efficient Gradient Boosting Decision Tree." *NeurIPS*.
4. D. H. Wolpert (1992). "Stacked Generalization." *Neural Networks* 5(2).
5. J. M. Bates & C. W. J. Granger (1969). "The Combination of Forecasts." *Operational Research Quarterly* 20(4).
6. B. Efron & C. Morris (1975). "Data Analysis Using Stein's Estimator and Its Generalizations." *JASA* 70(350).
7. H. W. Kuhn (1955). "The Hungarian Method for the Assignment Problem." *Naval Research Logistics Quarterly* 2; J. Edmonds (1971). "Matroids and the greedy algorithm." *Mathematical Programming* 1.
8. Z. Rosenof (2023). "Static quantification of player value for fantasy basketball." arXiv:2307.02188 (and the follow-up on dynamic valuation, arXiv:2409.09884).
9. S. Lundberg et al. (2020). "From local explanations to global understanding with explainable AI for trees." *Nature Machine Intelligence* 2 (TreeSHAP, used for per-player explanations).
10. J. Kubatko, D. Oliver, K. Pelton & D. Rosenbaum (2007). "A Starting Point for Analyzing Basketball Statistics." *JQAS* 3(3).
