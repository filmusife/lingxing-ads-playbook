# 领星 MCP 与西柚洞察 (`xydc-mcp`) 工具参数与避坑指南

取数失败先 `search` 当前 toolId 或读取 MCP schema，再对照下面的已知实战规范。对外向用户一律写「基础竞价」与「默认基础竞价」，不要写 BID；API 内部字段仍为 `bid` / `default_bid`。

---

## 一、领星 OpenMCP (`LingXing-MCP`) 工具参数

### 公共约定
- `profile_ids`: **字符串数组**，如 `["1234567890123456"]`
- `report_date`: `"2026-09-07 - 2026-09-20"`（默认拉取 30 天宏观基线 + 近 14 天 + 近 7 天 + 近 3 天四个鲜活切片）
- `sort_field`: `spends`；`sort_type`: `desc`
- `page`: 从 `1` 开始，循环翻页直至返回空页或不足一页；第一行若无 `name`/`campaign_name`/`keyword_text` 为合计行，分析时必须剔除。

### 1. `ad_auth_shops`
无必填。返回 `alias`（店铺名）、`country`（注意英国是 `UK` 而非 `GB`）、`sid`、`profile_id`、`real_status`。

### 2. `ad_portfolio_report_shop` / `ad_campaign_report`
- 必填：`report_date, profile_ids, page, length, sort_field, sort_type`。
- `portfolio_id` schema 写 string；若筛选失败，改试单元素字符串数组。
- 关键输出：`name, campaign_id, state, targeting_type, sponsored_type, cost_type, creation_date, daily_budget, bidding, bidding_type, placement_top, placement_product_page, placement_rest_of_search, placement_home, off_amazon_settings, spends, sales, acos, cpc, cvr, ctr, impressions, clicks, orders, direct_orders, indirect_orders, top_of_search_impression_share, is_apply_time, timing_base_value, applied_templates, is_apply_rule, optimization_rule_desc, avg_over_budget_time, last_over_budget_at, campaign_budget_suggestion_percent_time_in_budget, suggestion_budget`；**SB/SBV/SD 新客与品牌字段（`MCP-2` 实时键名）**：`bn_orders, bn_orders_percentage, bn_sales, bn_sales_percentage, bn_cvr, branded_search, dpv, video_5second_views, vtr, vctr`（优先读取 `bn_*`，向下兼容旧键 `ntb_*`/`new_to_brand_*`，注意 `bn_orders == 0` 为真实有效值而非 `DATA_MISSING`）。
- 注意 `bidding.strategy`：`manual` 为固定竞价，`autoForSales` 为动态竞价-提高和降低（顶展最高可放大 `2.0x`），`legacyForSales` 为动态竞价-仅降低；同时提取 `bidding.shopperCohortBidding`（受众人群溢价比率 `Cohort%`）与结构化 `off_amazon_settings.offAmazonBudgetControlStrategy`。

### 3. `get_sp_campaign_placement_report` (真实全广告位表现报表 — 30d / 14d / 7d，含 `OFF AMAZON` 与 B2B)
直接获取每个活动在 `搜索结果顶部（首页）`、`商品页面`、`其余搜索位置`、`亚马逊企业购 (PLACEMENT_AMAZON_BUSINESS → B2B)` 及 **`OFF AMAZON`（亚马逊站外）** 的真实花费、直接/间接订单、CPC、CVR 与 ACOS（落盘为 `placement_report.json`、可选 `placement_report_14d.json`〔`MCP_SYNC-1 / N16`〕与 `placement_report_7d.json` → `real_placement_performance.tsv` & `placement_audit.tsv` 只读 `14d/7d` 诊断备注）。
- 必填与参数红线（`MCP-4` 实时 Schema 校准，`additionalProperties=False`）：
  - 必填：`profile_id: "<profile_id>"`（**单字符串**，非数组）、`report_date: "YYYY-MM-DD - YYYY-MM-DD"`、`page: 1`、`length: 200`（上限 `200`）
  - 可选：`portfolio_id: ["<portfolio_id>"]`（字符串数组）
  - **禁传已废弃/Schema 外参数**：`get_sp_campaign_placement_report` **严禁传入 `profile_ids`、`sort_type`、`with_ring`、`sort_field`**（旧版文档注明的 `with_ring: 0` / `sort_field: "spends"` 已标 `DEPRECATED`，真实 Schema 设为 `additionalProperties=False`，传入任一键必报 HTTP 422）。
