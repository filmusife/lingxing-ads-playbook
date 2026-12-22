# Changelog (`lingxing-ads-playbook`)

All notable deterministic bugfixes, MCP contract syncs, and calibrated rule changes to the `lingxing-ads-playbook` skill are recorded in this file.

---

## [v2.3.2] — 2026-12-21 (Calibration Loop v3 `APPLY_SAFE` Track A: `BUGFIX-29` Archived Negatives / `N12..N14` / `VAL-11`, `BUGFIX-30` Harvest `max(TOS,ROS)` & Post-Placement Recalibration, `BUGFIX-31` `exp_tacos_max<=0` Fix, `MCP_SYNC-1` 14d Placement & `VAL-12` Stockout Telemetry + Reference Sync)

### Governance, Scope & Compatibility Summary
- **Calibration Run**: `20261221-181756` (Mode `APPLY_SAFE`, Gate `G0=FULL`, `G1=PASS`, `G2=PASS`, `G3=PASS`). Implements **ONLY Track A (`4` deterministic bugfix / MCP-sync items)**; Track B user-gated proposals (`INFRA-1`, `INFRA-2`, `RULE-1` shadow-only) are held for user sign-off (`RULE-2` / `RULE-3` downgraded to `观察中`).
- **Complexity Budget**: **`SKILL.md` net `+0` lines** (`370 -> 370`, version metadata `2.3.1 -> 2.3.2` only); **`rules.json` / `DEFAULT_RULE_CONFIG` new parameters `+0`**; `0` deleted rules; `0` strategy or bulk-threshold mutations.
- **Schema & Compatibility**: 100% backward-compatible with 7-column `bulk_adjustments.tsv`, 13-section `.md` contract, `--legacy-v1` validator mode, and legacy bundles lacking `archived_negatives.json`, `placement_report_14d.json`, `hsa_placement_report_14d.json`, or `stockout_daily_history.json`.

### Track A Upgrades & Bugfixes Implemented
1. **`BUGFIX-29` (`P0 BUGFIX` — User Q2 Archived Negatives, `BUGFIX-19` Recurrence, `N12` + `N13` + `N14` + `VAL-11`) (`scripts/lx_client.py`, `scripts/fetch_ads_bundle.py`, `scripts/analyze_ads_bundle.py`)**:
   - **Evidence**: `12` live zombie `Remove_Negative` rows across `5` portfolios (`48` post-`12-13` emissions), `15/24` pending `Remove_Negative` live-proved `state="archived"`, `70` next-day `entity_memory` resurrections (`N12`), and `11/13` core portfolios hitting LingXing `code=99104` `"请求太频繁"` errors (`N14`).
   - **Fixes**:
     - `lx_client.py`: Updated `_is_rate_limited()` to match `"请求太频繁"`, `"频繁请求"`, `"请一分钟"`, and `code == 99104` / `429` (string/int) with progressive minute-bucket backoff (`_rate_limit_backoff_seconds`).
     - `fetch_ads_bundle.py`: Upgraded all 5 static negative APIs to `VAL-11` `page`/`length=200` pagination, omitted `state` filter (`0` extra calls) to fetch both `"enabled"` and `"archived"` in one call, cleanly split active negatives vs read-only `archived_negatives.json`, prioritized pending `Remove_Negative` terms from `db/entity_memory`, and added polite pacing (`~0.25s`) on the reverse-lookup loop.
     - `analyze_ads_bundle.py`: Fixed `N12` (`sync_and_write_entity_full_context` Step 2a/2c persists `executed`/`last_executed_*`, clears legacy `last_action_*` on resolution, and `_extract_prior_pending_and_executed` guards legacy migration on `not last_inheritance_resolution` and `not last_executed_date`); fixed `N13` (loads `archived_negatives.json` / inline `state="archived"` directly as archive proof, removes broken `event_date_cmp >= p_first_dt` blocker when absent from active snapshot & latest op-log is `ARCHIVED`, cross-checks `_parse_ad_op_logs_negatives` & `extract_active_negatives` against archived truth to stop ghost resurrections like `US-MODEL-D::cold`, and enforces archive verification at top of `§11.7b`); fixed `N14` (`_is_static_neg_non_truncated_for_pending` isolates per-keyword / per-campaign probe errors instead of letting 1 unrelated `99104` poison the entire portfolio).
   - **Pre-Registered Expectation**: Zombie `Remove_Negative` `12 -> 0 (-100%)`; `entity_memory` next-day resurrections `70 -> 0 (-100%)`; `code=99104` error portfolios `11/13 -> 0/13`; `100%` retention of genuine `state="enabled"` self-blockers (`nut grinder`, `molino`). Verify `2026-12-28` (`D+7`).
2. **`BUGFIX-30` (`P1 BUGFIX` — `N15`, User Q1(d) Harvest Start-Bid `max(TOS, ROS)` & Post-Placement Recalibration) (`scripts/analyze_ads_bundle.py`)**:
   - **Evidence**: `analyze_search_terms` executed before `Placement_TOS_PP_ROS` generation and `calc_dynamic_migration_bid` divided only by pre-adjustment `dest_tos`, ignoring both same-cycle planned placement changes (`0%/0%/0% -> 15%/0%/20%`) and `ROS%`.
   - **Fixes**: Updated `calc_dynamic_migration_bid` to accept optional `planned_tos`/`planned_ros` and invert by `1.0 + max(dest_tos, dest_ros) / 100.0` (preserving `bid_floor_kw` & exact 0-byte-diff output on unchanged `ROS <= TOS` campaigns); tracked `camp_new_ros_map` alongside `camp_new_tos_map` and added a deterministic post-placement recalibration pass (`_recalibrate_harvest_bids_for_planned_placements`) updating same-cycle `Harvest_To_Exact`, `Converge_Harvest_To_Exact`, `Probe_Conflict_To_Exact`, and `Unpause_Keyword` start bids against surviving same-cycle placement edits.
   - **Pre-Registered Expectation**: `0%` harvest start-bid multiplier mismatch on campaigns with `ROS% > TOS%` or same-cycle placement edits; `0` diffs on unchanged `ROS <= TOS` campaigns. Verify `2027-01-11` (`D+21`).
3. **`BUGFIX-31` (`P0 BUGFIX` — `N17`, Stage 4 `exp_tacos_max <= 0` False `tacos_goal_met=True`) (`scripts/analyze_ads_bundle.py`)**:
   - **Evidence**: `analyze_ads_bundle.py:L8463` `(exp_tacos_max <= 0) or ...` caused `US-MODEL-L` (`49.12%` vs `0.0%`) and `US-MODEL-M` (`25.62%` vs `0.0%`) to falsely report `tacos_goal_met = True`.
   - **Fixes**: Distinguished missing `expected_tacos_max` (`None`) from explicit zero/non-positive ceiling (`exp_tacos_max <= 0.0` -> `effective_eval_tacos <= 0.0`, returning `False` whenever actual TACOS > `0.0%`).
   - **Pre-Registered Expectation**: `0 / 17` false `tacos_goal_met=True` on `STOP_LOSS` portfolios; `0` bulk-action diffs. Verify `2026-12-28` (`D+7`).
4. **`MCP_SYNC-1` (`P1 DATA_INFRA / MCP_SYNC` — `N16` 14d SP/SB Placement Fetch & Read-Only Observability + `VAL-12` `N18` Stockout Telemetry + Reference Sync) (`scripts/fetch_ads_bundle.py`, `scripts/analyze_ads_bundle.py`, `references/*`)**:
   - **Fixes**: Added optional (`required=False`) `placement_report_14d.json` (SP `14d`), `hsa_placement_report_14d.json` (SB `14d`), and `stockout_daily_history.json` (`VAL-12` `sales_stats_stockout_daily_history`) fetches; ingested optional `placement_report_14d.json` into `c["real_placements_14d"]`, trailing read-only `14d` columns in `real_placement_performance.tsv`, and read-only `14d/7d` diagnostic note in `placement_audit.tsv` (`0` bulk threshold changes); ingested historical `afn_fulfillable_quantity == 0` + optional `stockout_daily_history.json` strictly into read-only `macro_scorecard.json["historical_stockout_telemetry"]` (`HISTORICAL_STOCKOUT_IN_WINDOW`) **explicitly locked OUT of `hard_volume_confounders`** (`0` verdict/guard/bulk diffs); synced `references/mcp_capability_snapshot.json` (SHA-256 `45ac1606...`), `references/tool-params.md`, and `references/hypothesis-registry.md` (with `L31` `RULE-3 -> H-05` typo fixed).
   - **Pre-Registered Expectation**: `100%` of newly fetched portfolios archive `placement_report_14d.json` & `stockout_daily_history.json`; `US-MODEL-G` detects `10/10` historical stockout days in read-only telemetry with `0` bulk/verdict/stage diffs across all 17 portfolios. Verify `2026-12-28` (`D+7`).

