# Hypothesis Registry & Rule Observation Ledger (`lingxing-ads-playbook`)

- **Schema Version**: `v2.2.2` (`2026-12-08`)
- **Governance Policy**: No strategy rule or threshold (`THRESHOLD` / `RULE_NEW` / `RULE_CHANGE` / `DEPRECATED`) may be mutated in production until a rule accumulates **≥ 8 Grade A/B pre-registered mature executed samples** spanning **≥ 2 cycles or ≥ 2 ASINs** with **≥ 70% same-direction agreement** and net DiD effect exceeding control-group noise.
- **Current Gate Status**: All 8 registered strategy hypotheses (`H-01`..`H-08`) and all 27 decision rules remain in **`观察中` / `证据不足`** (Shadow / Observing) state until sufficient Grade A/B pre-registered mature samples accumulate.

---

## 1. Registered Shadow Hypotheses (`H-01` .. `H-08` — All Observing / Shadow, NOT Live)

| ID | Target Rule / Module | Status | Hypothesis & Proposed Future Adjustment | Blocking Gate Reason | Monitoring Metrics & Next Verification Gate |
|---|---|---|---|---|---|
| **H-01** | `R_BID_THROTTLE_TOS` (`analyze_ads_bundle.py`) | `观察中` *(Priority #1)* | Tighten single-step downward bid cap (`-20% → -10%~-12%`) and add auction-clearing floor check against Amazon `amz_bid_low` + `tos_share` + ABA tier to prevent impression-shock collapses after deep single-step cuts. | Insufficient Grade A/B pre-registered mature samples (`< 8`). | Track `Net ΔImp%`, `Net ΔACOS`, `ΔOR`, `L1_ΔUnits`, and `new_eff_bid / amz_bid_low` across mature pre-registered `Throttle_TOS_Bid` actions once `n_AB ≥ 8`. |
| **H-02** | `R_BID_ELEVATE_TRAPPED_TOS` / `R_SHOCK_PROBE_RECOVERY` (`analyze_ads_bundle.py`) | `观察中` | Add pre-probe / pre-elevate strong `IS NOT` nuance check + competitor review/price/traffic-share moat barrier check before raising bids on high-ACOS / zero-conversion keywords. | Insufficient Grade A/B pre-registered mature samples (`< 8`). | Track post-boost 14d `Net ΔACOS`, `Net ΔImp%`, `ΔOR`, and competitor price/review gap on mature pre-registered `Elevate_To_TOS` & `Probe_Bid_Recovery` actions post-`BUGFIX-10`. |
| **H-03** | `R_PLACEMENT_REBALANCE` (`analyze_ads_bundle.py`) | `观察中` | Add explicit 7d real placement (`PP`/`ROS`) profitability guard alongside 30d placement profitability before cutting `PP`/`ROS` multipliers, avoiding short-term order drop on newly improving placements. | Insufficient Grade A/B pre-registered mature samples (`< 8`). | Track `Net ΔCPC%`, `Net ΔACOS`, `Net ΔOrd%` split by `7d_slot_acos <= eval_target_acos` vs `> eval_target_acos` on mature `Placement_*` actions. |
| **H-04** | Execution Timestamp Telemetry (`analyze_ads_bundle.py` + `fetch_ads_bundle.py`) | `观察中` | Capture exact backend execution timestamps for `NEG_*`, `HARVEST_*`, `PAUSE_KW`, and `UNPAUSE_KW`, and cleanly separate manual vs dayparting edits via `ad_operation_log_standard`, `search_terms.st_negatives[]`, and static negative profile APIs. | Requires `≥ 14d` post-deploy telemetry accumulation across active runs. | Track % of executed pause/negative/harvest actions carrying exact execution timestamps (`target ≥ 85%`) and evaluable A/B sample build-up. |
| **H-05** | `PEAK_DAY` vs `STOP_LOSS` Interaction (`v2_policy.py`) | `观察中` *(High Priority)* | Allow P1 bleed-control bid/budget cuts during `PEAK_DAY` specifically when `stage_mode == STOP_LOSS` (or `pre_ad_contrib <= 0`), or expose an explicit `allow_stop_loss_cuts_on_peak` flag, instead of freezing all non-P0 cuts on loss-making SKUs during peak traffic. | Observed across only 1 peak cycle with `0` A/B mature samples; modifies explicit `SKILL.md` §7.9 rule. | Shadow-log suppressed `STOP_LOSS` cuts during subsequent peak events (Prime Day / Deal / BFCM) and measure counterfactual spend & contribution profit delta (`≥ 2` peak cycles or explicit policy sign-off). |
| **H-06** | `CONFOUNDER_DISTORTED` vs `BLEED_UNCONTAINED` Priority (`analyze_ads_bundle.py`) | `观察中` | Prevent minor or stale external confounders from indefinitely masking severe `BLEED_UNCONTAINED` (`TACOS > BE` alongside steep sales drop). | Must first re-observe clean post-`BUGFIX-3`/`13`/`14` confounder frequency across `≥ 2` regular cycles. | Monitor co-occurrence of `CONFOUNDER_DISTORTED` with `effective_eval_tacos > BE` across `≥ 2` clean non-peak cycles. |
| **H-07** | `PROFIT` Stage Gate `best_core_or <= 10` (`v2_policy.py`) | `观察中` | Upgrade single-keyword `best_core_or <= 10` trigger for `PROFIT` mode to top-3 core battlecard keyword median `OR <= 10` (excluding non-ABA long-tail competitor terms) + core-keyword no-collective-slide check. | Insufficient multi-portfolio / multi-cycle samples (`< 2` portfolios / `< 8` A/B samples). | Track `PROFIT` stage transitions vs battlecard OR median, core slide count, and 14d COGS-adjusted real GP across `≥ 2` independent portfolios/cycles. |
| **H-08** | `POST_COOLDOWN` & Continuous Regular-Deal `PEAK_DAY` Spend-Stickiness Guard (`v2_policy.py`) | `证据不足` | Distinguish site-wide mega-peaks (BFCM / Prime Day) from routine continuous ASIN Deals: during `POST_COOLDOWN` or routine Deals where `TACOS > BE` and daily sales drop far outpaces ad-spend decline, allow gentle (`-8%~-10%`) bleed-control bid cuts to stop profitable items flipping negative. | Observed across only 1 partial post-promo cooldown window; `0` A/B mature samples. | Shadow-log suppressed gentle bleed-control cuts across `≥ 2` post-promo cooldown cycles and `≥ 2` profitable portfolios, comparing price-sensitive accrual GP and organic rank trajectory. |

---

## 2. 27-Rule Governance Scope (All `观察中`)

| Rule ID | Category | Linked Hypothesis | Gate Status | Next Verification Condition |
|---|---|---|---|---|
| `R_ARCHIVE_FRAGMENTED_CAMP` | `ARCHIVE_CAMP` | — | `观察中` | ≥8 A/B mature executed archives (`≥2` cycles/ASINs) |
| `R_BID_ANTI_DRIFT_E4_E5` | `BID_DOWN` | — | `观察中` | ≥8 A/B mature v2 E4/E5 actions (`≥2` cycles/ASINs) |
| `R_BID_BOOST_TIER2` | `BID_UP` | — | `观察中` | ≥8 A/B pre-registered mature samples (`≥2` cycles/ASINs) |
| `R_BID_CANNIBAL_THROTTLE` | `BID_DOWN` | — | `观察中` | ≥8 A/B mature executed samples (`≥2` cycles/ASINs) |
| `R_BID_ELEVATE_TRAPPED_TOS` | `BID_UP` | `H-02` | `观察中` | ≥8 A/B mature samples (`≥2` cycles/ASINs) |
| `R_BID_GENERIC_DOWN` | `BID_DOWN` | — | `观察中` | ≥8 A/B mature samples |
| `R_BID_GENERIC_UP` | `BID_UP` | — | `观察中` | ≥8 A/B mature samples |
| `R_BID_LOWER_BLEED` | `BID_DOWN` | — | `观察中` | ≥8 A/B mature samples across `≥2` cycles/ASINs |
| `R_BID_THROTTLE_TOS` | `BID_DOWN` | `H-01` | `观察中` | ≥8 A/B mature pre-registered samples (`≥2` cycles/ASINs) |
| `R_BID_TOS_FLOOR_E3` | `BID_UP` | — | `观察中` | ≥8 A/B mature E3 paired-placement samples |
| `R_BUDGET_HIGH_REFUND` | `BUDGET` | — | `观察中` | ≥8 A/B executed budget actions |
| `R_BUDGET_REALLOC_DOWN` | `BUDGET` | — | `观察中` | ≥8 A/B executed v2 donor budget cuts |
| `R_BUDGET_REALLOC_UP` | `BUDGET` | — | `观察中` | ≥8 A/B executed v2 recipient budget increases |
| `R_DAYPARTING_SCHEDULE` | `DAYPARTING` | — | `观察中` | ≥8 A/B executed schedule template changes |
| `R_HARVEST_ASIN` | `HARVEST_ASIN` | `H-04` | `观察中` | ≥8 A/B timestamped executed ASIN harvests |
| `R_HARVEST_ISOLATE_EXACT` | `HARVEST_KW` | `H-04` | `观察中` | ≥8 A/B timestamped executed isolations |
| `R_HARVEST_TO_EXACT` | `HARVEST_KW` | `H-04` | `观察中` | ≥8 A/B timestamped executed exact harvests |
| `R_NEG_EXACT` | `NEG_EXACT` | `H-04` | `观察中` | ≥8 A/B timestamped clean negatives post-`BUGFIX-1`/`11` |
| `R_NEG_PHRASE_NGRAM` | `NEG_PHRASE` | `H-04` | `观察中` | ≥8 A/B timestamped phrase negatives post-`BUGFIX-11` |
| `R_NEG_TARGET_ASIN` | `NEG_TARGET` | `H-04` | `观察中` | ≥8 A/B timestamped ASIN target negatives |
| `R_PAUSE_KW_MISFIT_BLEED` | `PAUSE_KW` | `H-04` | `观察中` | ≥8 A/B timestamped keyword pauses |
| `R_PLACEMENT_EMERGENCY_E2` | `PLACEMENT` | — | `观察中` | ≥8 A/B mature E2 placement actions |
| `R_PLACEMENT_REBALANCE` | `PLACEMENT` | `H-03` | `观察中` | ≥8 A/B pre-registered mature samples (`≥2` cycles/ASINs) |
| `R_SHOCK_PROBE_RECOVERY` | `SHOCK_RECOVERY` | `H-02` | `观察中` | ≥8 A/B mature samples post-`BUGFIX-4`/`10` |
| `R_STRATEGY_OFF_AMAZON` | `STRATEGY` | — | `观察中` | ≥8 A/B mature executed strategy switches |
| `R_UNNEGATIVE_RESTORE` | `UNNEGATIVE` | — | `观察中` | ≥8 A/B executed `Remove_Negative` restores post-`BUGFIX-1`/`11` |
| `R_UNPAUSE_KW_RECOVERY` | `UNPAUSE_KW` | `H-04` | `观察中` | ≥8 A/B timestamped executed keyword unpauses |

---

## 3. Rules & Governance Policy
- **No Deletions**: Existing report sections, schemas, and rules are never deleted directly; retired rules must be marked `DEPRECATED` with reason, evidence, and replacement for `≥ 2` cycles.
- **Calibration Cadence**: Evaluate only executed, mature actions (post-observation window + full attribution window: SP +7d, SB/SD +14d) with counterfactual DiD controls against pre-registered expectations.
