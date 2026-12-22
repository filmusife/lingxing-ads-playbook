# 可配置参数与脚本实现契约（`lingxing-ads-playbook` `v2.3.1`）

> 本文件承接自 `SKILL.md` 原附录 A 与附录 B，100% 无损保留全部历史参数与底层契约，并完整收录 `v2.3.0` 新增 21 项与 `v2.3.1` 新增 3 项可选配置键、CLI 标志、`conflict_converting_watch.tsv` 契约与校验器硬门禁码。

---

## 附录 A：可配置参数（`rules.json` / `product_rules.json` 可覆盖，见 [references/product-rules-template.json](product-rules-template.json)）

所有参数均为可选；未填写时自动回退至 `scripts/v2_policy.py` 中 `DEFAULT_RULE_CONFIG` 默认值，100% 向下兼容旧版 `product_rules.json`。

### A.1 基础阶段、财务、底价、冷却、分时与移词参数（v2.0 ~ v2.2.8 完整保留）

| 参数键名 | 默认值 | 说明 |
|---|---|---|
| `mode` | `AUTO` | `AUTO/LAUNCH/GROWTH/PROFIT/DEFEND/STOP_LOSS/CLEARANCE`（可加 `+PEAK`） |
| `peak_mode` | `AUTO` | `AUTO / ON / OFF` |
| `clearance` | `false` | 显式声明进入 `CLEARANCE` 清仓模式 |
| `launch_acos_multiplier` / `launch_weeks` / `launch_budget_cap` | `1.30` / `6` / `null` | `LAUNCH` 投资倍数、周期（周）与累计投资美元上限 |
| `growth_acos_coef` | `0.85` | `GROWTH` 保本系数（受 `BE × 0.85` 护栏约束） |
| `profit_acos_coef` / `profit_acos_min` / `profit_acos_max` | `0.68` / `12.0` / `35.0` | `PROFIT` 成熟收割系数与夹紧区间 |
| `target_net_margin` | `10.0` | 目标净利率（%），用于推导 `PROFIT` 目标 TACOS |
| `refund_lv1` / `refund_lv2` | `12.0` / `15.0` | 退款率一级警戒 / 二级制冷阈值（%） |
| `restricted_terms` | `[]`（叠加内置列表） | 类目自定义 Level 0 违禁词列表 |
| `bid_floor_kw` / `bid_floor_kw_fragile` | `0.25` / `0.30` | 关键词普通 / 脆弱高退款硬底价（USD） |
| `bid_floor_asin` / `bid_floor_asin_fragile` | `0.36` / `0.42` | ASIN 商品投放普通 / 脆弱高退款硬底价（USD） |
| `cvr_prior_k` | `20.0` | 贝叶斯平滑先验点击强度 `k` |
| `fail_test_clicks_factor` / `fail_test_clicks_min` / `fail_test_clicks_legacy_floor` | `3.0` / `15` / `25` | 0 单失败测试点击门槛缩放系数与保护下限 |
| `change_budget_share` / `change_budget_share_fragile` | `0.35` / `0.20` | 单期全局变更预算占在跑日均花费上限 |
| `cooldown_days` / `cooldown_days_bid` / `cooldown_days_budget` / `cooldown_days_placement` / `min_attribution_hold_days` | `5` / `4` / `3` / `5` / `2` | 分级冷却天数（`budget` 不锁整组）与最短归因缓冲天数；熔断系数 `cb_bleed_*`（`1.8×/2.0×/1.6×/$12/$15/30%/3d`）及操作日志冷却 `op_log_cooldown_enabled=true` / `op_log_lookback_days=14` / `op_log_ignore_dayparting_auto=true` 均可选覆盖 |
| `daypart_min_orders_30d` / `daypart_boost_enabled` / `daypart_boost_max_hours` / `daypart_boost_max_budget_util` / `daypart_boost_pct_min..max` | `60` / `AUTO` / `6` / `0.85` / `10..15` | 分时样本门槛、加码抑制开关、尖峰上限、预算利用率上限与温和加码区间 |
| `harvest_min_clicks_per_kw_day` / `harvest_new_camp_days..max_kws` / `harvest_warming_camp_days..max_kws` / `harvest_max_new_per_cycle` | `5` / `3..3` / `14..5` / `5` | 精准仓新仓/预热/成熟容量上限与按预算点击核验参数（`exact_campaign_min_ratio=0.80`） |
| `physical_conflict_mode` / `strict_domain_conflict_negate` / `conflict_probe_min_clicks` / `conflict_fail_clicks` / `conflict_fail_spend_*` | `exact_probe_first` / `true` / `3` / `12` / `1.2×/$10` | Level 1 属性冲突探索仓先精准观察与证伪闭环阈值；`indirect_trap_share_pct=50` / `indirect_watch_share_pct=35` 间接单分层 |
| `theme_clusters` / `theme_market_cvr` / `harvest_top_organic_rank_cap` / `harvest_top_organic_share_pct` / `harvest_pending_ttl_days` | `{}` / `{}` / `5` / `65.0` / `14` | 移词三层校验词群映射、可选市场 CVR、前 5 自然占位保护与 `§11.7b` 未执行扩量 TTL |
| `organic_flywheel_*` / `organic_fragile_*` / `low_stock_buffer_days` / `lead_time_days` | `5%/75%/45/1500` · `1%/90%/15` · `14/null` | 底盘分级与低库存缓冲（设 `lead_time_days` 时取 `max(buffer, lead_time+7)`） |
| `e4_min_imp_7d` / `e4_min_clicks_7d` / `e4_min_spend_7d` / `e4_max_imp_drop_pct` | `1000` / `15` / `10.0` / `-50.0` | `v2.2.2` E4 自动/广泛防漂移联动降基础竞价的防静音体量与曝光回落门槛 |