### Rollback Method
- Full atomic restore from `<WORKSPACE_DIR>/_calibration/20261221-181756/backup/lingxing-ads-playbook\` (pre-patch composite SHA-256 `c9182769102fda786ef2606a3a503febd8ae88f8e7a451366f7bd0681d3299ab`, full commands in `work/stage7/rollback.md`). All new JSON artifacts (`archived_negatives.json`, `placement_report_14d.json`, `hsa_placement_report_14d.json`, `stockout_daily_history.json`) are strictly additive and safely ignored by `v2.3.1`.

---

## [v2.3.1] — 2026-12-21 (Data-First Protection for Converting Mismatch Search Terms, Level-0 Zero-Exemption Closure, `§11.7b` Zombie-Negation Supersede, `BULK_NEGATE_HEALTHY_CONVERTING_TERM` Hard Gate & HTML Read-Only Watch Drawer)

### Governance, Scope & Compatibility Summary
- **Root Problems Addressed**: Resolved 7 interlocking defects verified on live multi-variant workspaces (`US-MODEL-B`, where `51.4%` of orders in an Auto campaign were sibling-variant `indirect_orders`): (1) zero-sample instant `Negative_Exact` / `P0 Pause_Keyword` on `1–3` click / `1` indirect-order (`$0.70–$2.35`, `1.8%–4.0%` total ACOS) attribute-conflict terms; (2) Branch C-else bypassing `exact_probe_first` & dropping diagnostic context behind hardcoded bleed copy (`0订单`); (3) `LEVEL_0_POLICY` compliance leak allowing `electric grinder for weed` (`2` clicks, `1` direct order) to escape P0 negation; (4) `is_multi_purpose_proven_hero` requiring `clk >= 5` on `2` clicks `2` orders and a silent dead zone for `eff_ord >= 2` direct-converting conflict terms; (5) `§11.7b` unconditionally marking every `LEVEL_1_ATTR_CONFLICT` negation/pause as P0 (bypassing `PEAK_DAY` & live good-data supersede), zombie-replaying rolled-off `0`-click terms, and lacking a `Pause_Keyword` re-evaluation branch; (6) N-gram phrase negatives missing protection for watched direct-converting terms and profitable sibling-variant roots; (7) HTML cockpit `extract_action_metrics` regex dropping `Z单` from `3点击1单`/`1点击1订单`.
- **Schema & Compatibility**: 100% backward-compatible with 7-column `bulk_adjustments.tsv`, 13-section `.md` contract, `--legacy-v1` validator mode, and legacy `rules.json` (+3 optional config keys synced across `v2_policy.DEFAULT_RULE_CONFIG`, `references/product-rules-template.json`, and `references/config-and-contracts.md`: `mismatch_good_data_acos_mult=1.35`, `mismatch_indirect_watch_acos_mult=1.35`, `mismatch_direct_probe_max_acos_mult=1.50`). Non-breaking additive companion TSV: 17-column `conflict_converting_watch.tsv` and `summary.txt` telemetry key `v2_mismatch_data_first_watch`.

### Upgrades & Bugfixes Implemented
1. **Unified Data-First Mismatch Gate & Level-0 Zero-Exemption (`scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`)**:
   - Added `mismatch_good_data_acos_mult` (`1.35`), `mismatch_indirect_watch_acos_mult` (`1.35`), and `mismatch_direct_probe_max_acos_mult` (`1.50`) plus pure helper `evaluate_mismatch_term_data_gate(...)`.
   - **Level 0 (`LEVEL_0_POLICY`)**: top-of-function short-circuit across `infer_search_term_placement`, `audit_keyword_misfits`, `analyze_search_terms`, and `§11.7b` guaranteeing unconditional P0 `Negative_Exact`/`Pause_Keyword` even with `1` direct order or `< 8` clicks.
   - **Non-Level-0 Direct Converting**: healthy (`direct_acos <= target * 1.35` or `spend < conflict_fail_spend`) terms are NEVER negated (`LEVEL_1_ATTR_CONFLICT` ultra-small sample `clicks < conflict_probe_min_clicks` & `orders == 1` → `TAG_WATCH_KEEP_IN_SOURCE`; sample reached `clicks >= conflict_probe_min_clicks` or `orders >= 2` with `direct_acos <= target * 1.50` → `Probe_Conflict_To_Exact` [`PROBED_TO_EXACT`] or `DEFERRED_TO_EXACT_PROBE_WATCH` when capped/blocked/already-in-exact); dropped `clk >= 5` on `is_multi_purpose_proven_hero` so `2` clicks `2` orders qualifies immediately; only proven poor data (`direct_acos > target * 1.8` and `spend >= max($15, 1.5*TCPA)`) negates (`NEGATE_POOR_DATA`, non-P0).
   - **Non-Level-0 Pure-Indirect Converting**: preserves `BULK_HARVEST_PURE_INDIRECT_HALO` (never harvested/probed), never negates below sample (`clicks < conflict_fail_clicks` & `spend < conflict_fail_spend`), logs `WATCH_INDIRECT_VARIANT_HALO`, and negates (`NEGATE_FALSIFIED_HALO`) only once sample is reached AND (`total_acos > target * 1.35` or cross-SKU price mismatch or `spend >= max($15, 1.8*TCPA)`).
   - Exported 17-column read-only `conflict_converting_watch.tsv` (`campaign, query, bucket, compliance_level, clicks, spend, sales, orders, direct_orders, indirect_orders, total_acos, direct_acos, cvr, attribution_status, watch_disposition, target_exact_campaign, reason`) and `summary.txt` `v2_mismatch_data_first_watch` telemetry; protected watched direct-converting terms & profitable sibling roots in `write_ngram_outputs`; upgraded `§11.7b` (`st_live_by_camp_q`, narrowed unconditional P0 strictly to `LEVEL_0_POLICY`, recomputed `inh_is_p0`, added `Pause_Keyword` live re-evaluation, and superseded good-data / below-threshold / rolled-off zombie negatives with refreshed 30d metrics on surviving rows).
2. **Hard Validator Gate `BULK_NEGATE_HEALTHY_CONVERTING_TERM` (`scripts/validate_playbook_report.py`)**:
   - Added `_load_search_term_conversion_index(analysis_dir, rules_path)` reading `search_terms.tsv` (fallback `../search_terms.json`) + `target_acos`/`tcpa`/conflict thresholds from `macro_scorecard.json`/`summary.txt`/`rules.json` (graceful no-op when absent).
   - Enforced `BULK_NEGATE_HEALTHY_CONVERTING_TERM` (when `not legacy_v1`) on non-Level-0, non-Stage-2 (`移词二阶段闭环隔离`) `Negative_Exact` rows: blocks healthy/low-spend direct converting terms, low-sample healthy pure-indirect converting terms, and stale self-contradictory inherited text claiming `1~4点击 1+单` with spend `< fail_spend`, while cleanly exempting Level-0 prohibited terms, Stage-2 soft-handoffs, genuine `0`-order terms, and proven high-spend/high-ACOS falsified bleeders.
   - Forwarded `--watch-tsv` from `--analysis-dir` during `--render-html` when no same-timestamp watch companion exists next to the report.
3. **HTML Cockpit Metric Chip Fix & Read-Only Watch Drawer (`scripts/render_html_report.py`)**:
   - Fixed `extract_action_metrics` regex (`(?<=点击)\s*(\d+)\s*订?单`) so `3点击1单` / `1点击1订单` renders cleanly as `30d $X.XX · Y点Z单` without losing order count.
   - Added optional `conflict_converting_watch.tsv` / `*-conflict-converting-watch-*.tsv` auto-discovery in `discover_companions` (plus `--watch-tsv` CLI flag, graceful when absent).
   - Added non-mutating teal header pill `👁 冲突观察 ×N` and collapsible read-only watch table inside `render_campaign_card` (zero checkboxes, 100% separate from actionable mutation rows) displaying `query`, `clicks / orders / spend / ACOS`, direct/indirect attribution split, Chinese `watch_disposition` badges (`保留原仓观察` / `已转精准观察` / `顺延精准观察` / `间接变体观察`), and `reason`.
4. **Documentation & Schema Sync (`SKILL.md`, `references/config-and-contracts.md`, `references/product-rules-template.json`, `references/analysis-framework.md`, `references/report-template.md`, `README.md`)**:
   - Preserved 100% of existing rules verbatim while bumping version to `2.3.1` and documenting the 3 config keys, `conflict_converting_watch.tsv` contract, `v2_mismatch_data_first_watch` telemetry, `BULK_NEGATE_HEALTHY_CONVERTING_TERM`, and updated Anti-Blind-Trust verification checks.

---

## [v2.3.0] — 2026-12-21 (5-Pillar Field Calibration: Post-Deal Slicing & T-0 Deal Exit, 3-Track Normalized BE & Stage-2 Guard, 7d Placement / Dedicated-Slot & Portfolio-Wide Orphan Gates, Symmetric Down-Only Floor Exception E3b, Entity-First Bid Execution, Post-Change Keyword Window Isolation & Anti-Blind-Trust Self-Audit)

### Governance, Scope & Compatibility Summary
- **Root Problems Addressed**: Resolved 5 major production audit gaps verified across live workspaces: (1) post-promo rolling-window mean distortion, stale T-1 `PEAK_DAY` lock when Deals end on T-0, false `STOP_LOSS` caused by ended promo/MCF costs, and premature Stage-2 `Negative_Exact` when target Exact went dark or source spend was tiny; (2) 30d-only placement edits pushing TOS into 7d bleeding / manually-split / dedicated-ROS campaigns, and single-campaign 1-order survivor bias reviving portfolio-wide bleeding / price-mismatched broad head terms; (3) asymmetric `Up & Down → Down Only` switches lacking base-bid floor protection and locked out by `STRATEGY_STATE > BID`; (4) lazy `CampaignDefaultBid`/`CampaignBaseBid` overrides ineffective on campaigns with independent own-bid targets; (5) 30d legacy-mean keyword over-ACOS cuts misfiring on post-change/restarted or 3d-profitable-scaling keywords while missing 30d-masked 14d/7d deterioration; plus adding a mandatory 5-point Agent Pre-Delivery Anti-Blind-Trust Self-Audit Checklist.
- **Schema & Compatibility**: 100% backward-compatible with 7-column `bulk_adjustments.tsv`, 13-section `.md` contract, `--legacy-v1` validator mode, legacy `rules.json` (+21 optional config keys synced across `v2_policy.DEFAULT_RULE_CONFIG`, `references/product-rules-template.json`, and `references/config-and-contracts.md`), and legacy bundles lacking `*_post_deal.json`, `bid_inherited`, or `avg_price`. Non-breaking additive outputs: `post_deal_analysis.tsv` and trailing `bid_inherited` column on `keywords.tsv` & `targets.tsv`.
- **Documentation Architecture**: Preserved **100%** of all existing `SKILL.md` rules (relaxed 375-line ceiling per user instruction so zero rules are dropped), migrating Appendix A (config parameters) and Appendix B (script contracts & validator codes) 100% verbatim + all `v2.3.0` additions into [references/config-and-contracts.md](references/config-and-contracts.md) with a clear pointer from `SKILL.md`.

### Upgrades & Bugfixes Implemented
1. **#1 + Patch B + Patch A + #2c — Post-Deal Independent Slicing, T-0 Deal Exit, 3-Track Normalized BE & Stage-2 Negation Dual Gate (`fetch_ads_bundle.py`, `run_portfolio_audit.py`, `analyze_ads_bundle.py`, `v2_policy.py`, `validate_playbook_report.py`)**:
   - **T-0 Deal End Detection & CLI**: Added `--deal-end-date YYYY-MM-DD` and `--deal-ended` CLI flags; extended promotion queries to `mkt_today (T-0)`, parsed full `promotionEndTime` + `originStatus` from both `sec_kill_records` and `promotional_listing_records`, and cross-checked live `listing.json` price reversion (`live_price ≥ 1.03 × deal_price`). Any of the 4 exit signals transitions `PEAK_DAY → POST_COOLDOWN` immediately (`eval_acos_multiplier=1.0`, `block_non_p0_neg_and_cuts=False`, retaining `block_shock_recovery=True`), while capping `POST_COOLDOWN` `freeze_expansion` to `post_cooldown_freeze_days` (`5` days).
   - **Post-Deal Independent Slicing**: Non-fatally fetches optional `*_post_deal.json` slices (`campaign_report`/`keywords`/`search_terms`/`targets`/`placement_report` and `order_profit` if `≥3d`) when `1 ≤ post_deal_days ≤ post_deal_analysis_max_days` (`21`), records `sample_maturity` (`EARLY_1_2D | PARTIAL_3_6D | MATURE_7D_PLUS`), splits daily scorecard into `in_deal`/`post_deal`/`pre_deal`/`non_deal` (`post_deal_analysis.tsv`, `macro_scorecard.tsv`, `weekly_trends.tsv` `POST_DEAL_SEGMENT`), anchors `next_7d_expectations` to `post_deal_clean_slice` when `recent_7d` mixes deal days (`post_deal ≥ 3d`), and prefers post-deal `CVR_base` when `post_deal_days ≥ 5` (`clicks ≥ 30, orders ≥ 3`).
   - **Patch B (3-Track Break-Even)**: Extracts explicit & implicit MCF sample costs plus ended promo fees/discounts and normal retail price restoration to compute `normalized_break_even_acos` & `financial_distortion_detected` (`≥ 3.0pp`), rescuing healthy post-promo/MCF-sampled SKUs from false `STOP_LOSS` (`decision_be_basis="normalized_ex_promo_mcf"`, `stop_loss_rescued_by_normalized_be=True`) while keeping 30d accounting loss transparently disclosed in `### 0.3`.
   - **Patch A (Stage-2 `Negative_Exact` Dual Gate)**: Requires source spend `≥ max($5, stage2_neg_source_min_tcpa_mult × TCPA)` (`0.35×`) AND target Exact recent 3d delivery (`not has_zero_recent_traffic`, `imp_3d ≥ 50` or `imp_7d ≥ 100`) & page-1 presence (`sp_rank ≤ 48` or strong 3d proof), re-verified in `§11.7b` (`SUPERSEDED_BY_DATA` on stale exact loss).