- 注意：首行常为 `campaign_id == None` 的全盘汇总行，解析时必须跳过，按 `campaign_id` 或 `campaign_name` 精确绑定各活动；**线上实际返回键名（2026-12-13 实测校准）** 为 `placement` / `predicate` / `predicate_name`（无 `placement_name` 与 `spend_rate` 键），各展位花费占比 (`spend_share_pct`) 必须按**单活动内部总花费 100% 归一化重算**，并按单活动投产差异化审计 `OFF AMAZON` 站外流量。

### 4. `ad_campaign_group_report`
- 必填含 `with_ring`（传 **整数 `0`**，不要传 `false`），`portfolio_id` 传字符串数组。
- 核心用途：提取每个 `ad_group_id` 的真实 `default_bid`，用于关键词/商品投放 `bid: None` 及搜索词展位指纹推断时的真实继承基础竞价还原（消除假 `$0.60` 兜底竞价）。

### 5. `ad_campaign_keyword_report` & `advertising_ad_analyze_keyword`
- `ad_campaign_keyword_report` 必填：`report_date, profile_ids, page, length, sort_field, sort_type`；`portfolio_id` 传数组；**严禁传入 schema 不存在的 `sku` 参数（`MCP-4 / A-04`）**。关键词常超 300+ 行，必须完整翻页并按 `keyword_id` 去重分页边界。
- 关键字段：`campaign_name, ad_group_id, ad_group_name, keyword_id, keyword_text, match_type, bid, default_bid, state, spends, sales, orders, clicks, impressions, cvr, cpc, ctr, is_apply_time, timing_base_value, is_apply_grab, is_ad_group_apply_time, applied_templates, recommends, direct_acos, indirect_acos`（注意：凡 `is_apply_time == True` 且 `timing_base_value > 0` 时，自变量快照与基础竞价计算一律锚定 `timing_base_value`）。
- `advertising_ad_analyze_keyword`（`MCP-4 / A-05`）：`asin` 与 `msku` 二选一必传（`asin` 为空时必须省略 `asin` 键并自动 fallback 传 `msku: ["<sku>"]`，两者皆空则跳过调用防 422），且 `start_date ~ end_date` 跨度须裁剪至 **`≤ 31` 天**。

### 6. `ad_campaign_search_term_report`
- 必填：`report_date, profile_ids, page, length, sort_field, sort_type`（常达 800~2000+ 行，必须翻页）。
- 关键字段：`query, campaign_name, match_type/target_match_type, target_text/keyword_text, spends, sales, orders, clicks, impressions, cvr, cpc, is_asin, kw_negative, st_negative`；**结构化否定数组（`MCP-1 / B1-04` 活跃否定主事实源）**：`st_negatives[]`、`kw_negatives[]`（含 `negative_id[]`、`match_type`、`ng_level`）。**`SCHEMA_ONLY` 字段（2026-12-13 跨 22 组合 32,584 行实测 0% 非空）**：`search_impression_share`、`search_impression_rank` 恒为空值，切勿当作可用展示份额来源（展示份额应读取活动级 `top_of_search_impression_share`）。
- 可选增强参数：`with_translation: 1`（小语种翻译）、`category: "HasClickNoDeal"`、`targeted_type: "not_targeted"`。

### 7. `ad_campaign_targeting_report`
- 必填含 `with_ring: 0` 以及 `page, length, sort_field, sort_type`。
- **踩坑注意**：`length` 必须传字符串 `"100"`，`portfolio_id` 传字符串数组，分页落盘时须按 `target_id` 去重（防止 `N5` 分页边界重复行）。同时返回竞品 `asin_title, asin_price, asin_stars, asin_review_count`、`theme_recommends[]` 以及分时字段 `is_apply_time, timing_base_value, applied_templates`。**`SCHEMA_ONLY` 字段（2026-12-13 跨 22 组合 7,291 行实测 0% 非空）**：`is_apply_grab` 在 targets 报表中恒为空值，不可作为自动抢位判定依据。

### 8. `ad_campaign_product_report`
- 必填：`report_date, profile_id`（**必须是单个整数 `int(pid)`**，绝不能传数组 `profile_ids`，否则报 HTTP 422；`with_ring` 传 `False`）。用于确认哪些活动实际推广了目标 ASIN/MSKU；传入 `sponsored_type=["sd"]` 可作为已下架 `ad_sd_product_ads` 的官方替代方案提取 SD 广告关联 ASIN（`MCP-1`）。