### A.2 `v2.3.0` 新增可配置参数（21 项，全部可选向后兼容）

| 参数键名 | 默认值 | 所属模块 | 说明 |
|---|---|---|---|
| `use_normalized_be_for_stage` | `true` | #1 补丁 B（常态保本） | 30d 全口径保本因已结束促销或 MCF 测评失真 `< 8%` 时，允许用常态保本 `normalized_break_even_acos` 挽救误判 `STOP_LOSS` |
| `normal_retail_price` | `null` | #1 补丁 B（常态保本） | 可选显式指定本品常态零售价（USD）；未填时按「促后日均价（`≥2d`）→ 实时 `listing.json` 挂牌价 → 30d 均价」自动解析 |
| `normalized_be_min_gap_pp` | `3.0` | #1 补丁 B（常态保本） | 常态保本与 30d 历史全口径保本差值达到此阈值（百分点）时，置位 `financial_distortion_detected=True` 并强制三轨披露 |
| `stage2_neg_source_min_tcpa_mult` | `0.35` | #1 补丁 A（二阶段否定） | 二阶段源仓隔离 `Negative_Exact` 源仓最低花费系数（`max($5.0, mult × TCPA)`），覆盖 0 单/高 ACOS/高 CPC 竞蚀全部分支 |
| `stage2_neg_exact_min_imp_3d` | `50` | #1 补丁 A（二阶段否定） | 二阶段源仓隔离要求目标精准词近 3d 最低曝光（存在 `kws_3d` 时生效，缺 3d 时回退 `imp_7d ≥ 100`），防精准已断流时误否源仓 |
| `stage2_neg_exact_max_sp_rank` | `48` | #1 补丁 A（二阶段否定） | 二阶段源仓隔离要求目标精准词广告位处于首页内（`sp_rank ≤ 48`；无 `sp_rank` 时需更强 3d 曝光/点击/TOS 份额证明） |
| `deal_end_date` | `null` | #1 & #2c（大促切片/T-0） | 可选显式指定 Deal 结束日期（`YYYY-MM-DD`），优先于自动探测；命令行 `--deal-end-date` / `--deal-ended` 可直接覆盖 |
| `deal_ending_today_exit_peak` | `true` | #2c（T-0 退出大促） | 当 `promotionEndTime` 落在站点当日 `mkt_today (T-0)` 时，提前退出 `PEAK_DAY` 切入 `POST_COOLDOWN`，防止最后一天继续放宽预算 |
| `post_cooldown_freeze_days` | `5` | #1 & #2c（大促后冷却） | `POST_COOLDOWN` 触发 `freeze_expansion` 冻结扩量的前段天数上限（默认 5 天），避免大促结束 6~14 天纯净平销期仍被长期锁死 |
| `post_deal_analysis_max_days` | `21` | #1（大促后独立切片） | 大促结束后自动拉取可选 `*_post_deal.json` 独立切片的最大回溯天数窗口（`1 ≤ post_deal_days ≤ 21`） |
| `placement_7d_bleed_acos_mult` | `1.40` | #2a（展位 7d 上下文） | 7d 展位报表（TOS/PP/ROS）有单失血及 30d/7d 剪刀差判定的 ACOS 倍数红线（`acos_7d > eval_target_acos × 1.40`） |
| `orphan_portfolio_sp_acos_mult` | `1.25` | #2b（孤儿词全组合校验） | Layer 1.5 全组合跨活动 SP 累计真实 ACOS 拦截倍数（基于未膨胀 `base_target_acos`，严禁套用 `PEAK × 1.2`） |
| `orphan_portfolio_all_acos_mult` | `1.35` | #2b（孤儿词全组合校验） | Layer 1.5 全组合全渠道（SP+SB+SBV）累计真实 ACOS 拦截倍数（基于未膨胀 `base_target_acos`） |
| `orphan_broad_price_mismatch_ratio` | `1.50` | #2b（大泛词价格带错配） | `L2_BROAD_GENERIC_PRICE_MISMATCH` 显式价格带错配倍数（本品售价 `≥ 市场均价 × 1.50` 且低 CVR / 超 ACOS / 仅 ≤1 单时拦截收割/复活） |
| `term_market_price` | `{}` | #2b（大泛词价格带错配） | 可选词级市场均价覆盖字典（`{"milk frother": 14.99}`），补充或覆盖西柚 `get_keyword_info` 返回的 `avg_price` |
| `strategy_down_only_safe_cpc_ratio` | `0.85` | #3（切仅降低托底 E3b） | `提高和降低 → 仅降低` 切换后，各承接实体 `down_only_ceil` 的安全底线比例（`ref_cpc × 0.85`） |
| `strategy_down_only_step1_min_cpc_ratio` | `0.80` | #3（切仅降低托底 E3b） | 判定 Regime B（1 步 E3b 可补齐）vs Regime C（极端低基价阻断切换）的单步提价后最低可达 CPC 比例（`ref_cpc × 0.80`） |
| `kw_eval_recent_window_priority` | `true` | #5（改后切分与近期优先） | 启用改后主窗口优先与 14d/7d 近期权重评估器，解耦 Branch C 纯 30d 门禁以剥离改前旧账并捕捉 30d 均值掩盖的近期恶化 |
| `kw_deterioration_acos_mult` | `1.08` | #5（近期恶化漂移捕捉） | 30d 达标但近 14d 与近 7d 持续恶化漂移的 ACOS 触发倍数（`acos_14d` 与 `acos_7d` 均 `> target × 1.08`） |
| `kw_deterioration_min_delta_pp` | `3.0` | #5（近期恶化漂移捕捉） | 持续恶化漂移较前段 `prior_16d = 30d - 14d` 的最低 ACOS 恶化增幅（百分点，`≥ +3.0pp`） |
| `kw_3d_bleed_over_acos_mult` | `1.35` | #5（3d 失血 vs 盈利放量） | `is_3d_bleeding` 判定近 3d 高花费且有单但严重超标的 ACOS 倍数（`acos_3d_eff > target × 1.35`），避免把 3d 盈利放量误判为失血 |