2. **#2a & #2b — 7d Placement Context / Dedicated-Slot & Manual-Split Protection + Portfolio-Wide Orphan & Price-Band Gate (`v2_policy.py`, `analyze_ads_bundle.py`, `xydc_client.py`)**:
   - **#2a (`evaluate_campaign_placement_context`)**: Exposed full 14d `manual_op_log_agg` from `run_state_tracking`; fused `real_placements_7d` (`placement_7d_bleed_acos_mult=1.40`), 30d/7d divergence (`tos_30d_stale_diverged`), dedicated `ROS`/`PP` positioning (`dedicated_slot`, removing mechanical 25% cap on profitable/dedicated slots), and 14d manual split/evacuation signals (`is_manual_split`) across `§11.1`, `assess_and_write_placements`, `_recommended_pp_ros`, and `§11.7b`.
   - **#2b (`L15_PORTFOLIO_QUERY_INEFFICIENT` & `L2_BROAD_GENERIC_PRICE_MISMATCH`)**: Added `sp_campaign_count`/`total_campaign_count` in `build_portfolio_query_attribution` and optional `avg_price` parsing in `xydc_client._parse_keyword_info_response`; enforced un-inflated `base_target_acos` (never `PEAK × 1.2`) in `evaluate_harvest_three_layer_gate` with Layer 1.5 portfolio cumulative spend/clicks/direct-orders/ACOS/CVR_adj checks (`orphan_portfolio_sp_acos_mult=1.25`, `orphan_portfolio_all_acos_mult=1.35`), tightened `disc_inefficient` (`orig_orders ≤ 1`), and blocked broad-generic head-term / price-band mismatches (`orphan_broad_price_mismatch_ratio=1.50` / `term_market_price` + zero-API head-term guards) across `audit_active_negatives` Case B/C, Branch D, and `§11.7b`.
3. **#3 — Symmetric 3-Regime `Up & Down → Down Only` Base-Bid Floor & Statutory Exception `E3b` (`v2_policy.py`, `analyze_ads_bundle.py`, `validate_playbook_report.py`, `render_html_report.py`)**:
   - Added `evaluate_strategy_down_only_floor` (`strategy_down_only_safe_cpc_ratio=0.85`, `strategy_down_only_step1_min_cpc_ratio=0.80`) across all strategy-switch sites & `§11.7b`: **Regime A** (direct switch), **Regime B** (switch + paired individual-target **`Compensated_Strategy_Base_Bid_Floor` [例外 E3b]**, `EXEMPT_E3B_STRATEGY_FLOOR` penetrating `STRATEGY_STATE > BID` with Pass 3 orphan deferral, `PURE_USD_ACTIONS`, and HTML amber badge), and **Regime C** (block switch this cycle into `next_cycle_queue.tsv` `STRATEGY_SWITCH_LOW_BASE_BLOCK`, emit Step-1 `Raise_Bid` with multi-step `planned_path`, and suppress non-P0 `Placement_*` & competing `Lower_Bid`).
4. **#4 — Entity-First Bid Execution Eliminating Lazy `CampaignDefaultBid` (`analyze_ads_bundle.py`, `validate_playbook_report.py`)**:
   - Unified entity-first active target resolution via `_collect_active_entities_for_strategy_floor` (`3d→7d→30d` latest `state == "enabled"`, ID-deduplicated split into `independent_ents` vs `inherited_ents`) and expanded bid actions via `_emit_anti_drift_bid_throttles` (E4/E5) plus inline per-entity expansion across locked bleed fallback, shock recovery (per-entity self-block check), and HOLDs (exempting recent healthy profitable keywords on bleed/E4/E5), appended non-breaking trailing `bid_inherited` column (and freshest `3d→7d→30d` state) in `keywords.tsv`/`targets.tsv`, and added `§11.7b` cleanup of legacy `CampaignDefaultBid`/`CampaignBaseBid` pending items.
5. **#5 — Post-Change 14d/7d Keyword Window Isolation, 30d-Masked Deterioration Catch & Fixed 7d Exemption (`v2_policy.py`, `analyze_ads_bundle.py`)**:
   - Wired `kws_14d`/`sts_14d`/`targets_14d` (with `dir_ord_14d`/`dir_sales_14d`/`dir_sales_3d`/`acos_3d`) and full 14d `manual_op_log_events` into `build_entity_regime_change_index` and `select_keyword_eval_window` (`kw_eval_recent_window_priority=True`, `kw_deterioration_acos_mult=1.08`, `kw_deterioration_min_delta_pp=3.0`), decoupling Branch C's 30d-only gate so post-change healthy terms avoid 30d legacy cuts while 30d-masked 14d/7d deterioration enters bid reduction (and break-even bid recalculates on the recent window).
   - Fixed both 7d exemption bugs via `is_3d_bleeding` (`kw_3d_bleed_over_acos_mult=1.35`, distinguishing 3d profitable scaling from 3d 0-order/over-ACOS bleed with direct-only metrics for indirect-halo terms) and `should_exempt_keyword_from_cut` (E-1..E-6 protecting restarted/edited 1-order recovery and 3d profitable volume), synchronized across Branch C, `§11.6` cannibalization throttle, and `write_targets_tsv`.
6. **Validator Hard Gates & Anti-Blind-Trust Documentation (`validate_playbook_report.py`, `SKILL.md`, `references/config-and-contracts.md`, `references/product-rules-template.json`, `references/analysis-framework.md`, `references/report-template.md`, `README.md`)**:
   - Enforced 4 canonical validator codes (non-`--legacy-v1`): `BULK_LAZY_DEFAULT_BID_OVERRIDE`, `BULK_ORPHAN_EXEMPT_ACTION` (covering both E3 & E3b pairing), `REPORT_STALE_PEAK_DAY_ON_ENDED_DEAL`, and `REPORT_MISSING_NORMALIZED_BE`; added the 5-point Agent Pre-Delivery Anti-Blind-Trust Self-Audit Checklist in `SKILL.md` §8/§9.3, `references/analysis-framework.md` §41.3, and `references/report-template.md`.

---

## [v2.2.8] — 2026-12-16 (10-Point Precision Upgrade: Dayparting De-Conflict, Tiered Cooldown, Exact Capacity Gate, Staged Physical Conflict Probe, Full-Chain Indirect Trap, 3-Layer Harvest Gate, Target-Campaign CPC Anchor & Manual Op-Log Cooldown Seeding)

### Governance, Scope & Complexity Summary
- **Root Problems Addressed**: Resolved 10 field-verified strategy conflicts and edge-case bugs across dayparting boost vs. cost-control rules, overly rigid 7-day cooldown & high circuit-breaker thresholds, Day-1 keyword overloading in new exact campaigns, blanket immediate negation of exploration-sourced physical-conflict terms, `OR ≤ 25` core-hero premature negation boundary bug, mixed high-indirect-order traps on active keywords/campaigns, name-hardcoded exact campaign classification, unvetted SBV→SP / low-CVR-cluster / top-5-organic harvest & zombie inheritance, wrong SBV CPC anchoring when unpausing profitable exact keywords, and first-run / between-run manual Seller Central & LingXing edit cooldown blind spots.
- **Schema & Compatibility**: 100% backward-compatible with existing 7-column `bulk_adjustments.tsv`, 13-column `next_cycle_queue.tsv`, 13-section `.md` contract, `--legacy-v1` validator mode, legacy `rules.json` (all 80 config keys in `v2_policy.DEFAULT_RULE_CONFIG` & `references/product-rules-template.json` maintain exact parity and optional defaults), and legacy bundles lacking `xydc_keyword_info.json`, `sp_change_op_logs.json`, or `direct_orders`/`indirect_orders` splits. Non-destructively appended `indirect_share_pct\tattribution_flag` to `keywords.tsv` and added companion `indirect_halo_audit.tsv`.
- **Complexity Budget**: `SKILL.md` strictly maintained within `≤ 375` lines.

### Upgrades & Bugfixes Implemented (Items #1 .. #10)
1. **Item #1 — Dayparting Boost Calibration & Hard-Rule Conflict Removal (`scripts/analyze_ads_bundle.py`, `scripts/v2_policy.py`, `scripts/validate_playbook_report.py`)**:
   - Calibrated `_classify_dayparting_rows` `PEAK_GOLDEN_HOUR` against `eval_target_acos` (`peak_acos_cap = min(eval_target_acos * 1.05, max(12.0, avg_acos * 0.95))`) and capped golden hours to Top `≤ 6` (`daypart_boost_max_hours`).
   - Removed the hardcoded `12:00-23:59 (+15%~+20%)` rule in `reconcile_dayparting_plan`; added `boost_suppressed_reason` suppressing `Dayparting_Boost` under `freeze_expansion`, active 7d/30d ACOS `> 1.05×target`, `refund_lv1`, `DEFEND`, `shrinkage_guard`, `budget_util ≥ 85%`, or `daypart_boost_enabled=false` (retaining `Dayparting_Budget_Pacing` for morning budget pacing); scoped permitted gentle boosts (`+10%~+15%`) strictly to non-locked/non-cooldown high-efficiency SP campaigns.
   - Updated `validate_playbook_report.py` (`_load_dayparting_analysis_truth` + `REPORT_DAYPARTING_BOOST_CONFLICT`, skipped under `--legacy-v1`).