### 9. `erp_listing` & `get_fba_stock_list`
- `erp_listing`：`offset=0, length=20, pvi_ids="0", sids="<sid>", search_field="asin", search_value=["B0XXXXXXXX"], exact_search="1"`。提取标题、价格、星级、评论数、大类/小类 BSR、父体、MSKU、可售库存及近 7/14/30 天销量与销售额。
- `get_fba_stock_list`：`sid`（字符串）、`search_field="asin"`、`search_value`（**单字符串而非数组**）、`offset=0, length=20, is_hide_zero_stock="0"`。关注 `afn_fulfillable_quantity`、`short_term_historical_days_of_supply`、库龄，以及零成本附带字段 `low_inventory_level_fee_applied`（字符串枚举如 `'本周未收'`）、`estimated_excess_quantity`、`estimated_storage_cost_next_month`（`B1-06`）。*注（2026-12-13 实测纠偏）：`out_stock_date_list` 不在本接口返回，实际位于 `query_product_performance_asin_lists` (`product_performance.json`) 且语义为**预计未来断货日**（切勿误接为历史断货 `CONF_STOCKOUT`）。*

### 10. `advertising_order_analysis_list` (24h 与星期分时转化洞察)
- 必填：`sid`（字符串）、`sku`（**MSKU 字符串数组**）、`start_date`、`end_date`、`group_type`（`"hourly"` 或 `"weekly"`）。

### 11. `query_product_performance_asin_lists` (30d 汇总漏斗 + 逐日 USD 北极星时间序列)
- **30 天汇总漏斗 (`product_performance.json`)**：`sids="<sid>"`（单字符串）、`search_field="asin"`、`search_value=["B0XXXXXXXX"]`、`start_date`、`end_date`、`offset=0, length=10`。注意所有比率字段（`ad_cvr, nature_cvr, cvr, adv_rate, acoas`）领星统一返回小数比率（如 `'0.2928'` = `29.28%`，`'1.3370'` = `133.70%` 跨期归因回溯），须先判别 `>100%` 归因滞后再夹紧至 `[0, 100%]`。本接口同时返回 `out_stock_date` / `out_stock_date_list`（语义为**预计未来断货日期**，如 `2027-01-19`，**绝非历史断货日**，严禁接入 `CONF_STOCKOUT`）。
- **逐日 USD 北极星序列 (`product_performance_daily.json`)**：传入 `summary_field="asin"`、`date_view_type="day"`、`date_view_order_type=1`（按日展开 `rdate`，替换旧文档 `is_recently_enum=False` 写法）、`currency_code="USD"`、`length=100`，用于 `macro_scorecard.tsv` 精确计算近 7 天 vs 前 7 天日均总销售额、日均预估毛利 (`predict_gross_profit`)、总单量、自然单 (`nature_order_items`，负值用 `max(0, vol - ad_direct_order_quantity)` 还原)、窗口加权自然转化率 (`avg_nature_cvr_pct = sum(valid_org_units) / sum(valid_org_sessions)`，跳过滞后 `sessions=0` 日并封顶 `≤100%`)、广告转化率 (`ad_cvr`)、Sessions、购物车率 (`buy_box_percentage`) 与小类 BSR（注意剔除拉取当日未完结切片及最近 1-2 天亚马逊业务报告尚未出数的 `0-session` 延迟尾部）。
- **历史断货每日库存序列 (`sales_stats_stockout_daily_history` → `stockout_daily_history.json`，`v2.3.2 VAL-12 / N18` 只读遥测)**：`additionalProperties=False`，必填 `storeId`（单字符串）、`beginDate` (`YYYY-MM-DD`)、`endDate` (`YYYY-MM-DD`)，可选 `asin` / `msku`；返回 `data.chartList[]`（每日 `{"date": "YYYY-MM-DD", "volume": int}` 真实历史可售库存曲线，彻底区别于预计未来断货日 `out_stock_date_list`）。当前严格仅作 `macro_scorecard.json["historical_stockout_telemetry"]` 只读遥测（严禁进入 `hard_volume_confounders` 触发 verdict 或批量表变动）。