### A.2b `v2.3.1` 新增可配置参数（3 项，全部可选向后兼容）

| 参数键名 | 默认值 | 所属模块 | 说明 |
|---|---|---|---|
| `mismatch_good_data_acos_mult` | `1.35` | 带单冲突数据优先门禁 | 非 Level 0 冲突搜索词/投放词直接转化健康 ACOS 上限倍数（`direct_acos ≤ eval_target_acos × 1.35` 或 `spend < conflict_fail_spend` 时严禁直接否定，同步用于校验器 `BULK_NEGATE_HEALTHY_CONVERTING_TERM`） |
| `mismatch_indirect_watch_acos_mult` | `1.35` | 纯间接冲突观察门禁 | 非 Level 0 冲突词命中 `PURE_INDIRECT_SP_HALO`/`SB_CROSS_SKU_HALO_SUSPECT` 时的综合 ACOS 观察上限倍数（低样本且 `total_acos ≤ eval_target_acos × 1.35` 统一入 `conflict_converting_watch.tsv` 观察，既不秒否也不收割） |
| `mismatch_direct_probe_max_acos_mult` | `1.50` | 属性冲突精准观察门禁 | `LEVEL_1_ATTR_CONFLICT`（`exact_probe_first`）直接带单词达样本门槛（`clicks ≥ conflict_probe_min_clicks` 或 `orders ≥ 2`）时进入 `Probe_Conflict_To_Exact` 精准观察测试的最高直接 ACOS 倍数 |

### A.3 CLI 覆盖参数（`run_portfolio_audit.py` / `fetch_ads_bundle.py` / `analyze_ads_bundle.py`）