2. **Item #2 — Tiered Lever Cooldown, Off-By-One Fix & Rapid Bleed Circuit-Breaker (`scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`)**:
   - Replaced flat 7d cooldown with tiered `cooldown_days` (`5`, strict `<` boundary): `budget=3d` (`is_campaign_wide_cooldown_field("budget") == False`, eliminating blanket campaign lock on budget edits), `bid=4d`, `placement/strategy=5d`, preserving `min_attribution_hold_days=2`.
   - Lowered bleed CB thresholds (`cb_bleed_7d`: `max($12, 1.8×TCPA)`, `cb_bleed_3d`: `max($12, 2.0×TCPA)`, 7d over-ACOS `1.6×target` & `max($15, 1.5×TCPA)`, CPC spike `≥ +30%`), added low-CPC high-click 0-order and upward-bid misfire fast abort (`≥3d`), unified `live_snap` for ASIN/auto targets, fixed locked-campaign `CIRCUIT_BREAKER_BLEED` dead-end `continue` with tiered stop-bleed fallback, and required 7d health inside `ADJUSTMENT_EFFECTIVE` (`PARTIAL_IMPROVEMENT_STILL_BLEEDING`).
3. **Item #3 — New Exact Campaign Day-1 Keyword Capacity & Budget Structure Gate (`scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`, `scripts/render_html_report.py`)**:
   - Added `estimate_campaign_age_days` and `enforce_harvest_campaign_capacity` (`5` clicks/kw/day budget model, `≤3d` new/virtual cap `min(budget_cap, 3)`, `4~14d` warming cap `min(budget_cap, 5)`, mature `≤5/cycle`, OOB cap `0`), prioritizing `Unpause_Keyword` > proven direct winners > battlecard/OR > `Converge_Harvest_To_Exact` > `Probe_Conflict_To_Exact` and routing overflow to `next_cycle_queue.tsv` (`HARVEST_CAPACITY_CAP`) + batch labels on blindspot opportunities.
4. **Item #4 — 3-Tier Compliance Firewall & Exploration Physical-Conflict Staging (`scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`, `scripts/validate_playbook_report.py`, `scripts/render_html_report.py`)**:
   - Decoupled `LEVEL_0_POLICY` (zero-tolerance prohibited terms unified via `v2_policy.DEFAULT_RESTRICTED_TERMS` + `rules["restricted_terms"]`), `LEVEL_1_HARD_DOMAIN` (cross-category misfits defaulting to strict negate via `strict_domain_conflict_negate=True`), and `LEVEL_1_ATTR_CONFLICT` (attribute conflicts defaulting to `physical_conflict_mode="exact_probe_first"`).
   - Exploration-sourced `LEVEL_1_ATTR_CONFLICT` queries emit `Probe_Conflict_To_Exact` (`HARVEST` lever, pure `$X.XX` USD in `PURE_USD_ACTIONS`, amber `物理冲突精准观察` badge in HTML cockpit) and close the loop into `Pause_Keyword`/`Negative_Exact` inside precision campaigns once `conflict_fail_clicks`/`conflict_fail_spend` or `direct_acos > 1.8×target` is breached; closed the `MULTI_PURPOSE_PROVEN_HERO` exemption loop.
5. **Item #5 — Fix Core-Hero Organic-Rank Premature Negation & Soft-Handoff Boundary Bugs (`scripts/analyze_ads_bundle.py`)**:
   - Fixed the inverted `not has_proven_organic_rank` guard in Branch C-else so `OR ≤ 25` core-hero terms that skip harvest (e.g., lacking dedicated exact campaign) retain small-sample protection instead of falling into premature `Negative_Exact`; blocked Branch B → Branch C-else fallthrough for active exact-covered terms; prevented `Lower_Bid` from auto-escalating to `Negative_Exact`; distinguished real vs. virtual `[需新建精准承接仓]` harvest targets.
6. **Item #6 — Full-Chain High-Indirect-Order Trap Protection (`scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`, `scripts/validate_playbook_report.py`, `scripts/render_html_report.py`)**:
   - Upgraded `classify_attribution_halo` with `indirect_aov` cross-SKU price-band detection and `HIGH_INDIRECT_DOMINATED` (`≥50%` indirect share + poor direct ACOS or price mismatch) vs. `MIXED_INDIRECT_WATCH` (`≥35%` healthy variant watch).
   - Propagated `direct_orders`/`indirect_orders`/`direct_sales`/`indirect_sales`/`direct_acos` across campaigns/keywords/targets; blocked weight boosts (`Elevate_To_TOS`, `Boost_Ascender_TOS`, `Increase_Budget`, TOS raises), recalculated break-even bids by direct conversions, added `[间接出单陷阱]` tags + 3-step advice + `indirect_halo_audit.tsv` + `keywords.tsv` trailing columns, and extended `BULK_HARVEST_PURE_INDIRECT_HALO` to upward bid actions.
7. **Item #7 — Authoritative `≥80%` Structural SP Exact Campaign Classification (`scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`)**:
   - Added `is_non_sp_campaign`, `classify_sp_exact_campaign`, and `build_exact_campaign_index` (`exact_campaign_min_ratio=0.80` on enabled keywords, hard-excluding non-SP/Auto/Product-Target, with paused/empty-new-campaign fallback only when `enabled_kw_count == 0`), replacing name-hardcoded checks across all 6 call sites (`find_exact_harvest_campaign`, `exact_only_camps`/`c_is_exact_camp`, §11.1 `is_exact`, `write_cannibalization_tsv`, `is_dedicated_hero_campaign`, §11.45 silo exemption).
8. **Item #8 — 3-Layer Harvest Gate, Optional Weekly-Cached Market CVR & `§11.7b` Zombie Cure (`scripts/xydc_client.py`, `scripts/fetch_ads_bundle.py`, `scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`, `scripts/validate_playbook_report.py`)**:
   - Added credit-capped `xydc_client.fetch_keyword_market_info` (`get_keyword_info`, `≤12` keywords, 1 Credit/kw, never touching 500-credit category generator) with 7d weekly caching in `fetch_ads_bundle.py` (`xydc_keyword_info.json` + `db/xydc_keyword_info_cache.json`, 100% non-fatal).
   - Added `build_theme_cluster_efficiency_map` & `evaluate_harvest_three_layer_gate` enforcing L1 (SB/SBV/SD→SP cross-type gate requiring SP direct proof + `BULK_CROSS_TYPE_SBV_HARVEST` validator gate), L2 (theme-cluster SP efficiency + optional `market_cvr` economic gate with graceful degradation), and L3 (`OR ≤ 5` + `organic_share ≥ 65%` non-sliding already-covered guard); purged covered top-5 terms from `xydc_blindspot_opportunities.tsv` and re-validated inherited harvests in `§11.7b` with `harvest_pending_ttl_days=14` explicit `SUPERSEDED_BY_DATA` expiration.
9. **Item #9 — Target-Campaign Profitable CPC Priority in `calc_dynamic_migration_bid` (`scripts/analyze_ads_bundle.py`)**:
   - Unified `entry_t` and `entry_k` schemas (`clicks`, `acos`, `cpc_30d`, `direct_orders`, `indirect_orders`), matched paused exact keywords across all enabled SP exact campaigns in Branch D, prioritized target-campaign own profitable CPC (`prior_orders ≥ 2` & `prior_acos ≤ 1.15×target`, or `≥5` & `≤1.25×target`, mandatory over SBV CPC, rejecting pure/high indirect traps, with `eff_floor` & low-sample stale-CPC protection), and recalibrated stale inherited `Unpause_Keyword` bids in `§11.7b`.
10. **Item #10 — Manual Change Operation Log Cooldown Seeding & Real Timestamp Calibration (`scripts/fetch_ads_bundle.py`, `scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`, `references/product-rules-template.json`)**:
    - Added non-fatal, schema-strict paginated fetcher `_fetch_change_op_logs_paginated` / `fetch_sp_change_op_logs` in `fetch_ads_bundle.py` (`ad_operation_log_standard`, `operate_object=["keyword", "product_target", "auto_target", "campaign", "ad_group"]`, 14d lookback, `max_pages=10`, strict `portfolio_id` or `<=50` `campaign_id` chunking + whitelist, client-side filtering of negative-only & OOB alert noise `在预算内`/`超预算`), saving `sp_change_op_logs.json` and `meta.json["sp_change_op_logs_meta"]` without touching `sp_negative_op_logs.json`.
    - Added 3 optional config keys (`op_log_cooldown_enabled=True`, `op_log_lookback_days=14`, `op_log_ignore_dayparting_auto=True`; 80/80 parity with `product-rules-template.json`) and pure parsers `is_automated_dayparting_or_rule_op_log`, `parse_op_log_change_events`, `aggregate_manual_op_log_events` in `v2_policy.py` (excluding automated LingXing dayparting/rule engines while preserving explicit `timing_base_value` edits and Seller Central manual logs; collapsing multi-edit chains with marketplace `local_time` PST timestamps).
    - Wired first-run empty-`prev_snap` cooldown seeding, non-first-run real timestamp calibration, `is_apply_time` bid anti-false-lock, repeat-run zero-duplicate ledger idempotency, post-snapshot drift warning (`≥ $0.02`), and `v2_op_log_manual_cooldowns` summary telemetry in `analyze_ads_bundle.py` while keeping tiered 3d/4d/5d cooldown (budget non-locking) and 4+2 bleed CB overrides intact.

---

## [v2.2.7] — 2026-12-15 (Brand-Halo / Pure-Indirect Attribution Firewall & Cross-Category Harvest Guard)