### 12. `query_order_profit_list` (真实财务毛利、全口径保本 TACOS 与跨店铺对账)
- 必填（参数类型严格）：`start_date, end_date, currency_type="USD", summary_field="asin", turn_on_summary="0", sort_type="desc", length="20", offset="0", source_service="mcp", external_service_mark=1, search_field="asin", search_value=["B0XXXXXXXX"]`。
- **多店铺共享 ASIN 与全口径保本核算关键规范**：
  1. 返回列表中既可能有单店行 `sids: [1001]`，也可能有跨店汇总行 `sids: [1001, 1002]`。代码必须优先精确匹配单元素 `[target_sid]`，保留负毛利率符号，并单独汇总跨店 `omni_shop_summary`；
  2. 发货量优先读取 `afn_volume`（fallback `afn_quantity` / `volume`）；当触发 COGS 录入异常（`cogs_per_unit > avg_price * 1.05`）时，基于 `afn_purchase_costs / afn_volume` 实发单均成本同步修正经营毛利 `adjusted_gross_profit`；
  3. 全量提取 `SP + SB + SBV + SD` 广告费、月度/长期仓储费 (`total_stock_fee` / `fba_storage_fee` / `long_term_storage_fee`)、退款额 (`refund_amount`)、件数退货量 (`fba_return_goods_count` → `unit_return_rate_pct`)、退货不可售损耗 (`return_unsellable_purchase_costs`)、促销折让 (`promotion_discount`) 与手续费 (`promotion_fee`)、销毁及调整费 (`shared_fba_disposal_fee` / `adjustments_fee`)，按严格会计恒等式计算 `true_all_in_break_even_tacos = (adjusted_gross_profit + total_ad_cost) / total_sales * 100` 及零广告亏损熔断 (`zero_ad_loss_circuit_breaker`)。

### 13. `sales_detail_sec_kill` / `sales_detail_prime_discount` / `sales_promotional_listing_detail` / `analytics_log_list_v2` / `sales_operate_log_list` / `ad_operation_log_standard`
- **`code="1"` 成功白名单（`MCP-3 / A-03`）**：`sales_detail_sec_kill`、`sales_detail_prime_discount` 等领星销售接口成功时返回 `code=1, msg="操作成功", success=true`，`lx_client.extract_api_error()` 已将 `code="1"` 纳入成功白名单（仍拦截 `success=false` 与 `code=102` 等错误）。
- `sales_detail_sec_kill` & `sales_promotional_listing_detail`（`MCP-4 / A-06`）：排查领星后台秒杀与促销 Listing 明细；两者均为 `additionalProperties=False` 且使用 camelCase 必填字段 `sellerSku, storeId, startTime, endTime, sortField, sortType, pageNum, pageSize`（注意 `sales_promotional_listing_detail` 的 `startTime`/`endTime` 格式为 `yyyy-MM-dd`）；另注意 **`sales_detail_prime_discount` 在领星实际返回优惠券（Coupons）记录**（非 Prime 专享折扣），代码中保留 `prime_discount_records` 键向下兼容并同步输出 `coupon_records` 与 `promotional_listing_records`。
- `analytics_log_list_v2` & `ad_operation_log_standard`（只读审计日志）：`ad_operation_log_standard` 为 `additionalProperties=False`，必填 `log_type ("history"|"api_log")`、`report_date ("YYYY-MM-DD - YYYY-MM-DD"，限近 1 个月内)`、`profile_id`（单字符串）、`page`（`1` 起逐页翻页，每页 `100` 条，建议 `max_pages=10` 并按 `id` 跨页去重）、`order`（`[]`）。注：**`local_time` 为站点 PST（UTC-8），`created_at` 为北京时间 CST（UTC+8，比 PST 快 +16h）**；返回中 `operate_type` 为 `SCHEMA_ONLY` 空值，动作语义由 `operate_object`/`method`/`old_logs`/`new_logs` 承载。当 `portfolio_id` 为空/`None` 时严禁发无过滤全店请求，必须按本组合 `campaign_id`（每批 `≤50` 个）分段拉取并按活动白名单过滤防越界：
  - **否定操作日志（`sp_negative_op_logs.json` / `hsa_negative_op_logs.json`，`v2.2.3 BUGFIX-21`）**：传 `operate_object: ["negative_keyword", "negative_target"]`（28d 回溯，替代无 `search_text` 时易混入 `type=campaigns` 超预算噪音的 `search_type="negative_target"`），客户端二次过滤非否定行。
  - **手动变更操作日志（`sp_change_op_logs.json`，`v2.2.8` Item #10，非致命独立拉取）**：传 `ads_type: ["sp"]` 与 `operate_object: ["keyword", "product_target", "auto_target", "campaign", "ad_group"]`（14d 回溯、`max_pages=10`、`log_type="history"`），客户端 `_is_change_op_log_row` 剔除否定行、非目标实体（`product_ad`/`portfolio`/`profile`/`audience`）、失败行及系统超预算状态告警（`["在预算内"] ↔ ["超预算"]`、`IN_BUDGET`/`OUT_OF_BUDGET`/`CAMPAIGN_OUT_OF_BUDGET` 等，保留混合真改预算行），并将 `date_range`/`pages_fetched`/`raw_rows`/`kept_rows`/`noise_dropped_rows`/`cross_scope_dropped_rows`/`truncated`/`scoped_by`/`errors` 写入 `meta.json["sp_change_op_logs_meta"]` 与 `counts["sp_change_op_logs"]`。下游 `v2_policy.is_automated_dayparting_or_rule_op_log` 通过 `module_name` 自动化枚举（`RuleEngine`/`TimingTactics`/`timingTask`/`timingTaskNew`/`GrabPosition`/`StepBudget`/`CustomSet`）与分时/自动规则来源特征剥离领星自动化调价噪音（保留显式修改 `timing_base_value`/`分时基准`、Seller Central `from_source="亚马逊或其他工具"` + `user_name="亚马逊日志"` 及领星 `WebPage` 人工操作）。