- `--mode AUTO|LAUNCH|GROWTH|PROFIT|DEFEND|STOP_LOSS|CLEARANCE`（可叠加 `+PEAK`）
- `--peak` / `--no-peak`：显式强制开启或关闭 `PEAK` 大促叠加态
- `--deal-end-date YYYY-MM-DD`（`v2.3.0`）：显式指定本轮 Deal 结束日期，同步透传至 `fetch_ads_bundle.py`（驱动 `*_post_deal.json` 拉取）与 `analyze_ads_bundle.py`（驱动 T-0 退出 `PEAK_DAY` 与日度促后切片）
- `--deal-ended`（`v2.3.0`）：显式声明促销已结束，立即强制退出 `PEAK_DAY` 转入 `POST_COOLDOWN`
- `--post-deal-max-days <int>`（`v2.3.0`，`fetch_ads_bundle.py` 默认 `21`）：覆盖拉取可选 `*_post_deal.json` 的最大促后回溯天数
- `--rules <rules.json>` / `--target-acos <float>` / `--concurrency <int>`

---

## 附录 B：脚本实现契约（代码底层保障，报告严禁违背）

### B.1 基础底层契约（v2.0 ~ v2.2.8 完整保留）

- 0 单有花费 API 极值 `99999999.0` → TSV 清洗为 `999.0`，报告正文与批量表统一显示 `-- (0单)`；历史台账加载时同步清洗。
- 活动按 `campaign_id` 或完整精确名称绑定，严禁字符串后缀/包含匹配；关键词 `bid: None` 时继承所属广告组真实 `default_bid`。
- ASIN 实体用 `b0[0-9a-z]{8}` 双向索引纯 ASIN 与投放表达式；`entity_memory` 与唯一胜出仲裁主键完整包含 `match_type`。
- 西柚优先读取线上新键名（`totalTraffic`/`trafficDistribution`），向下兼容旧键名；本品自然/广告流量占比（`0~100%`）与类目获取率严格分列。
- 业务报告 API 返回空或 0 Sessions 时自动回退 `db/daily_records/` 最近有效快照，并以财务口径交叉核算 TACOS，杜绝 `0%` 假数据。
- 同 `(campaign, entity, field)` 存在更新记录时旧记录归档 `SUPERSEDED_ARCHIVED`；超 14 天未复现休克归档；暂停或调后 3d 0 曝光时 `curr_imp = 0.0`；`curr_cpc ≤ 0` 时 `delta_cpc = 0.0`；分时波峰波谷漂移归档 `DAYPARTING_SNAPSHOT_DRIFT_ARCHIVED`。
- `bulk_adjustments.tsv` 严格保持 7 列（100% 向下兼容既有上传流程）；新增扩展元数据写入配套 `action_plan_details.tsv`、`next_cycle_queue.tsv`、`core_keyword_battlecard.tsv`、`budget_reallocation.tsv`、`brand_display_health.tsv`、`ledger_calibration.json`，台账 `historical_ledger.tsv` 与 `db/ledger/*.json` 向下兼容旧记录并自动补齐 `lever_type`/`planned_path`/`expected_effect`/`verify_date`/`rollback_rule`。
- 排版硬约束：中文用户全程中文；对外一律写「基础竞价 / 默认基础竞价」，严禁裸词 `bid`/`BID`；全部美元金额用反引号包裹（负号在反引号内，如 `` `-$113.96` ``）；箭头统一用 Unicode `→ ↑ ↓`，严禁 `\to`/`\rightarrow`；报告外层严禁包裹三反引号代码围栏。

### B.2 `v2.3.0` 新增脚本实现契约

