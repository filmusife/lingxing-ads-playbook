# Changelog (`lingxing-ads-playbook`)

All notable deterministic bugfixes and calibrated rule changes to the `lingxing-ads-playbook` skill are recorded in this file.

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