- `sales_operate_log_list`：拉取 Listing 标题、五点、图片、价格等运营修改日志（用于 `macro_scorecard` 剥离 `CONF_LISTING_CONTENT_CHANGE` 非广告外部干扰；注意过滤 `small_image_url` 等系统缩略图元数据字段防误报）。

### 14. 全量静态否定只读查询新接口（`v2.2.1` 上线、`v2.3.2 / VAL-11` 2026-12-21 分页与归档真相升级，5 个接口）与 `[DEPRECATED]` 旧接口对照

自 `v2.2.1` 起，领星 OpenMCP 上线 5 个 SP/SB/SD 静态否定店铺列表只读查询接口（全部为 **`additionalProperties: false`**）；**`2026-12-21 VAL-11` 上游全量开放 `page`（`min=1, def=1`）+ `length`（`1..200, def=100`）完整分页参数**，且 `state` 支持 `"enabled"` / `"archived"` / `"enabled_archived"` 或**省略 `state` 零额外调用同次返回 `enabled` + `archived` 全部记录**。`fetch_ads_bundle.py` 内置轻量级 **Schema 能力自适应探测（`_probe_tool_schema`）**：使用 `length=200` 自动翻页并省略 `state`，按返回 `state` 严格分流写入原活跃否定 JSON（`state=="enabled"`）与只读归档真相表 **`archived_negatives.json`**（`state in ("archived", "deleted", "removed")`），同时优先反查 `db/entity_memory` 中挂起的 `Remove_Negative` 词以彻底消除已归档僵尸建议（`BUGFIX-29`）。注意领星对 `ad_sp_negative_*_profile_list` 实施严格分钟级限流（`data.code=99104, msg="请求太频繁:请一分钟 后重试"`），`lx_client.py` 已接入 `99104`/`"请求太频繁"` 识别与渐进退避，`fetch_ads_bundle.py` 配合温和节流（`~0.25s`）。所有截断、归档行数与覆盖状态如实落盘至 `meta.json["static_negatives_meta"]` 与 `static_negatives_meta.json`。

1. **`ad_sp_negative_keyword_profile_list`**（SP 否定关键词-查询店铺列表 → `sp_negative_keywords.json` + `archived_negatives.json`）
   - 实时 Schema（2026-12-21 `VAL-11`，`additionalProperties: false`）：必填 `profile_id`（单字符串），可选 `page`（`int, min=1`）、`length`（`int, 1..200`）、`negative_level`（`["campaign", "ad_group"]`）、`match_type`（`"negativePhrase"` | `"negativeExact"`）、`state`（省略即同次返回 `enabled`+`archived`）、`keyword`（字符串）、`accurate`（`"0"` 模糊 / `"1"` 精确 / `"2"` 按单词）。
   - 当前限制：仍无 `portfolio_id`/`campaign_id`/`ad_group_id`，但已支持 `page`/`length=200` 完整翻页并返回 `recordsFiltered`；**高并发触发分钟级限流 `code=99104`**。
   - 采集与防自锁策略：脚本①先拉 `negative_level=["campaign"]`（省略 `state`、`length=200`）按本组合活动过滤并分流活跃/归档；②优先注入 `db/entity_memory` 中挂起 `Remove_Negative` 词，再从 `keywords.json` 提取本组合 `state=="enabled"` 关键词（预算上限 `≤ 40` 次去重反查，温和节流防 `99104`），使用 **`accurate="1"`** 省略 `state` + `length=200` 一次捕获活跃与归档真相，按 `keyword_id` 去重并与 `search_terms.json` (`st_negatives[]`/`kw_negatives[]`) 融合。
   - 返回字段：`keyword_id`, `keyword_text`, `match_type`, `negative_level`（`"活动层级"` / `"组层级"`）, `state`（`"enabled"` / `"archived"`）, `campaign_id`, `campaign_name`, `campaign_state`, `ad_group_id`（**活动级为 `"0"`，对所属活动全部广告组生效**）, `ad_group_name`, `portfolio_id`, `portfolio_name`, `created_at`, `creation_date`。