- **T-0 促销结束感知与大促后独立切片（Issue #1 & #2c）**：
  - `fetch_ads_bundle.py:probe_deal_and_promotions` 将促销接口查询 `endTime` 扩展至站点当日 `mkt_today (T-0)`，同时解析 `sec_kill_records` 与 `promotional_listing_records` 的完整 `promotionEndTime` 与 `originStatus`/`statusText`，并交叉核验 `listing.json` 实时价格恢复（`live_price ≥ deal_price × 1.03`），写入 `deal_info.json`（含 `marketplace_today`、`scheduled_deal_end_time`、`deal_ended_at_t1`、`deal_ending_today_t0`、`live_price_reverted_t0`、`is_deal_ending_or_just_ended`、`summary_badge`）。
  - 促销结束于 30d 窗口内（`1 ≤ post_deal_days ≤ post_deal_analysis_max_days` 且 `post_deal_start > macro_30d_start`）时，非致命（`required=False`）拉取 `campaign_report_post_deal.json`、`keywords_post_deal.json`、`search_terms_post_deal.json`、`targets_post_deal.json`、`placement_report_post_deal.json`，并在 `post_deal_days ≥ 3` 时拉取 `order_profit_post_deal.json`；写入 `meta["windows"]["post_deal"]` 与 `meta["post_deal_meta"]`（`sample_maturity`: `DAY_0_JUST_ENDED | EARLY_1_2D | PARTIAL_3_6D | MATURE_7D_PLUS`）。
  - `evaluate_macro_scorecard` 零额外 API（兼容旧包）按日将 `eval_days` 切分为 `in_deal` / `post_deal` / `pre_deal` / `non_deal`，写入 `scorecard["promo_segmented_analysis"]`、`macro_scorecard.tsv`、`weekly_trends.tsv`（`POST_DEAL_SEGMENT`）与 `post_deal_analysis.tsv`；当 `recent_7d` 混含大促日且 `post_deal ≥ 3d` 时，`next_7d_expectations` 锚定 `post_deal_clean_slice`；`compute_portfolio_base_cvr` 在促后 `≥ 5d` 且点击 `≥ 30`、订单 `≥ 3` 时优先取促后 `CVR_base`。
  - 4 路 T-0 结束检测任一命中时，`detect_peak_overlay` 立即由 `PEAK_DAY` 切入 `POST_COOLDOWN`（`eval_acos_multiplier=1.00`、`block_non_p0_neg_and_cuts=False`、`allow_aggressive_acos_cuts=True`，保留 `block_shock_recovery=True`），且 `POST_COOLDOWN` 的 `freeze_expansion` 仅在前 `post_cooldown_freeze_days`（默认 5 天）生效。
- **三轨保本与常态售价纠偏（补丁 B）**：
  - `load_financial_profile` 完整提取显式 MCF（`multi_channel_purchase_costs`/`multi_channel_logistics_costs`）与隐性混入 `purchase_costs`/`logistics_costs`/`fba_fulfillment_fee` 的按量拆出成本，叠加已结束促销折让与费用（`promotion_discount`、`promotion_fee`、`off_site_promotion_fee`；持续中 Coupon 仍保留扣减）与常态零售价恢复毛利，输出 `normalized_break_even_acos`、`financial_distortion_detected`（差值 `≥ 3.0pp`）及 `post_deal_actual_break_even_tacos`（促后 `≥ 7d` 且 `≥ 20` 单时）。
  - 当 30d `true_all_in_break_even_tacos < 8%` 但 `financial_distortion_detected`、`normalized_break_even_acos ≥ 8.0%`（非 `LAUNCH` 须 `≥ 12.0%`）、`not cogs_is_estimated` 且 `refund_rate < refund_lv2` 时，从误判 `STOP_LOSS` 挽救（`decision_be_basis="normalized_ex_promo_mcf"`、`stop_loss_rescued_by_normalized_be=True`），同时在 `### 0.0`/`### 0.3` 完整保留 30d 账面亏损透明披露。
- **二阶段源仓精准否定防误否双门禁（补丁 A）**：
  - `analyze_search_terms` 按近期跑量优先排序目标精准词（`has_zero_recent_traffic` → `imp_3d` → `ord_30d` → `imp_7d`），要求目标精准词 `not has_zero_recent_traffic`、`imp_3d ≥ stage2_neg_exact_min_imp_3d`（默认 `50`；无 3d 回退 `imp_7d ≥ 100`）且具首页占位（`sp_rank ≤ 48` 或强 3d 放量出单证明），同时源仓花费 `≥ max($5.0, stage2_neg_source_min_tcpa_mult × TCPA)`；未过门禁时显式 hold 且绝不滑落进 Branch C-else 误否；`§11.7b` 对历史继承的 `[移词二阶段闭环隔离]` `Negative_Exact` 复跑同等门禁，失活即销账 `SUPERSEDED_BY_DATA`。
- **展位 7d 失血、30d/7d 剪刀差与人工拆仓/专位保护（Issue #2a）**：
  - `run_state_tracking` 透出完整 14d `manual_op_log_agg`（不被 `lever_cd` 截断）；`v2_policy.evaluate_campaign_placement_context` 融合 `real_placements_7d`/`real_placements_30d` 与 14d 拆仓/调溢价/撤词信号，输出 `tos_7d_bleeding`、`tos_30d_stale_diverged`、`pp_7d_bleeding`、`ros_7d_bleeding`、`dedicated_slot`（`ROS`/`PP`/`NONE`）与 `is_manual_split`。
  - `_recommended_pp_ros` 在 PP/ROS 盈利且 7d 未失血或匹配 `dedicated_slot` 时保留原溢价（取消机械 25% 封顶）；`§11.1`、`assess_and_write_placements` 与 `§11.7b` 全面阻断向 7d 失血/人工拆仓/ROS 或 PP 专位活动盲推 TOS。