### Governance, Scope & Complexity Summary
- **Root Problem Addressed**: Eliminated multi-category same-store **brand-halo / pure-indirect attribution traps** where a listing (e.g., a milk frother) harvested cross-category sibling-store terms (e.g., `nut milk maker` or `<brand> nut milk maker`) into `SP-EXACT-PROVE` despite `direct_orders = 0, indirect_orders >= 1` in SP and cross-SKU AOV deviation in SBV, or misclassified valid negatives as `TRUE_ORPHAN_NEGATIVE` and zombie-inherited them across cycles.
- **Schema & Compatibility**: 100% backward-compatible with existing 7-column `bulk_adjustments.tsv`, legacy search-term bundles lacking `direct_orders`/`indirect_orders` keys, 13-section `.md` contract, and `product-rules-template.json` (`0` new `rules.json` parameters). Appended non-breaking trailing columns `direct_ord\tindirect_ord\tattribution_flag` to `search_terms.tsv` and `direct_orders\tindirect_orders` to `active_negatives_audit.tsv`.
- **Complexity Budget**: `SKILL.md` kept strictly within `≤ 375` lines (`372` lines, `+1` net line).

### Deterministic Bugfixes Implemented (`BUGFIX-24` .. `BUGFIX-28`)
1. **`BUGFIX-24` [HIGH] — Portfolio-Wide Direct vs. Indirect & SB/SBV Cross-SKU Halo Classifier (`scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`)**:
   - Added `resolve_own_price_band`, `_is_non_sp_row`, `build_portfolio_query_attribution`, and `classify_attribution_halo` in `v2_policy.py`.
   - Deterministically flags SP rows with `direct_orders == 0 and indirect_orders > 0` as `PURE_INDIRECT_SP_HALO`, and flags SB/SBV rows (where Amazon omits direct/indirect split) lacking SP direct conversion as `SB_CROSS_SKU_HALO_SUSPECT` when contradicted by SP pure-indirect/`≥10` zero-direct clicks, multi-ASIN shared SB campaigns, or unit-AOV deviation outside THIS ASIN's price band (while safely allowing clean 2x–4x multi-unit purchases of self).
   - Wired across `analyze_search_terms` (Branch A `Harvest_ASIN`, Branch C-else, Branch D `Harvest_To_Exact`/`Unpause_Keyword`), `infer_search_term_placement`, `audit_keyword_misfits` (revoking `orders >= 1` misfit exemption on pure indirect SP keywords), `Converge_Harvest_To_Exact`, `write_rank_synergy_tsv` (excluding negated / pure-indirect / halo terms from `xydc_blindspot_opportunities.tsv`), `v2_policy.build_core_keyword_battlecard`, and `resolve_entity_action_conflicts` final veto.
2. **`BUGFIX-25` [HIGH] — Prevent Pure-Indirect Negatives from Being Misclassified as `TRUE_ORPHAN_NEGATIVE` (`scripts/analyze_ads_bundle.py`)**:
   - Upgraded `extract_active_negatives` to aggregate `direct_orders`, `indirect_orders`, `direct_sales`, `indirect_sales`, `ad_units`, and `is_non_sp`.
   - Upgraded `audit_active_negatives` (Case B `paused_other` & Case C orphan check) to emit `SAFE_INDIRECT_HALO_NEGATIVE` (`Keep_Negated` / `Keep_Paused`) whenever `classify_attribution_halo` blocks positive harvest, and required direct-conversion + anti-extreme-bleed checks before emitting `TRUE_ORPHAN_NEGATIVE` → `Harvest_To_Exact`.
3. **`BUGFIX-26` [HIGH] — Complete `§11.7b` Inheritance Re-Validation for `Harvest_*` / `Unpause_Keyword` (`scripts/analyze_ads_bundle.py`)**:
   - Added explicit `elif p_act in ("Harvest_To_Exact", "Converge_Harvest_To_Exact", "Harvest_ASIN", "Unpause_Keyword"):` re-validation in `§11.7b` so historical pending harvests backed only by pure-indirect/SBV halo, cross-category/competitor buckets, already-covered exact campaigns, or expired 0-direct-order windows cleanly self-heal to `SUPERSEDED_BY_DATA` instead of zombie-inheriting indefinitely.
   - Updated `§11.7b` `Negative_Exact` conversion check to require real effective direct orders so pure-indirect orders no longer cancel valid inherited negatives.
4. **`BUGFIX-27` [MED-HIGH] — Fix Cross-Category Classification & Category-Leaking Protected N-Gram Tokens (`scripts/analyze_ads_bundle.py`)**:
   - Moved `is_not_patterns` ahead of own-`brand` matching in `classify_query` so multi-category brand queries (`<brand> nut milk maker`) never bypass `is_not` exclusions; hardened `len(common) >= 2` token overlap to require at least 1 non-generic domain token (or full title subset); added empirically verified title-gated distinct cross-appliance conflict patterns (incl. `nut/soy/almond/oat/plant milk maker|machine`) to `GLOBAL_HARD_DOMAIN_CONFLICT_PATS`.
   - Scoped grinder-specific protected N-gram tokens (`nut`, `nuts`, `grind`, `grinder`, `coffee`, `bean`, `spice`, `herb`, `seed`, `grain`, etc.) strictly to grinder/mill listings so non-grinder products can properly detect and `Negative_Phrase` cross-category bleeding roots like `nut milk`; enabled `eff_ord == 0` (0 direct orders across `≥ 3` queries, `≥ $15` spend) N-gram bleed detection and aligned `ALL_NON_EXACT` active broad/phrase keyword protection with the validator.
5. **`BUGFIX-28` [HIGH] — Hard Validator Gate `BULK_HARVEST_PURE_INDIRECT_HALO` (`scripts/validate_playbook_report.py`)**:
   - Added `_load_pure_indirect_halo_terms` (reading `search_terms.tsv` or fallback `search_terms.json`, cross-referenced with `keywords.tsv` direct orders) and enforced `BULK_HARVEST_PURE_INDIRECT_HALO` on `Harvest_To_Exact` / `Converge_Harvest_To_Exact` / `Harvest_ASIN` / `Unpause_Keyword` in `validate_bulk_tsv` (skipped under `--legacy-v1`).

---

## [v2.2.6] — 2026-12-14 (Single-Source-of-Truth Dayparting Reconciliation & Consistency Gate)

### Root Cause & Motivation
- Eliminated dayparting contradictions between Section `1.3` (24h empirical data, e.g. `00:00-01:59` bleeding), `dayparting_analysis.tsv`, `bulk_adjustments.tsv`, and legacy bound LingXing dayparting template names (e.g. writing "维持原模板 `00:00-05:59`" even when `02:00-05:59` had already recovered).
- 100% backward-compatible with existing 7-column `bulk_adjustments.tsv`, 9-column `dayparting_analysis.tsv`, 13-section `.md` contract, `v2_policy.py`, and `product-rules-template.json` (`0` new `rules.json` parameters).

### Fixes & Integrations Implemented
1. **Single-Source-of-Truth Dayparting Reconciler (`scripts/analyze_ads_bundle.py`)**:
   - Added `_format_hour_ranges`, `_is_item_dayparting_active`, `_collect_active_dayparting_templates` (covering campaign, ad-group-inherited `is_ad_group_apply_time` / `ad_group_applied_templates`, and direct keyword/target bindings), `_classify_dayparting_rows`, and `reconcile_dayparting_plan` so `dayparting_analysis.tsv`, `bulk_adjustments.tsv`, `daily_records`, and `summary.txt` are generated from ONE reconciled plan.
   - **Closed `:59` Hour Windows**: Replaced ambiguous start-only lists (`[00:00, 01:00]`) with explicit closed minute ranges (`[00:00-01:59]`) across `bulk_adjustments.tsv` and `summary.txt` (`dayparting_peak_windows` / `dayparting_bleeding_windows`).
   - **Target-ACOS & TCPA-Calibrated Bleeding Detection**: Calibrated `BLEEDING_OFFPEAK_HOUR` classification with settled `eval_target_acos` and `TCPA` so low-ACOS portfolios accurately detect genuine bleeding hours without sweeping recovered transition hours (`02:00-05:59`).
   - **Zero Internal Contradictions**: Unified magnitudes (`+15% ~ +20%` peak boost, `+0% ~ +5%` morning budget pacing under `>=80%` utilization, `-25% ~ -30%` / shrinkage `-15% ~ -20%` throttle), propagated the 60-order sample gate / `freeze_expansion` / `PEAK_DAY` pause into `dayparting_analysis.tsv`, eliminated dropped `12:00-14:59` / `22:00-23:59` peaks under `>=80%` utilization, and embedded explicit bound-template reconciliation instructions (forbidding unverified "维持原模板") directly into `Dayparting_*` rows.
2. **Hard Dayparting Consistency Gate (`scripts/validate_playbook_report.py`)**:
   - Added `validate_dayparting_consistency` with 6 deterministic checks: `BULK_DAYPARTING_OVERLAP_CONFLICT`, `BULK_DAYPARTING_GATE_VIOLATION`, `BULK_DAYPARTING_VS_ANALYSIS_MISMATCH`, `REPORT_MISSING_DAYPARTING_WINDOW`, `REPORT_UNVERIFIED_LEGACY_TEMPLATE_KEEP`, and `REPORT_DAYPARTING_THROTTLE_CONFLICT`.
3. **HTML Cockpit & Documentation Sync (`scripts/render_html_report.py`, `SKILL.md`, `references/analysis-framework.md`, `references/report-template.md`, `README.md`)**:
   - Enhanced HTML cockpit `SCHEDULE` action rendering to display clean `分时基准 100% → ...` diffs and bound-template audit badges without truncation.
   - Removed hardcoded `00:00-05:00` / `16:00-21:00` / `+15%~+25%` contradictions from `references/analysis-framework.md` §19, added §19.4 template reconciliation iron law, and aligned `SKILL.md` §7.5/§9.3 and `references/report-template.md` §1.3/§11.

---

## [v2.2.5] — 2026-12-13 (HTML Cockpit UX Fixes & Validator Auto-Render Integration)

### Fixes & Integrations Implemented
1. **Zero-Overflow「核心数据微标」Column (`references/report-template.html`, `scripts/render_html_report.py`)**:
   - Refined `.act-table` / `.metrics-cell` / `.metric-row` CSS wrapping and condensed verbose metric placeholders into concise badges with full hover tooltips (`0 px` horizontal overflow).
2. **Default Full-Screen Fluid Width + Sticky Topbar Width Toggle (`references/report-template.html`, `scripts/render_html_report.py`)**:
   - Switched default page width to `data-width="full"` with a persisted `↔ 全屏宽` / `▣ 居中宽` toggle.
3. **Validator Auto-Render Integration (`scripts/validate_playbook_report.py`, `SKILL.md`, `agents/openai.yaml`)**:
   - Added opt-in `--render-html` and `--html-output` flags to `validate_playbook_report.py` (default behavior without `--render-html` remains 100% read-only; auto-renders companion `.html` on `[PASS]`).