2. **`ad_sp_negative_target_profile_list`**（SP 否定投放-查询店铺列表 → `sp_negative_targets.json` + `archived_negatives.json`）
   - 实时 Schema（2026-12-21 `VAL-11`，`additionalProperties: false`）：必填 `profile_id`（单字符串），可选 `page`、`length`（`1..200`）、`portfolio_id`（`[str]`）、`campaign_id`（`[str]`）、`ad_group_id`（`[str]`）、`negative_level`（`["campaign", "ad_group"]`）、`negative_type`（`["asinSameAs", "asinBrandSameAs"]`）、`state`（省略同次返回 `enabled`+`archived`）、`target`、`accurate`、`report_type`、`negativeDateType`、`report_date`。
   - 采集策略：按活跃 SP 活动逐 `campaign_id=[cid]`（省略 `state`、`length=200` 自动翻页并温和节流防 `99104`）分流活跃/归档，如实标注 `truncated`。
   - 返回字段：`target_id`, `expression`, `exp_value`, `negative_level`, `state`, `campaign_id`, `campaign_name`, `ad_group_id`, `ad_group_name`, `portfolio_id`, `created_at`。

3. **`ad_sb_negative_keyword_profile_list`**（SB 否定关键词-查询店铺列表 → `hsa_negative_keywords.json` + `archived_negatives.json`）
   - 实时 Schema（2026-12-21 `VAL-11`，`additionalProperties: false`）：**必填 `accurate`（`"0"`）、`profile_id`（单字符串）、`campaign_id`（`[str]`）、`ad_group_id`（`[str]`）**；可选 `page`、`length`（`1..200`）、`match_type`、`state`（省略同次返回 `enabled`+`archived`）、`keyword`。
   - 仅对真实存在的本地/共享 SB/SBV 活动及其 `ad_group_id` 逐对拉取（跨组合共享 SB 活动缺失本地 `ad_group_id` 时，自动调用一次 `ad_campaign_group_report(sponsored_type=["sb","sbv","hsa"])` 补齐）。

4. **`ad_sb_negative_target_profile_list`**（SB 否定商品-查询店铺列表 → `hsa_negative_targets.json` + `archived_negatives.json`）
   - 实时 Schema（2026-12-21 `VAL-11`，`additionalProperties: false`）：**必填 `profile_id`（单字符串）、`campaign_id`（`[str]`）、`ad_group_id`（`[str]`）**；可选 `page`、`length`（`1..200`）、`negative_type`（单字符串）、`state`（省略同次返回 `enabled`+`archived`）、`target`。

5. **`ad_sd_negative_target_profile_list`**（SD 否定投放-查询店铺列表 → `sd_negative_targets.json` + `archived_negatives.json`）
   - 实时 Schema（2026-12-21 `VAL-11`，`additionalProperties: false`）：**必填 `profile_id`（单字符串）、`campaign_id`（单字符串 `str`，严禁传数组！）**；可选 `page`、`length`（`1..200`）、`negative_type`（单字符串）、`state`（省略同次返回 `enabled`+`archived`）、`target`。仅对真实存在的本地/共享 SD 活动逐 `campaign_id` 拉取。

- **`[DEPRECATED]` `ad_sp_negative_target_list`**（遵循只弃用不删除铁律）：已于领星 OpenMCP 上游下架（调用必返回 `code=102`），自 `v2.2.0` 起停止自动调用；现由上述 **`ad_sp_negative_keyword_profile_list` + `ad_sp_negative_target_profile_list`** 配合 `search_terms.json` (`st_negatives[]`/`kw_negatives[]`) 与 `ad_operation_log_standard(search_type="negative_target")` 全面替代。
- *历史参数留档（DEPRECATED，仅供回溯参考）*：原 `ad_sp_negative_target_list` 必填 `target_type`（`"keyword"`/`"target"`）且禁传 `state`；现已永久停用。