- **孤儿词全组合跨活动真实表现与大泛词/价格带错配门禁（Issue #2b）**：
  - `build_portfolio_query_attribution` 统计 `sp_campaign_count`/`total_campaign_count`；`xydc_client._parse_keyword_info_response` 可选提取 `avg_price`；`evaluate_harvest_three_layer_gate` 强制按未膨胀 `base_target_acos`（禁止套用 `PEAK × 1.2`）新增 **Layer 1.5 (`L15_PORTFOLIO_QUERY_INEFFICIENT`)**（全组合累计 ACOS 超标 / 高点击低 CVR 1 单幸存者 / 跨 `≥ 3` 活动分散失血）与 **`L2_BROAD_GENERIC_PRICE_MISMATCH`**（显式价差 `≥ 1.50×` 或高客单/大泛词高点击低 CVR 拦截），并收紧 `disc_inefficient` 至 `orig_orders ≤ 1`（`di_clicks ≥ max(25, fail_clicks)`），统一覆盖 `audit_active_negatives` Case B/C、Branch D 与 `§11.7b`。
- **竞价策略切 `仅降低` 三态托底与例外 E3b（Issue #3）**：
  - `v2_policy.evaluate_strategy_down_only_floor` 逐承接实体评估 Regime A（直接切）/ Regime B（切 `仅降低` + 配套 **`Compensated_Strategy_Base_Bid_Floor` [例外 E3b]**，归类 `EXEMPT_E3B_STRATEGY_FLOOR` 穿透 `STRATEGY_STATE > BID`，纳入 `PURE_USD_ACTIONS`、Pass 3 联动顺延与 HTML 琥珀徽章）/ Regime C（极端低基价本轮阻断切换并写入 `next_cycle_queue.tsv` `STRATEGY_SWITCH_LOW_BASE_BLOCK`，先发 Step-1 `Raise_Bid` 附多期 `planned_path` 且屏蔽同活动非 P0 `Placement_*` 与冲突 `Lower_Bid`；站外 `OFF_AMAZON_BLEED` + `Up & Down` + Regime C 解耦仅保留 `Minimize Off-Amazon Spend`）。
- **实体级竞价优先与禁偷懒 `CampaignDefaultBid`（Issue #4）**：
  - `write_keywords_tsv` 与 `write_targets_tsv` 末尾非破坏追加 `bid_inherited` 列（同步输出 `3d→7d→30d` 最新实体状态）；`_collect_active_entities_for_strategy_floor` 按 `3d→7d→30d` 最新状态严格过滤 `state == "enabled"` 并按 ID 去重拆分 `independent_ents`（`is_inherited=False`）与 `inherited_ents`（`is_inherited=True`）。
  - 凡活动存在 `≥ 1` 个独立设价启用投放项，严禁生成 `CampaignDefaultBid` / `CampaignBaseBid` / `AdGroupDefaultBid`（`match_type="bidding"`）：E4/E5 防漂移微降通过 `_emit_anti_drift_bid_throttles`、锁仓熔断兜底 / E3 / E3b / 休克回踩（逐词校验非自锁否定）/ 3 类 HOLD 通过活动级逐实体展开逻辑下发至具体投放实体（熔断与 E4/E5 严格豁免近期健康盈利词）；`§11.7b` 自动将历史残留占位符 pending 项销账为 `SUPERSEDED_BY_DATA`。
- **关键词 14d 切片打通、改后主窗口切分与 7d 豁免修复（Issue #5）**：
  - `analyze_ads_bundle.py` 全链保留并透传 `kws_14d`/`sts_14d`/`targets_14d`（补齐 `dir_ord_14d`/`dir_sales_14d`/`dir_sales_3d`/`acos_3d`）与完整 14d `manual_op_log_events`；`v2_policy.build_entity_regime_change_index`、`select_keyword_eval_window`、`is_3d_bleeding`、`should_exempt_keyword_from_cut`（E-1~E-6，区分 3d 盈利放量 vs 0 单/超 `1.35×目标` 失血，间接光环词严格按直接单重算）统一接入 Branch C、`§11.6` 竞蚀降价与 `write_targets_tsv` ASIN 健康判断；Branch C 解耦纯 30d 门禁，捕捉 30d 均值掩盖的 14d/7d 硬超标或持续恶化漂移（`> 1.08×目标` 且较 `prior_16d` 恶化 `≥ +3.0pp`），保本竞价倒推同步切近期主窗（点击 `≥ 8`）。

### B.2b `v2.3.1` 新增脚本实现契约（带单冲突词「数据优先」保护闭环）