---

## [v2.2.4] — 2026-12-13 (Offline Single-File HTML Cockpit Template & Renderer)

### Additions Implemented
1. **Design Spec & Showcase (`references/report-template.html`)**: Zero-CDN offline interactive cockpit spec with fast/full view mode toggle, Section 5 activity cards, diff boxes, offline Mermaid flowcharts, and print styles.
2. **Offline Single-File Auto-Renderer (`scripts/render_html_report.py`)**: Pure Python stdlib renderer fusing `.md` report + `bulk-adjustments.tsv` + `action-plan-details.tsv` + `macro-scorecard.json` with 100% 13-section & bulk-row coverage, interactive filtering, 1-click copy, and `localStorage` execution progress tracking.

---

## [v2.2.3] — 2026-12-13 (Deterministic Bugfixes & MCP Capability Baseline Sync)

### Deterministic Bugfixes Implemented (`BUGFIX-19` .. `BUGFIX-23`)
1. **`BUGFIX-19` — Complete `§11.7b` `Remove_Negative` Confirmation & Cancellation Closure (`scripts/analyze_ads_bundle.py`)**: Added chronological op-log negative removal replay (`_parse_ad_op_logs_removed_negatives`) and non-truncated static-negative confirmation (`_is_static_neg_non_truncated_for_pending`) so archived negatives close cleanly without false cancellation under `PARTIAL_TRUNCATED`.
2. **`BUGFIX-20` — Eliminate False Broad `negativeExact` P0 Self-Blocking Alerts (`scripts/analyze_ads_bundle.py`)**: Scoped `negativeExact` self-blocking checks strictly to same-scope enabled `exact` keywords (`negativePhrase` continues blocking any match type) and classified normal Broad/Exact funnel isolation as `BROAD_EXACT_ISOLATION`.
3. **`BUGFIX-21` — Paginated, Noise-Filtered & Campaign-Scoped `ad_operation_log_standard` (`scripts/fetch_ads_bundle.py`)**: Switched to `operate_object=["negative_keyword", "negative_target"]`, paginated `page=1..10` with ID deduplication and client-side noise filtering, and enforced `campaign_id` scoping when `portfolio_id` is empty.
4. **`BUGFIX-22` — Own & Same-Portfolio Variant ASIN Guard for `Negative_Target` (`scripts/analyze_ads_bundle.py`)**: Prevented own/parent/same-portfolio variant ASINs from being emitted in `Negative_Target` or `Harvest_ASIN` across generation, conflict resolution, and `§11.7b` inheritance replay.
5. **`BUGFIX-23` — Weighted Window Organic CVR (`avg_nature_cvr_pct`) in `macro_scorecard` (`scripts/analyze_ads_bundle.py`)**: Replaced unweighted single-day averages with window-weighted `sum(valid_org_units) / eff_valid_org_sessions * 100` clamped to `[0%, 100%]`.
6. **Non-Breaking MCP Capability Sync**: Promoted `references/mcp_capability_snapshot.json` and synced `references/tool-params.md` to verified live schemas.

---

## [v2.2.2] — 2026-12-08 (E4/E5 Anti-Starvation & Low-Exposure Guard)

### Root Cause & Motivation
- Checking legacy 30d spend via `OR` allowed Exception E4 (`Anti_Drift_Base_Bid_Throttle`, `-15%` linked base-bid cut) to stack on top of a TOS reduction even when a campaign's recent 7d delivery had already contracted to low exposure, recent 7d non-TOS (PP/ROS) bleed was negligible, or recent 3d/7d ACOS had already recovered—creating avoidable double-cut impression starvation risk.

### Changes Implemented
1. **New Pure Gate Functions (`scripts/v2_policy.py`)**:
   - Added `evaluate_anti_drift_throttle_gate(camp, eval_target_acos, tcpa, cfg, mode="E4"|"E5")`:
     - **E4 (Auto/Broad TOS-cut anti-drift)** requires all 4 gates: (1) sufficient recent 7d volume (`imp_7d >= e4_min_imp_7d` [1000], `clk_7d >= e4_min_clicks_7d` [15], `spend_7d >= max(e4_min_spend_7d [10.0], 1.5×TCPA)`); (2) no steep impression contraction (`delta_imp_pct > e4_max_imp_drop_pct` [-50.0%]); (3) not already recovering/converting cleanly in 7d (`ord_7d >= 1 and acos_7d <= target × 1.15`) or 3d (`ord_3d >= 1 and acos_3d <= target × 1.25`); (4) when 7d placement data exists, either high active 7d spend (`>= max($20, 3.0×TCPA)`) or active PP/ROS bleed (`>= max($5, 1.0×TCPA)` with 0 orders or over-target ACOS).
     - **E5 (OFF AMAZON ≥ 50% anti-drift)** requires active recent overall delivery (`imp_7d >= 300`, `spend_7d >= max($8, 1.0×TCPA)`, `delta_imp_pct > -70%`) and active 7d OFF AMAZON bleed (`off_7d_spend >= max($3, 0.5×TCPA)` when 7d placement data exists); otherwise only switches strategy to `Minimize Off-Amazon` without cutting base bid.
   - Added `is_campaign_near_dark(camp, tcpa)`: pauses non-emergency auto/broad placement cuts when a campaign is already nearly silent (`imp_7d < 200`, `clk_7d < 3`, `spend_7d < max($2, 0.5×TCPA)`).
   - Added optional Appendix A rule overrides (`e4_min_imp_7d`, `e4_min_clicks_7d`, `e4_min_spend_7d`, `e4_max_imp_drop_pct`) to `DEFAULT_RULE_CONFIG` and `resolve_rule_config` (100% backward compatible).
2. **Engine & Inheritance Integration (`scripts/analyze_ads_bundle.py`)**:
   - Wired `evaluate_anti_drift_throttle_gate` and `is_campaign_near_dark` across Auto E4, Broad E4, OFF AMAZON E5, and historical recommendation inheritance (`§11.7b`), appending transparent `（防静音保护：...）` notes to paired `Placement_TOS_PP_ROS` / `Update_Bidding_Strategy` reasons when E4/E5 is blocked.
3. **Documentation Sync**:
   - Updated `SKILL.md` (`v2.2.2`, §5.1 E4/E5 & Appendix A), `references/analysis-framework.md` (§22.2), and `references/product-rules-template.json`.

---

## [v2.2.1] — 2026-12-08 (Static Negatives Read-API Sync)

### Governance & Strategy Gate Summary
- **Strategy / Threshold Changes (`THRESHOLD` / `RULE_*`)**: **`0`** modifications (pure upstream read-API sync + static-negative scope/parsing adaptation; zero edits to `v2_policy.py` thresholds, bid steps, mode priorities, 13-section report structure, or 7-column `bulk_adjustments.tsv`).
- **Zero Deletions (Deprecate Only)**: Legacy removed upstream APIs (`ad_sp_negative_target_list`, `ad_hsa_negative_keywords`, `ad_hsa_negative_targets`) remain explicitly documented as `DEPRECATED` with replacement mappings in `references/tool-params.md`.

### New Static Negative Read APIs Integrated (5 Endpoints)
1. **Adaptive Live-Schema Probing (`scripts/fetch_ads_bundle.py`, `scripts/lx_client.py`)**:
   - Added `_probe_tool_schema` + `_build_strict_schema_params` + `_call_negative_list_adaptive`: probes `lx.search(tool_id)` at most once per fetch session, caches declared `properties`/`required`/`types`, strictly filters outgoing keys (`additionalProperties: false`, **0 HTTP 422**), and auto-unlocks full pagination (`page`/`length`) and `campaign_id`/`portfolio_id` filters whenever upstream schemas expand.
   - Added `"recordsFiltered"` / `"recordsTotal"` support to `lx_client._declared_total()`.
2. **`ad_sp_negative_keyword_profile_list` → `sp_negative_keywords.json`**:
   - Current schema (`profile_id` required; `negative_level`/`match_type`/`state`/`keyword`/`accurate` optional; default unpaginated page + `recordsFiltered`).
   - Uses campaign-level pull (`negative_level=["campaign"], state="enabled"`) + prioritized targeted reverse-lookup (`≤ 40` deduplicated enabled keyword probes prioritizing 0-imp/low-imp & core exact/phrase/broad terms with reserved `negativePhrase` truncation-split slots) using `accurate="1"` plus deterministic singular/plural & hyphen close-variant probes (`widget holders`, `widget-holder`); merges with `search_terms.json` (`st_negatives[]`/`kw_negatives[]`) by `keyword_id`.
3. **`ad_sp_negative_target_profile_list` → `sp_negative_targets.json`**:
   - Queries per active SP `campaign_id=[cid]` (`state="enabled"`, plus `negative_level=["campaign"]` supplement when truncated); deduplicates by `target_id` and merges with `search_terms.json`.
4. **`ad_sb_negative_keyword_profile_list` & `ad_sb_negative_target_profile_list` → `hsa_negative_keywords.json` & `hsa_negative_targets.json`**:
   - Queries real local/shared SB & SBV `(campaign_id=[cid], ad_group_id=[ag_id])` pairs (with required `accurate="0"` for keywords and automatic `ad_campaign_group_report(sponsored_type=["sb","sbv","hsa"])` discovery for shared SB campaigns missing local `ad_group_id`), splitting truncated SB keyword queries by `negativePhrase`/`negativeExact`.
5. **`ad_sd_negative_target_profile_list` → `sd_negative_targets.json`**:
   - Queries real local/shared SD campaigns passing **single-string `campaign_id`** (never a list), deduplicated by `target_id`.
6. **Honest Truncation Telemetry & Campaign vs Ad-Group Scope Semantics (`scripts/analyze_ads_bundle.py`)**:
   - Persists per-tool `recordsFiltered`, `fetched_raw_rows`, `returned_rows`, `truncated`, `schema_has_pagination`, and `schema_has_campaign_filter` in `meta.json["static_negatives_meta"]` and `static_negatives_meta.json`.
   - Upgraded `extract_active_negatives` to merge all 5 static negative JSON files (`sp_negative_*`, `hsa_negative_*`, `sd_negative_targets.json`), `search_terms.json`, and active operation logs (replaying chronological state so archived/deleted negatives are excluded) while preserving real `keyword_id`/`target_id`/`negative_level`/`created_at`/`source`.
   - Unified campaign-level (`negative_level="活动层级"` / `"campaign"`, `ad_group_id="0"`) vs ad-group-level (`"组层级"` / `"ad_group"`) scope checks across `audit_active_negatives`, `assess_and_write_placements`, shock/recovery suppression (`Probe_Bid_Recovery`), inheritance guards, and search-term deduplication.
   - Added `evaluate_static_negatives_coverage` distinguishing `COMPLETE`, `PARTIAL_TRUNCATED`, and `DATA_MISSING`.