### 15. 跨组合共享品牌广告探测、`get_sb_campaign_placement_report` 与 `[DEPRECATED]` HSA/SD 旧接口替代对照
- **跨组合共享 SB / SBV / SD 穿透探测 (`shared_brand_campaigns.json`)**：突破单一 `portfolio_id` 限制，扫描当前店铺下的 `hsa`/`sb`/`sbv`/`sd` 活动，直接读取 **`ad_campaign_report.creative_asins`**（替代已下架 `DEPRECATED: ad_hsa_campaigns`）与 **`ad_campaign_product_report(sponsored_type=["sd"])`**（替代已下架 `DEPRECATED: ad_sd_product_ads`），筛选包含目标 `ASIN` 的跨品共享品牌广告，标记 `"is_shared_multi_asin_campaign": True` 并保留 `bn_*` NTB 字段。
- **官方 SB/SBV 广告位报表替代方案（`MCP-1 / A-01`）**：
  - **`get_sb_campaign_placement_report`**（`hsa_placement_report_7d.json` + 可选 `hsa_placement_report_14d.json`〔`MCP_SYNC-1 / N16`〕）：替代已下架的 **`DEPRECATED: ad_hsa_campaign_placement_reports`**（`code=102`）！`additionalProperties=False`，必填 **`profile_id: "<pid>"`（单字符串，禁传 `profile_ids`）**、`report_date: "YYYY-MM-DD - YYYY-MM-DD"`（单次区间拉取，实测原生支持任意 `7d`/`14d` 窗口）、`page: 1`、`length: 100`、`sort_field: "spends"`、`sort_type: "desc"`；返回字段含 `spends`、`sales`、`orders`、`bn_orders`、`bn_orders_percentage`、`bn_sales`、`bn_cvr`、`branded_search`、`dpv`、`vtr`、`vctr`、`video_5second_views`（同步保留 `cost`/`new_to_brand_orders` 兼容别名）。
  - **`[DEPRECATED]` `ad_hsa_negative_keywords` & `ad_hsa_negative_targets`**：上游已下架（`code=102`，保留条目不删除），现已由 §14 中的 **`ad_sb_negative_keyword_profile_list`**、**`ad_sb_negative_target_profile_list`** 与 **`ad_sd_negative_target_profile_list`** 正式替代（仍落盘 `hsa_negative_keywords.json`、`hsa_negative_targets.json` 并新增 `sd_negative_targets.json`）。
  - 严禁将 `ad_aba_report` 塞入单组合日常抓取循环（该接口返回全美站点数百 MB COS 压缩文件下载链接）。

---

## 二、西柚洞察 (`xydc-mcp`) 核心工具参数与额度风控红线（`scripts/xydc_client.py` 自动集成）

所有 `xydc-mcp` 工具调用均需附带语义清晰的 `user_task` 与 `intent_summary` 字符串参数，国家码传大写（如 `"US"`）。

> 🚨 **西柚额度风控硬红线（`MCP-4` 必守）**：
> - **严禁在日常单组合自动流程中调用 500 Credits/次的 `generate_category_insight_resource`**（单次即打穿周/月额度上限）！
> - 类目季节性/市场趋势需求改用仅耗 **5 Credits/次** 的 **`search_market_insight_categories`**（按类目月级缓存）；
> - 关键词大盘 ABA 趋势查询 **`get_keyword_aba_trends`** 实行周级共享缓存，避免多组合重复拉取同一大词。

### 1. `get_asin_keywords` (`xydc_ranks.json` → `rank_synergy.tsv` & `xydc_blindspot_opportunities.tsv`)
查询目标 ASIN 在目标站点下收录的全部自然搜索词与广告词排名及流量指标（支持 `page` + `page_size ≤ 10000`）：
- 真实参数（`MCP-4` 校准）：`asin`（字符串）、`country`、`page`、`page_size`（`1~10000`，默认 `1000`）、**`sort_field="traffic"`**（旧文档 `sort_by="totalTrafficScore"` 已标 `DEPRECATED`）、`sort_order="desc"`。
- **关键字段语义防坑与零成本解析（`B1-02`）**：
  - 入库自动剥离 `\ufffc` 不可见字符并按高流量去重，杜绝核心词作战表幽灵重复行（`BUGFIX-18`）；
  - `ranks[]`：按 `position` 区分 `"or"`（自然位）、`"sp"`（SP 广告位）、`"sb"`（SB 品牌位，**严禁误读 `page`**！），并零成本同步解析 **`"sbv"`（视频位）、`"ac"`（Amazon's Choice）、`"oor"` / `"sor"`**，以及 `trafficSummary.trafficRatio`、`searchTermZh`、`searchTermDiffState`；
  - `organicTrafficScore` / `advertisingTrafficScore` / `totalTrafficScore`（兼容无 `Score` 键名）：**本品在该词下的真实自然/广告流量占比 (`organic_share` / `ad_share`) 必须用 `organicTrafficScore / totalTrafficScore × 100%` 计算（两者之和 = `100%`）**；
  - `organicTrafficAcquisitionRate` / `advertisingTrafficAcquisitionRate`：该词相对于类目流量天花板的获取效率比率（两者相加可超过 `100%`，单独输出为 `org_acq_rate` / `ad_acq_rate`，切勿当作本品内部占比！）。