- **统一数据优先门禁 (`v2_policy.evaluate_mismatch_term_data_gate`) 与 `LEVEL_0_POLICY` 零豁免短路**：
  - **`LEVEL_0_POLICY` 入口短路**：`infer_search_term_placement`、`audit_keyword_misfits`、`analyze_search_terms`（Branch C / C-else）与 `§11.7b` 均将 `LEVEL_0_POLICY` 置顶无条件 P0 强制否定/暂停（修复旧版 `1` 直接单或 `<8` 点击漏否违禁词如 `electric grinder for weed` 的安全漏洞）。
  - **非 Level 0 直接带单保护**：`orders ≥ 1` 且 `not is_halo_blocked` 时，凡 `direct_acos ≤ eval_target_acos × mismatch_good_data_acos_mult`（`1.35`）或 `spend < conflict_fail_spend` 严禁否定：`LEVEL_1_ATTR_CONFLICT`（`exact_probe_first`）下极小样本（`clicks < conflict_probe_min_clicks` 且 `orders == 1`）输出 `TAG_WATCH_KEEP_IN_SOURCE`（不浪费精准仓名额），达样本（`clicks ≥ conflict_probe_min_clicks` 或 `orders ≥ 2`）且 `direct_acos ≤ target × mismatch_direct_probe_max_acos_mult`（`1.50`）非冻结时路由 `Probe_Conflict_To_Exact`（`PROBED_TO_EXACT`；因容量上限 `HARVEST_CAPACITY_CAP` / 冻结 / 已存在精准仓顺延时写入 `DEFERRED_TO_EXACT_PROBE_WATCH`）；取消 `is_multi_purpose_proven_hero` 的 `clk ≥ 5` 限制使 `2` 点击 `2` 单立即豁免；仅当 `direct_acos > target × 1.8` 且 `spend ≥ max($15, 1.5×TCPA)` 时才允许证伪否定（`NEGATE_POOR_DATA`，`is_p0=False`）。
  - **非 Level 0 纯间接带单观察（既不秒否也不收割）**：命中 `PURE_INDIRECT_SP_HALO` / `SB_CROSS_SKU_HALO_SUSPECT` 且 `orders ≥ 1` 时，继续严禁收割/精准观察/提权，同时低样本（`clicks < conflict_fail_clicks` 且 `spend < conflict_fail_spend`）禁止秒发 `Negative_Exact` / `Pause_Keyword`，统一写入 `WATCH_INDIRECT_VARIANT_HALO`；达样本门槛后仅当 `total_acos > target × mismatch_indirect_watch_acos_mult`（`1.35`）或跨品价差或 `spend ≥ max($15, 1.8×TCPA)` 时才证伪否定（`NEGATE_FALSIFIED_HALO`）。
- **只读伴随表 `conflict_converting_watch.tsv`（严格 17 列，不污染 7 列 `bulk_adjustments.tsv`）**：
  - 精确表头（17 列）：`campaign, query, bucket, compliance_level, clicks, spend, sales, orders, direct_orders, indirect_orders, total_acos, direct_acos, cvr, attribution_status, watch_disposition, target_exact_campaign, reason`。
  - 规范 `watch_disposition` 枚举与 HTML 驾驶舱中文徽标映射：
    - `TAG_WATCH_KEEP_IN_SOURCE` → `保留原仓观察`
    - `PROBED_TO_EXACT` → `已转精准观察`
    - `DEFERRED_TO_EXACT_PROBE_WATCH` → `顺延精准观察`
    - `WATCH_INDIRECT_VARIANT_HALO` → `间接变体观察`
  - `summary.txt` 遥测键：`v2_mismatch_data_first_watch\ttotal=...\tdirect_watch=...\tindirect_watch=...\tprobe_exact=...\tsuperseded_legacy_neg=...`。
- **N-Gram 保护、`§11.7b` 僵尸否定清零与 HTML 驾驶舱升级**：
  - `write_ngram_outputs` 将直接带单观察词纳入 `probe_terms_set` 防非 Level 0 词根误杀，且纯间接零直接单词根否定要求 `total_acos > eval_target_acos × 1.25 or spend ≥ max($25, 2.5×TCPA)`。
  - `§11.7b` 升级 `st_live_by_camp_q` 全量活数据索引，修正仅 `LEVEL_0_POLICY` 无条件为 P0 并动态重算 `inh_is_p0`，对非 Level 0 历史 `Negative_Exact` / `Negative_Phrase` 及新增补全的 `Pause_Keyword` 复跑数据门禁——实时带单健康、未达证伪门槛或已滚出 30d 窗口（0 点击/花费）一律显式销账 `SUPERSEDED_BY_DATA`，存续条目同步刷新最新 30d 指标。
  - `render_html_report.py` 修复 `extract_action_metrics` 正则（匹配 `(?<=点击)\s*(\d+)\s*订?单`，完整渲染 `30d $X.XX · Y点Z单` 不再丢单量），自动发现 `conflict_converting_watch.tsv` / `*-conflict-converting-watch-*.tsv`（支持 `--watch-tsv`），并在对应活动卡片渲染非修改性 `👁 冲突观察 ×N` 徽章与可折叠只读观察抽屉（零复选框，与批量操作表完全隔离）。