---

## [v2.2.0] — 2026-12-05 (Upstream API Contract Sync & Data-Integrity Fixes)

### Governance & Strategy Gate Summary
- **Strategy / Threshold Changes (`THRESHOLD` / `RULE_*`)**: **`0`** live modifications under strict calibration governance (`≥ 8` Grade A/B pre-registered mature executed samples required across `≥ 2` cycles or `≥ 2` ASINs). `STOP_LOSS > CLEARANCE` trigger priority remains untouched (`CE-08` only adds a non-destructive observability alert); rating telemetry (`stars`/`ratings`) is observational only.
- **Shadow Hypotheses Updated**: Refreshed `H-01`..`H-07`, added **`H-08`** (`证据不足`), and expanded the governance framework to **27 rules** in [`references/hypothesis-registry.md`](references/hypothesis-registry.md).
- **Zero Deletions**: 13-section report structure, 7-column `bulk_adjustments.tsv` schema, `rules.json` Appendix A defaults, and all existing decision rules are preserved 100% intact; removed upstream APIs are retained as `DEPRECATED` with explicit replacements in `references/tool-params.md`.

### Upstream API Contract & Field Sync (`MCP-1` .. `MCP-4`)

1. **`MCP-1` [P0 HIGH] — Replace Removed SB Placement / Static-Negative / HSA / SD Calls**:
   - **Fix** (`scripts/fetch_ads_bundle.py`, `scripts/analyze_ads_bundle.py`):
     - Switched SB/SBV 7d placements to official **`get_sb_campaign_placement_report`** (single `YYYY-MM-DD - YYYY-MM-DD` range call; parses `spends`/`bn_*`/`vtr`/`dpv` with legacy aliases; fixed `_detect_ad_format` handling `st == "sbv"`).
     - Stopped blind calls to deprecated `ad_sp_negative_target_list`, `ad_hsa_campaigns`, `ad_sd_product_ads`, and `ad_hsa_negative_*` (marked `DEPRECATED`); replaced SD ASIN enrichment with `ad_campaign_product_report(sponsored_type=["sd"])` and HSA ASIN enrichment with `ad_campaign_report.creative_asins`.
     - Derived structured SP active negatives directly from `search_terms.json` `st_negatives[]`/`kw_negatives[]` (`negative_id`, `match_type`, `ng_level`), supplemented by safe-degrading read-only `ad_operation_log_standard(search_type="negative_target")`.

2. **`MCP-2` [P1 HIGH] — `bn_*` NTB & Brand/Video Telemetry Mapping**:
   - **Root Cause**: Upstream reports return NTB fields under `bn_orders`/`bn_orders_percentage`/`bn_sales`/`bn_sales_percentage`/`bn_cvr`/`branded_search`/`dpv`/`video_5second_views`/`vtr`/`vctr`, while legacy parsing only checked `ntb_orders`/`new_to_brand_orders`, falsely reporting `DATA_MISSING: NTB`.
   - **Fix** (`scripts/analyze_ads_bundle.py`, `scripts/v2_policy.py`): Prioritize `bn_*` fields (preserving `0` as valid rather than `None`) with full backward compatibility for `ntb_*`/`new_to_brand_*`.

3. **`MCP-3` [P1 MED-HIGH] — `lx_client.extract_api_error()` `code="1"` Success Whitelist & 4th Entrypoint**:
   - **Fix** (`scripts/lx_client.py`): Whitelisted `code="1"` (`msg="操作成功"` / `success=true`) while continuing to reject `success=false` and error codes (`code=102`); added `offset`/`limit` to `help()` and exposed `approval_status(approval_ref)`.

4. **`MCP-4` [P1 MED] — Parameter Schema Fixes, Zero-Cost Field Parsing & Credit Guardrails**:
   - **Fix** (`scripts/fetch_ads_bundle.py`, `scripts/xydc_client.py`, `scripts/analyze_ads_bundle.py`, `references/tool-params.md`, `references/mcp-connection.md`, `SKILL.md`):
     - Removed unsupported `sku` from `ad_campaign_keyword_report`; enforced `asin`/`msku` either-or required logic and `≤31d` span clamp on `advertising_ad_analyze_keyword`; clarified `sales_detail_prime_discount` coupon semantics (`coupon_records`) and added safe-degrading `sales_promotional_listing_detail`; aligned `get_sb_campaign_placement_report` (`profile_id` str + `sort_field`/`sort_type`) and `ad_operation_log_standard` (`log_type`/`report_date`/`profile_id` str/`page`/`order`) strictly to live `additionalProperties=False` schemas.
     - Added zero-cost parsing of `stars`/`ratings`/`strikethrough`/`subscribe` (`rating_summary`, observational only), `trafficRatio`/`searchTermZh`/`searchTermDiffState`/`sbv`/`ac`/`oor`/`sor` (`page_size ≤ 10000`, `sort_field="traffic"`, `\ufffc` strip on ingest), BSR 10-country guard (`US/CA/MX/BR/UK/DE/FR/IT/ES/JP`), `creation_date`/`off_amazon_settings`/`placement_home`/`cost_type`/`PLACEMENT_AMAZON_BUSINESS → B2B`, and FBA `out_stock_date_list`/`low_inventory_level_fee_applied`/`estimated_excess_quantity`.
     - Documented deprecated upstream tools, `get_sp_campaign_placement_report` strict `profile_id` str rule, and the **500-credit redline** (forbid `generate_category_insight_resource` in daily automated runs; prefer 5-credit `search_market_insight_categories` + weekly-cached `get_keyword_aba_trends`).

### Deterministic Bugfixes Implemented (`BUGFIX-10` .. `BUGFIX-18`)

1. **`BUGFIX-10` [P0 HIGH] — Multi-Ad-Group Entity Key Overwrite Prevention (`scripts/analyze_ads_bundle.py`)**:
   - Bind cross-window rows by `keyword_id`/`target_id` first, enforce strict `_entity_priority_score` (`state=='enabled' > spends > impressions`) across `_snapshot_keywords`, `_snapshot_targets`, `sync_and_write_entity_full_context`, and `assemble_and_write_adjustments`, preventing paused duplicate ad-group rows from overwriting active enabled bids.
2. **`BUGFIX-11` [P0 HIGH] — `Negative_Phrase` Self-Blocking Active Broad/Phrase Keywords (`scripts/analyze_ads_bundle.py`)**:
   - Detect phrase negatives from `st_negatives[]`/`neg_status`, run `v2p.is_phrase_negative_blocking_kw` against enabled keywords in scope, never exempt phrase self-blocking via `enabled_other`, and emit P0 `Remove_Negative` (`match_type="negativePhrase"`, `is_p0=True`, carrying `negative_id`).
3. **`BUGFIX-12` [P0 HIGH] — Eliminate False `[例外 E1]` Tags on Routine Negatives (`scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`)**:
   - Strip `[例外 E1...]` prefix before keyword checking and default to `return False` in `is_p0_compliance_negative_item`; persist and forward explicit `is_p0` through `entity_memory` and `§11.7b` inheritance.
4. **`BUGFIX-13` [P0 HIGH] — Negative `true_all_in_break_even_tacos` Must Not Fall Back to `marginal_be` (`scripts/analyze_ads_bundle.py`)**:
   - Preserve real `be_anchor <= 0` when `true_all_in_break_even_tacos <= 0` (never fall back to optimistic `marginal_break_even_acos`), preventing false `MET_EXPECTATION` and inflated `expected_tacos_max` under `STOP_LOSS`.
5. **`BUGFIX-14` [P1 HIGH] — Block False `PROFIT_OPTIMIZATION_ON_TRACK` on `STOP_LOSS` / Worsening TACOS (`scripts/analyze_ads_bundle.py`)**:
   - Gate `is_profit_opt_on_track` strictly on `stage_mode != "STOP_LOSS"`, `be_anchor > 0`, `tacos_delta_pp <= 0`, and `effective_eval_tacos <= max(target_tacos*1.30, be_anchor*1.05)`.
6. **`BUGFIX-15` [P1 HIGH] — Synchronous `nature_cvr`/`adv_rate` Recomputation, Buy Box Backfill & Trailing 0-Session Lag Telemetry (`scripts/analyze_ads_bundle.py`)**:
   - Recompute `adv_rate` and `nature_cvr` whenever negative `nature_order_items` is recovered via direct orders; backfill `buy_box_percentage` from valid daily performance rows; track `sessions_valid_days`, `sessions_zero_lag_days`, and `sessions_lag_detected` in `macro_scorecard`.
7. **`BUGFIX-16` [P1 HIGH] — Prevent Next-Day Archiving of Verified `timing_base_value` Edits (`scripts/analyze_ads_bundle.py`)**:
   - Tag dayparted bid diffs with `bid_basis="timing_base_value"` and exempt verified `timing_base_value` non-bouncing edits from retroactive `DAYPARTING_SNAPSHOT_DRIFT_ARCHIVED`.
8. **`BUGFIX-17` [P1 MED-HIGH] — Zero Silent Inheritance Evaporation (`scripts/analyze_ads_bundle.py`)**:
   - Blocked self-ASIN `Harvest_ASIN` across generation, conflict resolution, and `§11.7b`; synchronized conflict-dropped inherited items back into `recommendation_inheritance.tsv` as `SUPERSEDED_BY_DATA` (`OVERRIDDEN_BY_CONFLICT`); persisted `mt=="schedule"` in `entity_memory`; added `_canonicalize_auto_target_key` and scoped `Negative_Phrase` persistence cleanly.
9. **`BUGFIX-18` [P1 MED] — Price-Sensitive Accrual GP, Dedup, Data-Anchored Memory, Goal Card & Non-Destructive Alert**:
   - Upgraded daily contribution profit to price-sensitive accrual formula `S*(1 - var_rate) - U*fix_u - A` (`profit_basis="price_sensitive_accrual_contribution_profit"`, with safe fallback when breakdown is absent).
   - Added `dedup_entity_rows` in `fetch_ads_bundle.py` deduplicating paginated entities by ID; anchored `entity_memory.updated_at` to `gen_date_str`; prevented dual `expectations.json` files on key migration; stripped `\ufffc` and deduplicated `xydc_ranks` & `core_keyword_battlecard.tsv`.
   - Added `gp_target`, `rendered_goal_card_00`, and `validate_goal_card_00` in `validate_playbook_report.py` (backward-compatible `[WARN]` by default, `[FAIL]` with `--strict-goal-card`).
   - Added non-destructive `clearance_stop_loss_overlap_alert` / `clearance_stop_loss_overlap_note` in `v2_policy.py` / `summary.txt` when `STOP_LOSS` overlaps `>180d` high-aging clearance criteria (without altering `STOP_LOSS > CLEARANCE` trigger priority).