### 2. `get_asin_traffic` (`xydc_traffic.json` → `xydc_competitor_benchmark.tsv`)
单次批量查询本品 ASIN + Top 8 核心投放竞品 ASIN（共最多 9 个 ASIN 一次请求，仅耗 2 积分）近 7 天及前 7 天的自然流量、广告流量、流量结构占比、增速与收录词总数：
- 参数：`asins: ["<SELF_ASIN>", "<COMP_1>", ...]`、`country`。
- **线上真实返回键名防坑（无 `Score` 后缀优先，双兼容 fallback）**：
  - 西柚线上接口真实返回键名为：`totalTraffic`、`previous7DaysTotalTraffic`、`totalTrafficGrowthRate`、`organicTraffic`、`previous7DaysOrganicTraffic`、`organicTrafficGrowthRate`、`organicTrafficRatio`、`organicSearchTermCount`、`advertisingTraffic`、`previous7DaysAdvertisingTraffic`、`advertisingTrafficGrowthRate`、`advertisingTrafficRatio`、`advertisingSearchTermCount`（无 `Score` 后缀！）；
  - 客户端代码必须**优先读取上述真实无 `Score` 键名**，并 fallback 兼容旧版 `*TrafficScore*` 键名，杜绝映射失配导致流量得分为 `0`。

### 3. `get_parent_asin_ad_overview` (`xydc_traffic.json`)
查询父体变体结构与近 7 天 `organic / sp / sb / sbv` 四渠道流量占比、头腰尾词流量分布及各子体广告流量贡献占比：
- 参数：`asin: "<SELF_ASIN>"`、`country`、`top_n: 5`。
- **线上真实返回键名防坑（`trafficDistribution` 双兼容）**：
  - 顶层返回：`scope.parentAsin`、`scope.totalVariationCount`、`advertisedVariationCount`；
  - 四渠道分布线上真实键名为 **`trafficDistribution`**（非旧名 `trafficScoreDistribution`），各渠道子项真实字段名为 **`traffic`**（非 `trafficScore`）、**`shareOfTotalTraffic`**（非 `shareOfTotalScore`）、**`shareOfAdTraffic`**（非 `shareOfAdScore`），配合 `keywordTiers` (`head/midTail/longTail`) 与 `topVariations`，客户端须新旧键名双兼容以确保 `channel_distribution`、`keyword_tier_distribution`、`top_variations` 100% 非空还原。

### 4. `get_asin_keyword_count_trends` (`xydc_traffic.json`)
查询近 14 天每日自然收录关键词数、广告关键词数、`or/sp/sb/sbv/ac` 各展位词数及头腰尾词数量变化趋势：
- 参数：`asins: ["<SELF_ASIN>"]`、`country`、`start_date`、`end_date`（注意返回日期可能逆序，代码必须按 `cycleDate.startDate` 升序排列后再切分前 7 天与近 7 天！）。

### 5. `get_asin_bsr_trends` (`xydc_traffic.json`)
查询近 14 天大类目与小类目每日 BSR 排名轨迹（**站点支持限制**：仅支持 `US/CA/MX/BR/UK/DE/FR/IT/ES/JP` 10 国，`AU` 等非支持站点客户端自动跳过不报错）：
- 参数：`asin: "<SELF_ASIN>"`、`country`、`start_date`、`end_date`。提取 `categoryTree`（区分 `root == False` 叶子小类与 `root == True` 一级大类）及每日 `values[].rank`，按日期升序计算近 7 天 vs 前 7 天排名进退。

### 6. `get_asin_info_trends` (`deal_info.json`)
查询近 30 天每日价格分布（`display` 日常挂牌价、`strikethrough` 划线价、`subscribe` 订阅价、`deal` 秒杀价、`prime` 专享价）、优惠标记（`coupon`、`promotion`）以及**零成本评分观测字段 `stars` / `ratings`（`B1-01`，仅用于记录评分变化/观测，不贸然触发改价策略）**：
- 参数：`asin: "<SELF_ASIN>"`、`country`、`start_date`、`end_date`（必须按 `date` 升序排序并以数据窗口 `anchor_date` 锚定近 7 天价格涨幅 `price_delta_7d_pct`、秒杀结束过渡期 `is_deal_transition` 与 `rating_summary`）。
