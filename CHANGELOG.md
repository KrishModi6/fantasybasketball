# Changelog

## Unreleased (v7.5 review)

SPS sources with no recent player history are labeled as league-rate priors. Preseason baselines exclude target and future league seasons; historical targets through 2024-25 require an earlier pool instead of the later fallback.

Regression coverage was added for projection provenance and trade edge cases. The methodology now describes the priors, and the README comparison uses current vendor pricing wording.

This is an unreleased review, not a published v7.5. Existing backtest figures have not been independently reproduced in this review. Earlier release notes are available in GitHub Releases.

The in-season recency replay uses final ensemble weights and in-season prior strengths fit using evaluation outcomes. Its published comparisons are exploratory until weights and calibrations are rebuilt as-of each season and the replay is rerun. The script now warns about this limitation; the leakage itself remains to be fixed.

The trade shortlist now relaxes diversity caps in stages to use spare simulation budget while preferring varied packages. This improves search coverage, not a guarantee of trade quality or acceptance.

Selected desktop readiness, game-predictor and web auth fixes were ported from the prior branch with regression tests.