---

## [v2.1.0] — 2026-12-01

### Governance & Strategy Gate Summary
- **Strategy / Threshold Changes (`THRESHOLD` / `RULE_*`)**: **`0`** live modifications. Under strict calibration governance (requiring `≥ 8` Grade A/B pre-registered mature executed samples across `≥ 2` cycles or `≥ 2` ASINs with `≥ 70%` directional consistency), no existing threshold or mode rule was altered in production.
- **Shadow Hypotheses Registered**: Added [`references/hypothesis-registry.md`](references/hypothesis-registry.md) tracking `H-01`..`H-07` in `观察中` (Shadow / Observing) state alongside the 26-rule governance framework.
- **Zero Deletions**: 13-section report structure, 7-column `bulk_adjustments.tsv` schema, `rules.json` Appendix A defaults, and all existing decision rules are preserved 100% intact.

### Deterministic Bugfixes Implemented (`BUGFIX-1` .. `BUGFIX-9`)

1. **`BUGFIX-1` [P0 CRITICAL] — Singular/Plural & Punctuation Close-Variant `Negative_Exact` / `Negative_Phrase` Self-Blocking Protection**:
   - **Root Cause**: Amazon Ads Exact Match and Negative Exact Match normalize singular/plural inflections and punctuation/hyphen variants into the same match group. Adding `Negative_Exact` on a plural or hyphenated search term (e.g., `widget holders` or `widget-holder`) inside a campaign targeting `widget holder [exact]` blocks the active exact keyword to zero impressions.
   - **Fix**:
     - Added shared morphological close-variant engine in `scripts/v2_policy.py` (`singularize_token`, `normalize_close_variant`, `is_exact_close_variant_collision`, `is_phrase_negative_blocking_kw`).
     - Added structural exact-only campaign detection + canonical close-variant guards across all 6 `scripts/analyze_ads_bundle.py` paths: Branch B (`Stage-2`), Branch C, Branch C-else (including `match_type == exact` guard), N-gram (`_compute_protected_ngram_tokens` + `write_ngram_outputs` protecting active non-exact keywords & plural product title stems), §11.7b inheritance (`SUPERSEDED_BY_DATA` + search-term order check), and `resolve_entity_action_conflicts`.
     - Upgraded `audit_active_negatives` to detect live same-campaign self-blocking negatives (`SELF_BLOCKING_NEGATIVE`) and emit P0 `Remove_Negative`.
     - Added hard validator gate `BULK_NEGATIVE_BLOCKS_ACTIVE_KEYWORD` in `scripts/validate_playbook_report.py` (auto-reads `keywords.tsv` from `--analysis-dir` or `--keywords-tsv`).
     - Documented Amazon Exact / Negative Exact singular/plural & punctuation equivalence explicitly in `SKILL.md` (§7.7, §9.3) and `references/analysis-framework.md` (§11.1, §11.4, §37).

2. **`BUGFIX-2` [P0 CRITICAL] — Calibrated Real Contribution Profit in `macro_scorecard` (`scripts/analyze_ads_bundle.py`)**:
   - **Root Cause**: `evaluate_macro_scorecard` read unadjusted `predict_gross_profit` from daily product performance instead of real COGS- and fee-adjusted contribution margin, systematically overstating daily profit, skewing Goal Card profit targets, and triggering false `PROFIT_OPTIMIZATION_ON_TRACK` exemptions.
   - **Fix**: Calibrate daily profit using COGS-adjusted `order_profit.json` pre-ad contribution margin (`day_sales * (true_all_in_break_even_tacos / 100) - day_ad_spend`), falling back to daily `gross_profit` before `predict_gross_profit`, while preserving raw `daily_raw_predict_gross_profit` and `profit_basis` for audit transparency.

3. **`BUGFIX-3` [P0 HIGH] — Marketplace-Local Timezone `T-1` Cutoff (`scripts/v2_policy.py`, `scripts/fetch_ads_bundle.py`, `scripts/analyze_ads_bundle.py`)**:
   - **Root Cause**: Computing `T-1` from host local clock (e.g., UTC+8) caused morning runs to include incomplete marketplace-local current-day slices (e.g., US Pacific Time) and shifted deal end dates into false `DEAL_POST_COOLDOWN` triggers.
   - **Fix**: Implemented zero-dependency DST-aware `marketplace_today_date` / `marketplace_yesterday_date` (`America/Los_Angeles` for US/CA/MX, `Europe/London` for UK, `Europe/Berlin` for EU, `Asia/Tokyo` for JP) in `v2_policy.py`; wired into `fetch_ads_bundle.py` (`report_window`, `get_multi_windows`, `meta.json`), `evaluate_macro_scorecard` (drops incomplete marketplace today), and `load_deal_info` (clamps `ref_dt` to completed marketplace `T-1`).

4. **`BUGFIX-4` [P1 HIGH] — `CIRCUIT_BREAKER_SHOCK` `ord_3d == 0` & Self-Blocked Negative Guard (`scripts/analyze_ads_bundle.py`)**:
   - **Root Cause**: `assess_and_write_placements` omitted the `ord_3d == 0` requirement specified in `SKILL.md` §7.8, flagging converting campaigns as shocks; self-blocked keywords also triggered futile `Probe_Bid_Recovery` bid hikes.
   - **Fix**: Enforce `ord_3d == 0` in `assess_and_write_placements`; detect `SELF_BLOCKED_BY_NEGATIVE` before `CIRCUIT_BREAKER_SHOCK` and suppress `Probe_Bid_Recovery` across `assess_and_write_placements`, `load_and_sync_ledger`, and `assemble_and_write_adjustments`.

5. **`BUGFIX-5` [P1 HIGH] — Cross-Ad-Type (`SP` vs `SB/SBV/SD`) Isolation (`scripts/analyze_ads_bundle.py`)**:
   - **Root Cause**: 14-day attribution `SB/SBV/SD` campaigns could enter 7-day `SP` placement audits and receive cross-type `SP` `Negative_Exact` recommendations.
   - **Fix**: Added `_is_non_sp_campaign`; isolated `SB/SBV/SD` campaigns (`BRAND_DISPLAY_14D_SEPARATE`) from SP 7d/3d placement gates and restricted Branch B / SP search-term negatives strictly to `SP → SP` (plus §11.7b cancellation for inherited non-SP negatives).

6. **`BUGFIX-6` [P1 MED-HIGH] — `pct_time_in_budget = -1.0` Sentinel Sanitization (`scripts/analyze_ads_bundle.py`, `scripts/v2_policy.py`)**:
   - **Root Cause**: Upstream API `-1.0` N/A sentinel values leaked into OOB badges and budget-depletion predicates.
   - **Fix**: Normalize `tib < 0` to `100.0` (N/A) on ingestion and guard OOB predicates (`0.0 <= tib < 90.0` / `<= 50.0`) in both `analyze_ads_bundle.py` and `v2_policy.py`.

7. **`BUGFIX-7` [P1 HIGH] — Ledger, Dayparting Drift & Inheritance Integrity (`scripts/analyze_ads_bundle.py`)**:
   - **Root Cause**: False `EXECUTED_IN_COOLDOWN` matches on dayparting drift / opposite direction / mismatched fields; `DAYPARTING_SNAPSHOT_DRIFT_ARCHIVED` discarding manual edits on non-dayparted entities; retroactive v2 `verify_date` backfill onto older ledger rows; `match_type` dropped on 3-part `entity_key` parsing; and silent `continue` drops on inherited pending recommendations.
   - **Fix**: Enforced non-drift + field/direction matching in `_extract_prior_pending_and_executed`; restricted `DAYPARTING_SNAPSHOT_DRIFT_ARCHIVED` to dayparted entities or exact same-day bounces; gated ledger metadata backfill on `first_recommended_date <= change_date`; parsed `parts[1]` on 3-part keys in `_parse_ledger_entity_triple`; emitted explicit `SUPERSEDED_BY_DATA` audit rows instead of silent drops.

8. **`BUGFIX-8` [P1 MED] — `E1` P0 Scoping, `PEAK_DAY` `eval_target_acos` & `STOP_LOSS` Threshold Alignment (`scripts/v2_policy.py`, `scripts/analyze_ads_bundle.py`)**:
   - **Root Cause**: Routine negatives were blanket-tagged as `E1` P0 compliance actions; Branch B/C-else missed `eval_target_acos` (`×1.20`) and `block_non_p0_cuts` during `PEAK_DAY`; `v2_policy` triggered `STOP_LOSS` at an undocumented `9.41%` cliff and falsely raised `zero_ad_loss_cb` when pre-ad contribution was positive.
   - **Fix**: Scoped `E1` strictly to P0 compliance/misfit/self-block actions (`is_p0_compliance_negative_item` / `ROUTINE_NEGATIVE`); aligned Branch B/C-else to `eval_target_acos` and `block_non_p0_cuts`; aligned `STOP_LOSS` strictly to `BE < 8.0%` (matching `SKILL.md` §1.1) and gated `zero_ad_loss_cb` strictly on `pre_ad_contrib <= 0`.

9. **`BUGFIX-9` [P2 MED] — Continuous Organic Orders, `omni_shop_summary` COGS, Timestamp/Expectation History & Hygiene (`scripts/analyze_ads_bundle.py`, `scripts/lx_client.py`, `scripts/fetch_ads_bundle.py`)**:
   - Eliminated discontinuous `nature_order_items < 0` step jump by switching cleanly to uniform `max(0, vol - ad_direct_order_quantity)` when negative halo days appear.
   - Applied per-row COGS anomaly adjustment consistently inside `omni_shop_summary`.
   - Anchored default analysis/snapshot/`daily_records` timestamps to `meta.fetched_at` and added append-indexed `history` (keyed by `generated_date` / `verify_date_7d`) in `db/expectations/` so daily runs preserve 7d/14d reconciliation baselines.
   - Fixed `%`-string scaling order (`_ratio_or_pct_to_pct`), `refund_amount_rate is not None`, dead summary key `quarantined_self_title_patterns`, `$0.00` `Anti_Double_Damping_Hold` guard, invisible Unicode (`\ufffc`) stripping, and explicit non-secret API error diagnostics (`lx_client.extract_api_error`).