### B.3 `v2.3.0` / `v2.3.1` 校验器硬门禁码清单（`scripts/validate_playbook_report.py`）

除既有门禁码（`BULK_SINGLE_LEVER_CONFLICT`、`BULK_PLACEMENT_STEP_EXCEEDED`、`BULK_NEGATIVE_BLOCKS_ACTIVE_KEYWORD`、`BULK_HARVEST_PURE_INDIRECT_HALO`、`BULK_CROSS_TYPE_SBV_HARVEST`、`BULK_DAYPARTING_*`、`REPORT_DAYPARTING_*`、`REPORT_UNVERIFIED_LEGACY_TEMPLATE_KEEP` 等）外，`v2.3.0` / `v2.3.1` 新增/升级以下 5 项核心门禁（非 `--legacy-v1` 生效，历史旧包缺新字段时优雅降级）：

| 门禁码 | 校验对象 | 触发条件与拦截语义 |
|---|---|---|
| `BULK_NEGATE_HEALTHY_CONVERTING_TERM` | `bulk_adjustments.tsv` | `v2.3.1` 硬门禁：对非 Level 0 违禁词、非二阶段移词闭环隔离（`移词二阶段闭环隔离`）的 `Negative_Exact` 交叉核验 `search_terms.tsv`（回退 `../search_terms.json`）与 `macro_scorecard.json`/`summary.txt`：① 实盘直接/未拆分带单且健康或低花费（`direct_orders ≥ 1` 且 `direct_acos ≤ target × 1.35` 或 `spend < conflict_fail_spend`，豁免 `spend ≥ max($15, 1.5×TCPA)` 且 `direct_acos > target × 1.8` 的已证伪高亏词）；② 实盘纯间接低样本健康带单（`orders ≥ 1` 且 `clicks < conflict_fail_clicks`、`spend < conflict_fail_spend`、`total_acos ≤ target × 1.35`，豁免达样本且超 ACOS 或高耗证伪词）；或 ③ 即使实盘已 0 单/滚出 30d，但陈旧继承行自身文本仍自相矛盾声称 `1~4点击 1+单` 且花费 `< conflict_fail_spend` → 硬 FAIL |
| `BULK_LAZY_DEFAULT_BID_OVERRIDE` | `bulk_adjustments.tsv` | 活动存在 `≥ 1` 个启用独立设价词/投放项（据 `keywords.tsv`/`targets.tsv` `bid_inherited` 列或回退原始 `keywords.json`/`targets.json`），但批量表仍输出 `CampaignDefaultBid` / `CampaignBaseBid` / `AdGroupDefaultBid` 或 `match_type="bidding"` → 硬 FAIL |
| `BULK_ORPHAN_EXEMPT_ACTION` | `bulk_adjustments.tsv` | 例外配套动作孤立出现：① `Compensated_Base_Bid_Floor`（E3）缺少同活动 `Placement_*` 动作；或 ② `Compensated_Strategy_Base_Bid_Floor`（E3b）缺少同活动 `Update_Bidding_Strategy → Dynamic Bids - Down Only`（`仅降低`）动作 → 硬 FAIL |
| `REPORT_STALE_PEAK_DAY_ON_ENDED_DEAL` | 报告 `### 0.0` | `deal_info.json` 标明 `is_deal_ending_or_just_ended == True`，但报告 `### 0.0` 仍将当前模式宣称为激活中的 `PEAK_DAY`（未切入 `POST_COOLDOWN` / `DEAL_ENDING_TODAY` / `DEAL_JUST_ENDED`；说明性正文提及「退出 PEAK_DAY」不误报）→ 硬拦截 |
| `REPORT_MISSING_NORMALIZED_BE` | 报告 `### 0.3` | `financial_profile.json` 标明 `financial_distortion_detected == True`，但报告 `### 0.3` 未披露常态保本 ACOS（未出现常态保本 / `normalized` / 剔除促销与 MCF 核算说明）→ 硬拦截/告警 |
