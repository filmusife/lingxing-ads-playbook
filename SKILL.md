---
name: lingxing-ads-playbook
description: 用领星 MCP (LingXing-MCP) + 西柚洞察 MCP (xydc-mcp) 按 ASIN+站点拉取 30d/14d/7d/3d 广告、真实四展位、财务毛利、库存、自然/广告双轨排名与竞品流量活数据，先定产品阶段与经营目标，再做产品匹配优先的 SP/SB/SBV/SD 深度诊断，输出 13 节广告调整手册（含 0.0 阶段目标卡）与零冲突批量表。用户给 ASIN+国家/站点、提到领星广告、广告组合、SP 优化、搜索词否定、基础竞价、位置溢价、分时、或输入 /lingxing-ads、/广告调整 时使用。不用于写 Listing 文案、选品，或没有活数据的空泛广告理论。
metadata:
  short-description: Stage-aware Lingxing + Xiyou Amazon ads audit and adjustment playbook (v2.3.2)
  version: 2.3.2
---

# 领星广告调整手册 v2（阶段驱动 · 利润约束 · 自然排名导向）

## 0. 使命与总原则

**广告是为商品经营服务的杠杆，不是独立 KPI。** 本技能的目标函数按优先级为：

1. **L1 经营结果**：广告后全店贡献利润（美元/天）与总销量（总单量）；
2. **L2 增长质量**：核心词自然排名、自然单占比、TACOS、小类 BSR；
3. **L3 广告效率**：ACOS、CPC、CVR、CTR、展位效率。

L3 只是约束，任何 L3 优化不得以牺牲 L1/L2 为代价。不要把机制写成“A9/A10/亚马逊官方公式”，只用可观察证据解释：搜索词转化、相关流量、自然排位进退、小类 BSR、TOS 展示份额。

五条总原则（所有模块都服从）：

- **先阶段后目标**：先判定产品所处阶段（§1），阶段决定目标 ACOS/TACOS 与允许动作，禁止对所有商品套同一个保本系数。
- **先产品后数据**：先判本品 `IS` / `IS NOT`，再看 ACOS；严禁只看组合/活动 ACOS 就否定或加码。
- **证据够了才动**：阈值按目标 CPA 与基准 CVR 缩放（§3），近 3 天转化数据受归因滞后影响，不单独作为“0 单”判据。
- **一次只拧一个旋钮**：同一活动同一周期只改一类杠杆，且有统一步长上限与全局变更预算（§5），保证调后效果可归因、可回滚。
- **只读默认、记忆闭环**：默认只出建议不写回；每条动作都带杠杆类型、多期路径（如有）、预期效果、验证日与回滚条件并入账，下期必须对账。

---

## 1. 阶段判定与经营目标（第一步必做）

### 1.1 阶段模式（Mode）

由 `scripts/v2_policy.py` 先根据活数据自动判别；用户通过 `--mode` 或 `rules.json` 显式指定时以显式模式为准（若财务处于零广告即亏 / 保本 `< 8%` 不可持续区，仍会标出警告并拦截盲目扩量）。

| 模式 | 自动触发条件（按自上而下优先级） | 经营目标 | 目标 ACOS（BE = 决策口径全口径保本，见 §2） | TACOS 护栏 |
|---|---|---|---|---|
| `STOP_LOSS` 止损 | `CM ≤ 0`（零广告即亏）或全口径保本 `< 8%`（**`v2.3.0` 补丁 B 挽救**：若 30d 失真源于已结束促销或 MCF 测评成本且常态保本 `normalized_break_even_acos ≥ 8%`〔非 `LAUNCH` 须 `≥ 12%`〕、COGS 非估算且退款率 `< refund_lv2`，则免入误判 `STOP_LOSS` 并改用常态保本定标，详见 §2.1；若同时满足 `>180d` 高库龄清仓特征，保持 `STOP_LOSS` 优先级不变，仅输出 `CE-08` 观测告警供人工裁决） | 止血，优先修复价格/COGS/退货结构 | **广告不可持续区**：不硬压无意义 3% 地板，也不虚设 12% 目标；仅以 `8%` 作极简防守参考，保留品牌防守与已验证盈利精准词，冻结全部扩量 | `0% ~ min(8%, CM%)`，广告仅做最小防守 |
| `CLEARANCE` 清仓 | `rules.json` 声明 `clearance=true`，或 `> 180` 天库龄占比 `≥ 50%` 且 `DOS ≥ 180` 天 | 尽快去化库存、降低长期仓储/移除损失 | 放宽至 `≤ CM%`（可接受至保本），须满足单件清仓损失 `<` 继续持有/移除成本 | `≤ CM%` |
| `LAUNCH` 新品/冲排名 | 评论 `< 30`（或显式指定 `--mode LAUNCH`） | 核心词自然位进首页、积累评论与转化样本 | `≤ BE × 1.30`（可由 `launch_acos_multiplier` 覆盖），**必须设置投资周期（默认 6 周）与累计投资上限 `launch_budget_cap`** | `≤ CM% + 10pp`，超上限自动转 `GROWTH` |
| `DEFEND` 护盘 | 北极星缩量防线激活，或底盘为 `ORGANIC_FRAGILE` | 守住单量地板、稳住自然位 | 维持可持续参考线（`BE × 0.78 ~ 0.85` 结合当前 30d ACOS），不以压低 ACOS 为目标 | `≤ CM% × 0.85`（允许短期上浮，但不得击穿 L1 止损线） |
| `PROFIT` 成熟收割 | `ORGANIC_FLYWHEEL` 且头部词自然位 `≤ #10`（或无西柚数据时满足飞轮条件） | 守住自然位 + 最大化广告后贡献利润 | `clamp(边际保本 × 0.68, 12%, 35%)`，再受全口径 `BE × 0.85` 硬封顶 | `≤ CM% − target_net_margin`（默认净利率 10%） |
| `GROWTH` 成长 | 其余健康均衡态 | 扩量 + 抬升核心词自然位 | `BE × 0.85`（`growth_acos_coef` 默认 `0.85`，与 §2.1 `BE × 0.85` 护栏一致） | `≤ CM% − 5pp` |

**叠加态 `PEAK`（大促期，可与上表任一模式叠加）**：见 §7.9。脚本依据数据窗口锚定日期（`meta.json` 结束日）、`deal_info.json`（含 `v2.3.0` T-0 `promotionEndTime` 与实时 `listing.json` 售价回涨检测）自动识别黑五/网一（11 月中下旬至 12 月上旬）、Prime Day（7 月 / 10 月）及进行中秒杀，也可通过 `--peak` / `--no-peak`、`--deal-end-date YYYY-MM-DD`、`--deal-ended` 或 `--mode GROWTH+PEAK` 显式开关。

### 1.2 本期目标卡（写入报告 `### 0.0` 与 `db/expectations/`）

每期必须明确并持久化到 `db/expectations/{KEY}_expectations.json` 与 `macro_scorecard.json`：阶段模式及理由、是否叠加 `PEAK` 及相位、目标 ACOS、目标 TACOS、目标获客成本 TCPA、日均销额地板、日均贡献利润目标、核心词作战表（§6.3）目标 OR、本期全局变更预算上限与占用率（§5.4）。下期首先对账这张卡。

---

## 2. 财务模型（三轨保本 · TCPA 缩放锚点）

### 2.1 单件贡献与三轨保本（`v2.3.0` 补丁 B 升级）

```
单件贡献毛利 CM_unit = (adjusted_gross_profit + total_ad_cost) / 净销量
                     = 客单价 − COGS − 头程 − FBA 配送费 − 佣金 − 退货损耗分摊 − 仓储/销毁分摊 − 促销折让分摊
单件贡献毛利率 CM%   = true_all_in_break_even_tacos = (adjusted_gross_profit + total_ad_cost) / total_sales × 100%
单件保本 ACOS  BE    = CM%                      （决策口径：一单广告单不赚不亏的真实 ACOS）
目标 CPA       TCPA  = 客单价 × max(目标ACOS, 8%) （全手册所有转化/流血/熔断阈值的缩放基准）
保本 TACOS           = CM%                      （全店广告费 / 总销售额上限）
目标 TACOS           = 按 §1.1 阶段公式推导（PROFIT 阶段为 CM% − target_net_margin）
```

- **三轨并列披露（`### 0.3` 必写，严禁混用口径）**：
  1. **30d 历史全口径保本 (`true_all_in_break_even_tacos`)**：完整计入全部退货、仓储/销毁、促销折让/手续费与 MCF 测评的账面真实贡献率（默认决策基准）；
  2. **常态售价去失真保本 (`normalized_break_even_acos`，`v2.3.0` 补丁 B)**：剥离**已结束**促销折让/手续费/站外促销费（进行中 Coupon 仍保留扣减）与显性/隐性 MCF 零收入测评成本（`multi_channel_volume` 对应采购/头程/FBA 配送费），并按 `normal_retail_price` → 促后日均价 → 实时挂牌价恢复常态售价毛利（促后满 `7d` 且 `≥ 20` 单时同步披露实测 `post_deal_actual_break_even_tacos`）；与 30d 全口径差值 `≥ 3.0pp` 时置位 `financial_distortion_detected=True`（漏披露触发校验码 `REPORT_MISSING_NORMALIZED_BE`）；
  3. **乐观单件边际保本 (`marginal_break_even_acos`)**：不含退货/仓储/促销分摊的单件理想毛利上限。
- **全口径硬封顶与常态保本挽救误判 `STOP_LOSS`**：除 `LAUNCH` / `CLEARANCE`（须显式注明投资/清仓额度）或命令行显式 `--target-acos` 外，最终目标 ACOS 不得高于 `BE × 0.85`（即使旧版 `product_rules.json` 中存在静态 `target_acos` 也会受此护栏与 `STOP_LOSS` 约束）。当 30d 全口径保本 `< 8%` **仅因已结束促销或 MCF 测评失真**所致，且同时满足 `use_normalized_be_for_stage=true`、`financial_distortion_detected=True`、`normalized_break_even_acos ≥ 8.0%`（非 `LAUNCH` 评论 `≥ 30` 须 `≥ 12.0%`）、COGS 非估算且退款率 `< refund_lv2` 时，系统自动从误判 `STOP_LOSS` 挽救（`stop_loss_rescued_by_normalized_be=True`、`decision_be_basis="normalized_ex_promo_mcf"`），以 `normalized_break_even_acos` 作为决策 `BE`，同时在 `### 0.0` / `### 0.3` 透明保留 30d 账面亏损与成本桥接明细。
- **广告不可持续区（`< 8%` 或 `CM ≤ 0`）**：若未经常态保本挽救的全口径保本 `< 8%` 或 `pre_ad_net_contribution ≤ 0`，直接判定 `ad_unsustainable_zone = True` 并转 `STOP_LOSS`——绝不硬压至无意义的 `3%` 物理地板，也绝不虚设 `12%` 兜底目标；重点把建议导向售价、COGS、物流、退货与仓储结构整改。

### 2.2 数据口径与 COGS 缺失/异常处理

- 多店共卖同一 ASIN：优先取 `sids == [当前店铺 sid]` 的单店利润行；全店汇总 `omni_shop_summary` 另列对照。
- 广告费全口径计入 `SP + SB + SBV + SD`；仓储费穿透读取 `abs(total_stock_fee)` 与分摊仓储/销毁费；保留负毛利符号。
- 比率与币种以财务利润表美元口径为唯一真实基准（`TACOS = total_ad_cost / total_sales`），自动识别已带 `%` 的比率防止百倍虚增。
- **COGS 异常或缺失**（`cogs_per_unit > 客单价 × 1.05` 或有销量但 `cogs_per_unit ≤ 0`）：
  1. 优先用领星实发采购成本 `afn_cogs_per_unit = afn_purchase_costs / afn_volume`（在 `(0, 客单价 × 0.80]` 合理区间内）修正；
  2. 若实发口径仍缺失或异常，**显式标记 `DATA_MISSING: COGS`（`cogs_data_missing = True`, `cogs_is_estimated = True`）**，仅以 `客单价 × 28%` 作临时保守估算并扣减账面虚高毛利，同时**强制冻结一切加码/扩量类动作**，提醒运营先补齐 ERP 采购成本。

### 2.3 退款率两阶硬约束（可在 `rules.json` 按类目覆盖）

- 默认阈值：一级 `refund_lv1 ≥ 12.0%`、二级 `refund_lv2 ≥ 15.0%`（服装鞋包等高退货类目可在 `rules.json` 覆盖）。
- **一级警戒**：首页 `[CRITICAL_REFUND_ALERT]`；目标 ACOS `× 0.82`；停止宽泛拓词；启用高退款硬底价档；第 9 节强制排查质量/预期偏差。
- **二级制冷**：未触发缩量防线且非 `PEAK_DAY` 时，超标自动/广泛仓日预算 `−30%`（保底 `$10`），预算收敛到低退款精准词；已触发缩量防线则不砍预算，转供应链与页面治理。

---

## 3. 证据纪律（归因滞后防护与统计显著性）

### 3.1 必须覆盖的数据层

店铺/Profile、Listing 与属性、FBA 库存（含 `>180` 天库龄与 `days_of_supply`）、活动（竞价策略、日预算、TOS/PP/ROS/OFF AMAZON、OOB、人群溢价 `Cohort%`）、广告组默认基础竞价、关键词（匹配方式 + 基础竞价 / `timing_base_value` + CPC + 亚马逊建议竞价 + 直接/间接订单与 ACOS）、搜索词、自动/ASIN 投放、广告商品、财务利润、业务报告（Sessions/购物车率）、西柚 6 接口 + 可选周缓存词级市场 CVR (`get_keyword_info` ≤12 词)、促销记录、Listing 改动日志、14d 手动调价/变更日志 (`sp_change_op_logs.json`)。

缺哪层就标 `DATA_MISSING` 并降低该层建议强度；绝不编造数字；领星连不上时指导配置，不用旧数据冒充现状。已下架的领星接口（`ad_sp_negative_target_list`、`ad_hsa_campaigns`、`ad_sd_product_ads`、`ad_hsa_negative_*`、`ad_hsa_campaign_placement_reports`）已标 `DEPRECATED` 并切换至 `v2.2.1` 新上线的 5 个 SP/SB/SD 静态否定只读列表接口（`ad_sp_negative_keyword_profile_list`、`ad_sp_negative_target_profile_list`、`ad_sb_negative_keyword_profile_list`、`ad_sb_negative_target_profile_list`、`ad_sd_negative_target_profile_list`，含实时 Schema 自适应与截断透传 `meta.json["static_negatives_meta"]`）、`search_terms.json (st_negatives[])`、`ad_campaign_report.creative_asins`、`ad_campaign_product_report(sd)` 与 `get_sb_campaign_placement_report`（详见 [references/tool-params.md](references/tool-params.md)）。**西柚额度红线**：严禁日常自动流程调用 500 Credits 的 `generate_category_insight_resource`，类目趋势改用 5 Credits 的 `search_market_insight_categories` 及周级缓存 `get_keyword_aba_trends`。

### 3.2 时间窗口分工（修正归因滞后）

- 所有窗口截止 `T-1`，自动剔除当天未完结半日残缺切片；报告开头与每个活动注明时间戳。
- `30d`：IS/IS NOT 分桶、N-Gram 累计损耗、移词漏斗与长期基线。
- `14d / 7d`：**转化类判断**（CVR、ACOS、0 单失败测试、收割、预算再分配）的主窗口（`fetch_ads_bundle.py` 支持拉取可选 `*_14d.json`，历史无 14d 包时自动无缝回退 7d/30d）。
- `3d`：**只用于曝光、点击、CPC 与调后轨迹**（无归因滞后）。SP 归因最长 7 天、SB/SD 为 14 天，**严禁仅凭 `ord_3d == 0` 判定失败、取消提价或触发止血**，除非 3d 花费已达极端熔断线（`≥ max($12, 2.0 × TCPA)`）。
- **`post_deal` 大促后纯净独立切片（`v2.3.0` 反均值失真）**：当促销在 30d 内结束（`1 ≤ post_deal_days ≤ post_deal_analysis_max_days`，默认 `21` 天）时，脚本自动按日拆出 `in_deal` / `post_deal` / `pre_deal` / `non_deal` 分段（输出 `post_deal_analysis.tsv`、`macro_scorecard.tsv` 及 `weekly_trends.tsv` `POST_DEAL_SEGMENT`）并可选拉取 `*_post_deal.json` 独立报表（成熟度分 `EARLY_1_2D` 仅观 CPC/曝光/售价防归因误判、`PARTIAL_3_6D`、`MATURE_7D_PLUS`）；当 `recent_7d` 混含大促日且促后 `≥ 3d` 时，`next_7d_expectations` 自动锚定纯净 `post_deal_clean_slice`；促后 `≥ 5d` 且点击 `≥ 30`、订单 `≥ 3` 时，`CVR_base` 优先切至促后实盘。
- **改后主窗口优先与 14d/7d 近期轨迹切分（`v2.3.0` Issue #5）**：全链路打通 `keywords_14d`/`search_terms_14d`/`targets_14d` 与完整 14d 人工操作日志（重启、改价 `≥8%`/`≥$0.03`、溢价 `≥15pp`、切策略）；改后实体的主评估窗自动随改后天数切至 `3d`/`7d`/`14d` 剥离改前 30d 旧账，无日志时亦借 `14d/7d` vs `prior_16d` 捕捉被 30d 均值掩盖的近期恶化漂移（详见 §7.3）。
- SB/SBV/SD（14 天归因）与 SP（7 天归因）不得直接横向对比 ACOS。

### 3.3 TCPA 与基准 CVR 缩放阈值 + 贝叶斯平滑 CVR

所有阈值由 `v2_policy.compute_scaled_thresholds` 按 `TCPA` 与组合基准 `CVR_base` 动态缩放，并保留历史固定值为严格下限保护（取较严者）：

| 判定场景 | v2 缩放规则（可在 `rules.json` 覆盖系数） | 说明 |
|---|---|---|
| 失败测试（0 单） | `clicks ≥ max(25, max(15, ⌈3 / CVR_base⌉))` 或 `spend ≥ max($20, 2.0 × TCPA)`（14d/30d 0 单） | 约 95% 统计置信度区分“真不转化”与“样本不足” |
| 活跃流血（降价前提） | `spend_7d ≥ max($3, 0.5 × TCPA)` 且 7d 0 单/高 ACOS，辅以近 3d 有活跃花费 `≥ max($1.50, 0.2 × TCPA)` | 彻底消除 3d 归因滞后误杀 |
| 中度 / 重度流血 | 中度：`< max($15, 1.5 × TCPA)`（`-15%`）；重度：`≥ max($15, 1.5 × TCPA)`（`-20%`） | 高客单与低客单差异化控价 |
| 失血熔断（穿透冷却） | 7d `spend ≥ max($12, 1.8×TCPA)` 0单；或 3d `spend ≥ max($12, 2.0×TCPA)` 0单；或 7d `ACOS ≥ 1.6×目标` 且 `spend ≥ max($15, 1.5×TCPA)`；或实体 `ΔCPC ≥ +30%` 且超标；或低 CPC 高点击 0 单；或提价失血快停(`≥3d`)；或半天 OOB 0 单 | 保留 `min_attribution_hold_days=2` 归因缓冲，兼顾快速止损与防 1~2 天误杀 |
| 贝叶斯平滑 CVR | `CVR_adj = (orders + k × CVR_base) / (clicks + k)`，`k` 默认 `20`（`cvr_prior_k`） | 防止 1 单 3 点击算出 33% 虚假高 CVR 导致出价暴涨 |

### 3.4 七大非广告外部干扰前置剥离

`CONF_STOCKOUT`（断货）、`CONF_LOW_INVENTORY`（`DOS ≤ 7`）、`CONF_BUY_BOX_LOSS`（`< 85%`）、`CONF_PRICE_HIKE`（近 7d 涨价 `≥ +8%`）、`CONF_DEAL_COOLDOWN`（秒杀结束 10 天内回落）、`CONF_PEAK_POST_COOLDOWN`（大促后 10~14 天回落）、`CONF_LISTING_CONTENT_CHANGE`（标题/图片/五点/类目改动），以及西柚竞品降价/流量异动。命中干扰时先归因外部因素，不误判广告出价失误。

### 3.5 排名数据的定位

西柚 `OR/SP` 排名是抽样快照，作方向性证据；判断“是否已占满顶展”时必须与领星 **TOS 展示份额 (`tos_share`)** 交叉验证。

---

## 4. 决策优先级（仅用于动作冲突裁决）

同一实体命中多条规则时按 **P0 → P5** 裁决，高层无条件覆盖低层。**交付检查（13 节完整性、TSV 格式、校验器）不参与动作裁决，单列于 §9。**

| 级别 | 内容 | 覆盖效果 |
|---|---|---|
| **P0 合规与生存** | 违禁词（含 `rules.json.restricted_terms`）零豁免暂停；断货/低库存控流；确凿 `IS NOT` 0 单即停；流血 N-Gram 词组否定；外部干扰剥离 | 拦截一切提价/收割/复活/回踩；可穿透 P2 冷却与 P3 锁 |
| **P1 经营底线** | 阶段目标与 TACOS 护栏；`STOP_LOSS` / 估算 COGS 冻结全部扩量；缩量防线（利润正轨除外）；退款两阶约束；`PEAK_DAY` 冻结非 P0 砍价 | 止损/估算 COGS 冻结加码；缩量态冻结对核心转化仓大幅砍流 |
| **P2 状态与记忆** | 排除已暂停实体；意向暂停/否定不判断流；实体级冷却（零连坐、双向防连加）；未执行建议三态继承；自然位滑坡保护锁；首屏冷却 | 拦截对已停实体调价、假休克回踩、滑坡核心词降价、冷却期重复调价 |
| **P3 变更纪律** | 双向单杠杆原则、统一步长上限、全局变更预算、TOS 托底（E3）、切仅降低托底（E3b）、防泄洪联动（E4/E5）与实体级逐词优先（§5.6） | 拦截同周期多杠杆叠加、超步长/超变更预算、低基价裸切仅降低与偷懒 `CampaignDefaultBid` |
| **P4 豁免与门禁** | 跨界英雄词豁免（`MULTI_PURPOSE_PROVEN_HERO`）；提权/收割四道门禁 | 豁免正则误杀；一票否决不合格提权 |
| **P5 战术优化** | 贝叶斯保本竞价、真实展位矩阵、双轨五阶、跨活动预算再分配、分时、结构治理 | 在上层约束内执行 |

---

## 5. 变更纪律（单杠杆 · 统一步长 · 全局变更预算）

### 5.1 双向单杠杆原则

杠杆分四类：① `STRATEGY_STATE`（竞价策略/状态）② `PLACEMENT`（活动级 TOS/PP/ROS）③ `BUDGET`（活动日预算）④ `BID`（关键词/ASIN 基础竞价）。**同一活动同一周期只能动一类杠杆（升降双向都适用）**，优先级 `STRATEGY_STATE > PLACEMENT > BUDGET > BID`，低优先杠杆自动转 `Anti_Double_Damping_Hold` 或排入 `next_cycle_queue.tsv` 顺延下期。

六类法定例外（`E1~E5` 含 `E3b`，代码自动在 `reason` 中标注编号，报告必须如实呈现）：
- **E1**：P0 违禁/错品暂停与否定；
- **E2**：失血/休克熔断纠偏（`Probe_Bid_Recovery`、`Emergency_Placement_Throttle`）；
- **E3** `Compensated_Base_Bid_Floor`：本期确实下调 TOS 时同步托底基础竞价，保持有效顶展竞价不跌穿拍卖底线（若因 `STRATEGY_STATE` 占先而未动 TOS，E3 一并顺延下期）；
- **E3b** `Compensated_Strategy_Base_Bid_Floor`（`v2.3.0` 切仅降低同等托底）：将 `动态竞价 - 提高和降低` 切换为 `动态竞价 - 仅降低` 时，由 `v2_policy.evaluate_strategy_down_only_floor` 逐承接实体核算切后有效竞价上限 `down_only_ceil` vs 安全底线 `ref_cpc × 0.85`——**Regime A**（全部承接实体安全或 0 单纯止血）直接切换；**Regime B**（缺口在单步上限内且非扩量冻结）同步切换 `仅降低` 并对受影响独立实体发 `Compensated_Strategy_Base_Bid_Floor`（`EXEMPT_E3B_STRATEGY_FLOOR` 合法穿透 `STRATEGY_STATE > BID`；若父策略切换因变更预算顺延则 E3b 一并顺延防孤立）；**Regime C**（极端低基价结构，单步 `+20%/+15%` 仍 `< ref_cpc × 0.80`）本期**阻断切换**并将 `Update_Bidding_Strategy` 排入 `next_cycle_queue.tsv`（`STRATEGY_SWITCH_LOW_BASE_BLOCK`），先对承接实体发 Step-1 `Raise_Bid`（附多期 `planned_path` 如 `$0.20 → $0.24 → ... → 切仅降低`，且屏蔽同活动非 P0 `Placement_*` 与冲突 `Lower_Bid`）分期抬升基价后再切换；
- **E4** `Anti_Drift_Base_Bid_Throttle`（自动/广泛仓）：高 ACOS 且非缩量期下调 TOS 时，PP/ROS 封顶 `≤ 15%` 并联动微降默认基础竞价 `-15%`（有独立设价词时按 §5.6 优先展开至主力活跃独立词）防详情页泄洪（未动 TOS 时一并顺延下期）；**v2.2.2 防静音门禁**：必须同时满足近期活跃体量（`imp_7d ≥ 1000`、`clk_7d ≥ 15`、`spend_7d ≥ max($10, 1.5×TCPA)`）、曝光未大幅萎缩（`ΔImp > -50%`）、近 7d/3d 未达标好转且存在高花费或非顶展（PP/ROS）活跃出血，否则拦截 E4 仅单动 TOS 防低曝光活动静音；若近 7d 已极度低量（`imp_7d < 200` 且 `clk_7d < 3` 且 `spend_7d < max($2, 0.5×TCPA)`）则同步暂缓非紧急降溢价；
- **E5** `Anti_Drift_Base_Bid_Throttle`（站外）：非缩量活动 `OFF AMAZON ≥ 50%` 站外严重泄洪且近 7d 整体与站外均仍在活跃花费（`imp_7d ≥ 300`、`spend_7d ≥ max($8, 1.0×TCPA)`、`ΔImp > -70%`，且存在 7d 展位数据时 `off_7d_spend ≥ max($3, 0.5×TCPA)`）时联动微降基础竞价 `-15%`（同样优先展开至独立设价词，且若同时为 `提高和降低` + Regime C 则解耦仅保留 `Minimize Off-Amazon Spend`），否则仅切换最小化站外策略、不叠加砍基础竞价。

### 5.2 以“有效竞价”为被控变量与统一步长上限

```
有效顶展竞价   = 基础竞价 × (1 + TOS%)          （策略为“提高和降低”时上限再 × 2.0；其余位 × 1.5）
有效其余位竞价 = 基础竞价 × (1 + max(PP%, ROS%))
```

| 对象 | 下调上限 | 上调上限 |
|---|---|---|
| 关键词/ASIN 基础竞价（普通） | `-20%` | `+20%` |
| 脆弱品核心支柱词（30d ≥ 6 单或 7d ≥ 2 单） | `-10%`，且有效顶展竞价 ≥ 近期成交 CPC × 85% | `+15%` |
| TOS / PP / ROS 位置溢价 | 有效系数降幅 `≤ 30%`（即 `× 0.70` 取 5pp 整） | `+30pp` |
| 活动日预算 | `-30%`（保底 `$10`） | `+50%`（OOB 高效活动） |

**大幅回归必须分期推进**：例如 TOS `250% → 60%` 严禁一步到位，由 `calc_placement_step` 自动拆解为多期路径（如 `250% → 175% → 120% → 85% → 60%`），路径写入 `planned_path`，`validate_playbook_report.py` 强制拦截超步长行。

### 5.3 冷却与零连坐

- 关键词/ASIN 改动仅锁定该 `(campaign, match_type, entity)` 三元组；**日预算变更 (`budget`) 不再整组锁死活动 (`locked_campaigns`)**，仅溢价/策略/活动状态变更锁整组活动（且不拦 P0 与 `CIRCUIT_BREAKER_BLEED` 止血）。
- **按杠杆分级冷却**（`cooldown_days` 默认 `5` 天，严格 `<` 区间：`budget=3d / bid=4d / placement=5d`，保留 `min_attribution_hold_days=2` 归因缓冲），双向防连砍/连加/横跳；`ADJUSTMENT_EFFECTIVE` 须同时满足 3d `ΔCPC ≤ -15%`、曝光稳定（`ΔImp > -60%`）且 **7d 投产健康**（否则标 `PARTIAL_IMPROVEMENT_STILL_BLEEDING` 允许继续止血）。
- **手动操作日志首轮补种与真实时间戳校准（`v2.2.8`）**：自动拉取 14d `sp_change_op_logs.json`（`ad_operation_log_standard`），剔除领星分时/自动规则噪音（显式改 `timing_base_value` 除外）与 OOB 告警后，首轮无历史快照直接按 `local_time` 补种人工改价/预算/溢价冷却锁，非首轮校准真实 `changed_at` 与多步轨迹（仍服从分级冷却与失血熔断穿透，遥测见 `v2_op_log_manual_cooldowns`）。

### 5.4 全局变更预算上限

除 P0/P1 安全与熔断动作外，单期所有被调整实体对应的 30d 日均花费合计 **≤ 组合在跑日均花费的 35%**（`ORGANIC_FRAGILE` 脆弱品 **≤ 20%**；单活动独大占超上限的极简组合启用 `SINGLE_CAMPAIGN_DOMINANCE_ALLOW_ONE` 防死锁仅放行最高优 1 笔）。超额动作自动排入 `next_cycle_queue.tsv` 并写入 `entity_memory` 以 `INHERITED_PENDING` 继承至下期。

### 5.5 展位溢价是活动级杠杆

TOS/PP/ROS 作用于整个活动内全部词。**SP 精准活动权威结构定义（`v2.2.8`）**：排除非 SP（SB/SBV/SD）、自动仓与纯商品投放仓后，按实际启用关键词中 `EXACT` 占比 `≥ 80%`（`exact_campaign_min_ratio`）判定（仅 0 开启词时回退暂停词/空新仓名称）。针对单个核心词调 TOS 仅限**专属精准活动**（`1~3` 个启用词且满足 `≥80%` 精准结构）；否则本期只调基础竞价，第 6 节建议拆建专属仓。

### 5.6 实体级竞价优先铁律（禁偷懒用 `CampaignDefaultBid`，`v2.3.0`）

在亚马逊 SP 机制下，只要关键词/商品投放设置了自身独立竞价（`is_inherited=False`，含分时 `timing_base_value > 0`），调整广告组默认竞价对它**完全不生效**。因此：
- **凡活动存在 `≥ 1` 个启用独立设价投放项**（按 `3d→7d→30d` 最新状态严格过滤 `state == "enabled"` 并按 ID 去重）：锁仓熔断兜底（`Throttle_TOS_Bid`）、E3/E3b 托底、E4/E5 防漂移微降、休克回踩（`Probe_Bid_Recovery`，逐词过自锁否定校验）及 3 类 HOLD 均**必须优先展开至单个活跃关键词/商品投放**，按各自真实竞价/分时基准值与对应底价精确下发（熔断与 E4/E5 严格豁免近期健康盈利词；混合活动继承项优先设独立竞价防误伤同组健康词）；
- **唯一允许回退条件**：仅当广告组内**全部活跃投放项均未设独立竞价（`is_inherited=True`）**或活动无启用独立设价明细时，才允许输出广告组默认基础竞价调整（并在 `reason` 明示「全部活跃投放项继承默认竞价」）；历史 `§11.7b` 残留的 `CampaignDefaultBid`/`CampaignBaseBid` pending 项自动销账；`validate_playbook_report.py` 以 `BULK_LAZY_DEFAULT_BID_OVERRIDE` 硬门禁一票否决。

---

## 6. 产品画像与核心词作战表

### 6.1 产品画像（以属性与后台 Listing 为准）

完整交代本品 `IS` / `IS NOT`、价格带、评分评论、小类 BSR、FBA 库存与 `> 180` 天库龄、底盘承接力分级（§7.1）与阶段模式（§1）。

### 6.2 四级合规与豁免阶梯（`v2.3.1` 数据优先保护升级）

- **Level 0 违禁词（`LEVEL_0_POLICY`，零豁免最高优短路）**：内置高危词（`v2_policy.DEFAULT_RESTRICTED_TERMS` 单一源）+ `rules.json["restricted_terms"]`，函数入口最高优短路，无论点击与出单多少（哪怕 `1` 直接单或 `<8` 点击）一律 P0 强制暂停/否定，正向动作恒为 `0`。
- **Level 1 物理硬冲突（`LEVEL_1_HARD_DOMAIN` vs `LEVEL_1_ATTR_CONFLICT` · `v2.3.1` 带单「数据优先」门禁）**：错品类异物（工业/宠物/同店跨品等）对 0 单词默认 `strict_domain_conflict_negate=true` 零冷静期否定；其余属性硬冲突默认 `physical_conflict_mode="exact_probe_first"`（可切 `"strict_negate"`），0 单探索仓词先以低价隔离移入精准观察（`Probe_Conflict_To_Exact`），达 `conflict_fail_clicks`/`conflict_fail_spend` 0 单后再闭环暂停/否定；`sanitize_product_rules` 自动剥离自相矛盾规则。**`v2.3.1` 带单冲突词统一由 `v2_policy.evaluate_mismatch_term_data_gate` 执行数据优先保护并导出只读 `conflict_converting_watch.tsv`（17 列）**：
  - **直接/未拆分转化（`orders ≥ 1` 且非纯间接光环）**：只要健康（`direct_acos ≤ target × mismatch_good_data_acos_mult`〔`1.35`〕或 `spend < conflict_fail_spend`）**绝不否定**——`LEVEL_1_ATTR_CONFLICT` 极小样本（`clicks < conflict_probe_min_clicks` 且 `orders == 1`）走 `TAG_WATCH_KEEP_IN_SOURCE`（`保留原仓观察`），达样本（`clicks ≥ conflict_probe_min_clicks` 或 `orders ≥ 2`）且 `direct_acos ≤ target × mismatch_direct_probe_max_acos_mult`（`1.50`）、非扩量冻结时走 `Probe_Conflict_To_Exact`（`PROBED_TO_EXACT` / `已转精准观察`，受容量上限/冻结/已存在精准仓顺延时标 `DEFERRED_TO_EXACT_PROBE_WATCH` / `顺延精准观察`）；其余非 Level 0 冲突有单健康词保留原仓观察；仅当 `direct_acos > target × 1.8` 且 `spend ≥ max($15, 1.5×TCPA)` 才证伪否定（非 P0）；
  - **纯间接/跨品光环转化（`orders ≥ 1` 且 `PURE_INDIRECT_SP_HALO` / `SB_CROSS_SKU_HALO_SUSPECT`）**：**严禁收割/精准观察/提权**（严守 `BULK_HARVEST_PURE_INDIRECT_HALO`），同时低样本（`clicks < conflict_fail_clicks` 且 `spend < conflict_fail_spend`）**严禁秒否**，统一记入 `conflict_converting_watch.tsv`（`WATCH_INDIRECT_VARIANT_HALO` / `间接变体观察`）；达样本门槛后仅在 `total_acos > target × mismatch_indirect_watch_acos_mult`（`1.35`）、跨品价差或 `spend ≥ max($15, 1.8×TCPA)` 时证伪否定（同价格带健康变体继续观察并建议迁至实际出单变体）。
- **Level 2 跨界英雄词（`MULTI_PURPOSE_PROVEN_HERO`）**：非违禁且直接 `orders ≥ 2`（取消 `clk ≥ 5` 硬卡点，`2` 点击 `2` 单即刻合格；或平滑 `CVR_adj ≥ 5%` 且 `spend ≥ 1×TCPA`）且直接 ACOS 达标时代码级豁免正则暂停/否定，迁入独立精准仓放大。
- **Level 3 相邻可转化词**：低预算低出价观察，不扩词不冲顶展。

### 6.3 核心词作战表（`core_keyword_battlecard.tsv`，5~15 词）

每期自动筛选 **5~15 个核心强相关词**（融通西柚排名、ABA 梯队、30d/14d/7d 关键词与搜索词转化），记录：ABA 梯队、当前 `OR/SP` 与跨期 `ΔOR/ΔSP`、近 14d/7d 转化、平滑 `CVR_adj`、所在活动及是否专属仓、角色（守位/冲刺/补盲/防守/测试）、**目标 OR、验收期及上期目标达成对账**。报告 `### 1.5` 与第 10 节验收以此表为准，并持久化写入 `db/expectations/`。

---

## 7. 诊断与决策模块

### 7.1 盘面、漏斗与缩量防线

- **北极星对账 (`macro_scorecard.tsv` & `post_deal_analysis.tsv`)**：近 7d（`T-7~T-1`）vs 前 7d vs 上期目标卡；前 7d 含大促日自动标记 `DEAL_POST_COOLDOWN` 豁免假缩量；**`v2.3.0` 促后独立分段**：若 30d 内发生促销结束，按日拆出 `in_deal` / `post_deal` / `pre_deal` / `non_deal` 并导出 `post_deal_analysis.tsv` 与 `weekly_trends.tsv` `POST_DEAL_SEGMENT`；当 `recent_7d` 跨大促结束边界且促后 `≥ 3d` 时，`next_7d_expectations`（日均销额地板/目标/毛利目标）自动锚定纯净 `post_deal_clean_slice`（绝不拿大促日虚高均值定平销考核线）。
- **利润优化正轨 (`PROFIT_OPTIMIZATION_ON_TRACK`)**：日均花费 `≤ -8%` 或 TACOS `≤ -1.5pp`、销额 `-25%~0%`、日均预估毛利 `≥ +$3/d` 或 `≥ +10%` → 不触发缩量锁。
- **缩量防线 (`VELOCITY_SHRINKAGE_ALERT` / `VOLUME_AND_EFFICIENCY_DRIFT`)**：非外部干扰、非利润正轨下，总单跌 `≥ 15%` 或跌破销额地板，或销额跌 `≥ 10%` 且 TACOS 上升 / 自然单跌 `≥ 25%` → 冻结核心转化仓大幅降价/砍溢价/砍预算。
- **底盘分级**（默认值，可由 `rules.json` 覆盖）：`ORGANIC_FLYWHEEL`（`Nature CVR ≥ 5%`、`Adv Share ≤ 75%`、30d 自然单 `≥ 45`、访客 `≥ 1500`）；`ORGANIC_FRAGILE`（`Nature CVR ≤ 1%` 或 `Adv Share ≥ 90%` 或自然单 `< 15`）；其余 `ORGANIC_BALANCED`。

### 7.2 库存与促销

- 断货（`fulfillable == 0`）→ `Stockout_Conserve_Hold`（屏蔽休克回踩并给出补货后先精准后泛流的恢复顺序）；库存告急（`DOS ≤ 7` 或 `fulfillable ≤ 25`）→ 泛流预算 `-30%~-50%` 仅保精准主粮词；秒杀结束 10 天内 → `DEAL_TRANSITION_COOLDOWN`。

### 7.3 竞价精调（统一贝叶斯平滑保本公式）

- **有单词保本锚定**：`Target Base Bid = max(底价, round(目标ACOS × 客单价 × CVR_adj / (1 + TOS%), 2))`，单步受 §5.2 限制（`-10%~-20%`；脆弱支柱词 `≤ -10%`）。
- **无单词两阶渐降**：仅对 7d 活跃流血实体执行，中度 `-15%` / 重度 `-20%`；已零曝光零花费不二次砍价。
- **竞品 ASIN 投放**：先对标价格、评分评论与西柚 7d 流量护城河；被碾压/错形态暂停否定；有平替优势按 `max(ASIN底价, min(当前×0.88, CPC×0.85/(1+PP%)))` 防守。
- **分时实体**：`is_apply_time == True` 且 `timing_base_value > 0` 时以 `timing_base_value` 为唯一基准，严禁拿高峰瞬时抓包出价算降价，并提醒同步修改领星分时基准值。
- **改后剥离 30d 旧账、恶化漂移捕捉与修复后 7d 豁免线（`v2.3.0` Issue #5）**：
  1. **改后主窗口切分（`build_entity_regime_change_index` + `select_keyword_eval_window`）**：保留完整 14d `manual_op_log_events`（含重启、降价 `≥8%`/`≥$0.03`、溢价 `≥15pp`、策略切换），按 `days_since_change` 将主评窗口切至 `3d`（`≤3d`）/ `7d`（`4~7d`）/ `14d`（`8~14d`），主评窗口已健康达标（`eval_acos ≤ target×1.05` 且无 3d 失血）即拦截 30d 旧账误砍；
  2. **捕捉 30d 均值掩盖的近期恶化**：解耦 Branch C 纯 30d 门禁，即使 `30d ACOS ≤ target×1.15`，若命中 ① `14d` 硬超标（`> 1.15×目标` 且 7d 未转好）、② `7d` 硬超标（`> 1.20×目标`）或 7d 0 单熔断、或 ③ 持续恶化漂移（`acos_14d` 与 `acos_7d` 均 `> 1.08×目标` 且较前段 `prior_16d = 30d − 14d` 恶化 `≥ +3.0pp`），主动进入降价评审，保本竞价倒推同步切至近期主窗（点击 `≥ 8`）；
  3. **修复 7d 近期转好豁免线（`is_3d_bleeding` + `should_exempt_keyword_from_cut`）**：以 `is_3d_bleeding = (spend_3d ≥ cb_bleed_3d) and (ord_3d == 0 or acos_3d_eff > 1.35×目标)`（间接光环词严格按 `dir_ord_3d`/`dir_sales_3d` 重算）区分「3d 盈利放量」与「3d 失血」，杜绝 3d 高花费盈利放量误击穿豁免线；在 `not is_3d_bleeding` 下满足 6 条之一即豁免 30d 旧账砍价（常规 7d `≥2` 单健康 / 改后重启 `≥1` 单低 ACOS 且 CPC 回落 / 3d `≥2` 单盈利放量 / 改后 14d `≥2` 单健康且 7d 未失血 / 无日志 7d `1` 单低 ACOS `≤0.8×目标` 且 CPC 降 `≥15%` / 改后未满 `min_attribution_hold_days`），并同步覆盖 `§11.6` 竞蚀降价与 ASIN 投放。
- **实体级逐词落地**：所有竞价调整严格执行 §5.6，优先下发至独立设价关键词/商品投放，严禁偷懒用 `CampaignDefaultBid`。

### 7.4 展位溢价与竞价策略

- 优先以 30d/7d 真实全展位报表（`real_placement_performance.tsv`，单活动 100% 归一化）为准：**`v2.3.0` 7d 失血与专位/拆仓保护（`v2_policy.evaluate_campaign_placement_context`）**——严禁仅凭 30d 汇总或精准仓模板盲调溢价，必须联合核验 `real_placements_7d`（`tos_7d_bleeding` / `pp_7d_bleeding` / `ros_7d_bleeding` / `tos_30d_stale_diverged` 剪刀差）、专属非顶展定位（`dedicated_slot="ROS"|"PP"`）及 14d 人工拆仓/调溢价/撤词信号（`is_manual_split`）；命中任一保护时禁止拉高 TOS，对盈利且 7d 未失血或专属 `ROS`/`PP` 保留原溢价（废除 25% 机械封顶），同步在 `§11.7b` 销账失效的加 TOS 继承建议。高耗低效 `OFF AMAZON`（占比 `≥ 20%` 或花费 `≥ max($15, 1×TCPA)`）触发站外止血（`≥ 50%` 叠加 E5）。
- `提高和降低` 叠加高 TOS 超标时优先切 `仅降低`，**`v2.3.0` 必须先过 `evaluate_strategy_down_only_floor` 三态托底核算（§5.1 例外 E3b）**：Regime A 直接切；Regime B 切 `仅降低` + 逐词发 `Compensated_Strategy_Base_Bid_Floor` 托底；Regime C 极端低基价阻断本轮切换（排入下期队列 `STRATEGY_SWITCH_LOW_BASE_BLOCK`），先发 Step-1 `Raise_Bid` 分期抬高基价，严禁低基价裸切导致流量腰斩。
- 搜索词展位指纹（`TRAPPED_CORE_HERO` / `FAILED_AT_TOS` / `FAILED_EXTENDED_TEST`）绑定真实 `ad_groups`/`targets` 默认竞价，提权严格过四道门禁（合规与 N-Gram、未达失败测试、非扩量冻结、强相关低 CTR）。

### 7.5 跨活动预算再分配与分时（`budget_reallocation.tsv`）

- **预算再分配**：按 14d → 7d → 30d 边际效率排序，从 `ACOS > 目标 × 1.3` 且非 OOB 活动回收预算（`-25%~-30%`，保底 `$10`），向 OOB 且 `ACOS ≤ 目标` 的高效活动扩容（步长 `≤ +50%`）；遵守单杠杆、缩量防线与多品共享保护。
- **分时 60 单样本门槛与单一真相源铁律（`v2.2.8` 废除 `12:00-23:59` 硬加码）**：全组合近 30d 在跑广告订单 **≥ 60 单**（`daypart_min_orders_30d`）才输出分时调整；所有区间精确写到 `:59`，`dayparting_analysis.tsv`、`bulk_adjustments.tsv` 与报告 `1.3`/`11` 节共享唯一实盘口径。`PEAK_GOLDEN_HOUR` 锚定 `eval_target_acos` 校准且封顶 Top `≤ 6` 小时（`daypart_boost_max_hours`）；遇扩量冻结、在跑 ACOS `> 1.05×目标`、高退货 `refund_lv1`、`DEFEND`、缩量、`budget_util ≥ 85%` 或 `daypart_boost_enabled=false` 时**强制抑制 `Dayparting_Boost`**（表内标 `boost suppressed`，早竭段仍保留 `Dayparting_Budget_Pacing`）；全部门禁通过时才输出温和 **`+10%~+15%`**（仅限非锁/非冷却高投产 SP 活动）；流血段 `-25%~-30%`（缩量 `-15%~-20%`，凌晨硬上限 `≤ 35%`）；严禁脱离 24h 实盘笼统写“维持/沿用原模板”。
- **分时良性豁免**：必须同时满足 `ord_7d > 0`、`acos_7d ≤ 目标 × 1.35` 且 `ΔCPC ≤ +25%` 才豁免降价。

### 7.6 西柚双轨五阶矩阵（单杠杆合规版）

前置保护：`SP #1` 且高 TOS 份额禁止继续提价（转 `Defensive_Dominance_Maintain`）；`SP #1~#3` 曝光回落转 `Top_Rank_Cooldown_Hold`；扩量冻结态（`STOP_LOSS`/估算 COGS）冻结 Tier 2 冲刺；自然位 `OR ≤ 20` 且有单的词下滑 `≥ 4` 名触发 `Rank_Slide_Protection_Hold`。

| 层级 | 条件 | 单杠杆合规动作（每期只动一个杠杆） |
|---|---|---|
| Tier 1 王者守位 | `OR 1~3` | 禁止盲关广告。ACOS ≤ 目标 × 1.15 → 守流；ACOS > 目标 × 1.2 → **本期先降基础竞价 `15%~20%`**，3~5 天观察总单量（跌 `≥ 15%` 立即回调），下期再视专属仓情况压 TOS |
| Tier 2 临界冲刺 | `OR 4~15` | 非 `SP #1`、非冻结、`CVR_adj ≥ 5%` 或有单且 ACOS 受控 → **本期先提基础竞价 `+15%~+20%`**，下期确认效果后再在专属仓加 TOS（目标 `60%~75%`） |
| Tier 3 腰部攻坚 | `OR 16~50` | 转化优异 → 隔离进精准仓冲首页；高耗无转化 → 柔性降价 `-15%~-20%` |
| Tier 4 自然脱节 | `OR > 50` 或未上榜且 `SP ≤ 10` | 严禁高溢价抢顶展；降价控频并联动第 9 节补埋词 |
| Tier 5 自然盲区 | `OR ≤ 45`（或 `≤ 60` 高流量）、强相关、无在跑广告 | 按倒推起步基础竞价纳入精准仓补盲（`xydc_blindspot_opportunities.tsv`） |

### 7.7 搜索词、否定与两阶段移词

- 意图分桶 + N-Gram 出血词根词组否定（TCPA/CVR 缩放阈值，P0 零冷静期，保护核心功能词根、非精准仓在投关键词词干/单复数及已标记观察的直接带单冲突词；纯间接零直接单词根否定须同时满足 `total_acos > 1.25×目标` 或 `spend ≥ max($25, 2.5×TCPA)` 防误杀健康平价变体词根）。
- **带单冲突搜索词数据优先保护与僵尸否定清零（`v2.3.1`）**：非 Level 0 搜索词与在投词只要带单且未证伪（含低样本健康直接单与低样本纯间接变体单），严禁秒发 `Negative_Exact`/`Pause_Keyword`，统一写入只读 `conflict_converting_watch.tsv`（4 态处置：`TAG_WATCH_KEEP_IN_SOURCE` / `PROBED_TO_EXACT` / `DEFERRED_TO_EXACT_PROBE_WATCH` / `WATCH_INDIRECT_VARIANT_HALO`，遥测见 `summary.txt` `v2_mismatch_data_first_watch`）；`§11.7b` 仅将 `LEVEL_0_POLICY` 设为无条件 P0，对历史未执行的非 Level 0 `Negative_Exact`/`Negative_Phrase` 及 `Pause_Keyword` 逐条复核实时 30d 活数据（`st_live_by_camp_q`），数据健康、未达证伪门槛或已滚出 30d 窗口（0 点击/花费）一律显式销账 `SUPERSEDED_BY_DATA` 并刷新存续条目的实时指标。
- **单复数/标点近义精确否定防自锁铁律（P0 硬红线）**：亚马逊 Exact Match 与 Negative Exact Match 对**单复数（`coffee grinder` ↔ `coffee grinders`、`spice grinder` ↔ `spices grinder`、`seed grinder` ↔ `seeds grinder`）、连字符（`coffee-grinder`）、撇号/标点（`coffee grinder'`）及近义词形视为同一词组**；在同一活动/广告组内对在投关键词的单复数或标点近义搜索词添加 `Negative_Exact` 会直接**把该在投关键词的曝光锁死归零**！系统在生成端（Branch B/C/C-else、N-Gram）、继承端（§11.7b）与冲突仲裁端（`resolve_entity_action_conflicts`）全链路强制拦截自锁否定；同时 `audit_active_negatives` 反向体检若发现后台已存在同活动自锁否定，立即标记 `SELF_BLOCKING_NEGATIVE` 并输出 `Remove_Negative`（且禁止对自锁断流词误触发 `Probe_Bid_Recovery`）。
- **两阶段移词、三层+1.5层业务校验、容量闸门与目标仓 CPC 锚点（`v2.2.8` + `v2.3.0` 升级）**：① **三层+1.5层收割与孤儿词复活校验 (`evaluate_harvest_three_layer_gate`)**：强制以未膨胀的 `base_target_acos`（禁止套用 `PEAK × 1.2`）核算：L1 严禁把 SB/SBV/SD(14d) 无 SP 直接转化证明硬搬进 SP 精准仓；**L1.5 全组合跨活动真实表现（`L15_PORTFOLIO_QUERY_INEFFICIENT`，`v2.3.0`）** 穿透核验全组合跨活动累计花费/点击/直接单/真实 ACOS（SP `> 1.25×` / 全渠道 `> 1.35×`）与平滑 `CVR_adj`，拦截单活动 1 单幸存者偏差与多仓分散失血（覆盖 `audit_active_negatives` Case B/C、Branch D 与 `§11.7b`）；L2 按词群/主题仓聚合对比 SP 效率（收紧 `disc_inefficient` 至 `orig_orders ≤ 1`），叠加可选周缓存西柚 `get_keyword_info` 市场 CVR 与 `avg_price` / `term_market_price` 的 **大泛词/价格带错配拦截（`L2_BROAD_GENERIC_PRICE_MISMATCH`：`本品价 ≥ 市场价 × 1.50` 或高客单/大泛词高点击低 CVR 阻断）**；L3 自然位已前 5（`OR ≤ 5`）且自然占比 `≥ 65%`、无滑坡且低价发现/SBV 已盈利覆盖时免开高价 SP 精准，同步净化 `xydc_blindspot_opportunities.tsv` 并在 `§11.7b` 复跑门禁 + `14d` TTL 销账防僵尸继承；② **新精准仓容量/预算闸门 (`enforce_harvest_campaign_capacity`)**：按 `5` 点击/词/天预算核验，新仓 `≤3d` 上限 `min(预算容量, 3)`、预热 `4~14d` 上限 `5`、成熟单轮 `≤5`、OOB 禁塞，溢出按优先级排入 `next_cycle_queue.tsv`（`HARVEST_CAPACITY_CAP`）；③ **复活定锚 (`calc_dynamic_migration_bid`)**：目标精准仓自身盈利出单（`prior_orders ≥ 2` 且 `prior_acos ≤ 1.15×目标`，或 `≥5` 单且 `≤1.25×目标`）优先取目标仓更低 CPC（跨类型 SBV 强制优先）；④ **防误否闭环与补丁 A 二阶段双门禁（`v2.3.0`）**：跳过收割的 `OR ≤ 25` 核心词与已有活跃精准承接词绝不滑落进早产 `Negative_Exact`，`Lower_Bid` 不自动升级为否定；第 2 阶段源仓隔离仅限 `SP → SP` 非精准仓（按 `≥80%` 精准结构判定），且须同时满足**源仓花费 `≥ max($5, 0.35 × TCPA)`** 与**目标精准词近 3d 在跑（`not has_zero_recent_traffic`、`imp_3d ≥ 50` 或无 3d 时 `imp_7d ≥ 100`）+ 首页占位（`sp_rank ≤ 48` 或强 3d 放量出单证明）**，`§11.7b` 继承复验不通过即销账 `SUPERSEDED_BY_DATA`。
- **品牌光环 / 跨品间接出单全链路防护（`v2.2.8`）**：SP 纯间接（`direct==0, indirect>0`）或 SB/SBV 跨品光环疑似一律拦截收割/复活/孤儿/盲区/提权；SP 混合高比例间接单细分为 **`HIGH_INDIRECT_DOMINATED`**（`≥50%` 间接占比且直接 ACOS 差或 `indirect_aov` 偏离本品价格带）与 **`MIXED_INDIRECT_WATCH`**（`≥35%` 健康变体观测）——高间接主导词阻断 `Elevate_To_TOS`/`Boost_Ascender_TOS`/`Increase_Budget`/加 TOS 提权、按直接单重算保本竞价、标注 `[间接出单陷阱]` + `indirect_halo_audit.tsv` 并给出“不提权重 / 按直接单重算 / 迁至实际成交 ASIN 组合”三步建议；`is_not_patterns` 优先级高于自有品牌词。
- 同步 SP/SB/SD 静态否定（`v2.2.1` 接入 5 个新接口 `ad_sp_negative_keyword_profile_list` / `ad_sp_negative_target_profile_list` / `ad_sb_negative_keyword_profile_list` / `ad_sb_negative_target_profile_list` / `ad_sd_negative_target_profile_list`，原 `ad_sp_negative_target_list` 与 `ad_hsa_negative_*` 保留 `DEPRECATED` 留档），融合 `search_terms.json` 与操作日志 100% 去重；严格区分**活动级否定**（`negative_level="活动层级"` / `ad_group_id="0"`，作用于该活动全部广告组）与**广告组级否定**（`negative_level="组层级"`，精准匹配同 `ad_group_id`），执行含 `SELF_BLOCKING_NEGATIVE` 与 `SAFE_INDIRECT_HALO_NEGATIVE` 的六态否定审计，并在 `meta.json["static_negatives_meta"]` 如实透传 `recordsFiltered` 与截断状态。

### 7.8 熔断、观察期与台账闭环

- **休克熔断**：近 3d 日均曝光跌 `≥ 70%` 且 0 单，先依次排除 5 类假休克（断货/低库存、主动暂停/否定、首屏 `SP #1~#3`、秒杀/大促后冷却、全类目季节性回落），确诊后按倒推公式回踩，严格隔离 `entity_field`。
- **台账与动作全元数据**：每条建议自动附带 `lever_type`、`planned_path`、`expected_effect`、`verify_date`、`rollback_rule`（输出至 `action_plan_details.tsv`、`next_cycle_queue.tsv` 并持久化至 `db/ledger/` 与 `db/entity_memory/`，100% 兼容历史旧台账/旧记忆文件）。

### 7.9 大促模式 `PEAK` 与 T-0 实时退出（`v2.3.0`）

- **预热期 (`PRE_HEAT`，大促前 7~14 天)**：仅对已验证出单词小步加码、提前评估预算上限，不做结构性大改；库存不足时不加码。
- **大促当天 (`PEAK_DAY`)**：ACOS 容忍度放宽至 `目标 × 1.20`；优先盯 OOB 与核心精准/Tier 2 词预算；**禁止非 P0 常规否定与降价**（仅允许违禁、`IS NOT` 与极端熔断）。
- **T-0 当日结束 / 刚结束自动退出（`v2.3.0` #2c）**：`fetch_ads_bundle.py` 将促销查询扩至 `mkt_today (T-0)`，解析 `sec_kill_records` 与 `promotional_listing_records` 完整 `promotionEndTime`/`originStatus` 并核验实时 `listing.json` 价格恢复（`≥ 1.03 × deal_price`）；支持 `--deal-end-date` / `--deal-ended` 与 `rules.json["deal_end_date"]`。命中 4 路结束条件任一即自动脱离 `PEAK_DAY`（标 `DEAL_ENDING_TODAY`/`DEAL_JUST_ENDED`）切入 `POST_COOLDOWN`，立即归零 `×1.20` 宽松并恢复非 P0 否定与控费（保留 `block_shock_recovery=True`；报告滞留 `PEAK_DAY` 触发 `REPORT_STALE_PEAK_DAY_ON_ENDED_DEAL`）。
- **大促后 (`POST_COOLDOWN`，大促后 10~14 天)**：自动置入 `CONF_PEAK_POST_COOLDOWN` 并屏蔽休克回踩 (`block_shock_recovery`)，按 §5.2 步长平滑回收大促加码；扩量冻结 (`freeze_expansion`) 仅限前 `post_cooldown_freeze_days`（默认 `5` 天），促后满 `6` 天且切出纯净独立切片（`post_deal_analysis.tsv`）后即恢复正常平销优化。

### 7.10 结构治理与 SB/SBV/SD 独立体检

- **死活动五步重生**：归档老活动 → 提纯 `IS` 出单词 → 预置出血词根与 `IS NOT` 否定 → 倒推起步竞价 → 1~3 词精准仓密集监控 3~5 天。
- **碎片化孤岛合并豁免**：投放词 `≤ 2`、30d `≤ 1` 单且低效的启用 SP 活动可并入主精准仓后归档；**硬豁免**：上线 `< 21` 天新活动、核心词作战表专属精准仓（`1~3` 词且 `≥80%` 精准结构）、跨品共享品牌活动、`LAUNCH` / `PEAK` / 缩量防线期间——彻底杜绝“刚建单词仓又被合并”的死循环。
- **SB/SBV/SD 独立体检 (`brand_display_health.tsv`)**：独立按 14 天归因核算（绝不与 SP 7d ACOS 直比），逐项检查品牌词防守覆盖、SBV 对核心词作战表覆盖率、新客指标 NTB（接口未返回标 `DATA_MISSING: NTB`）及跨组合多品共享保护 (`is_shared_multi_asin_campaign`)。

---

## 8. 必做流程

连接与参数见 [references/mcp-connection.md](references/mcp-connection.md) 与 [references/tool-params.md](references/tool-params.md)；方法论细则见 [references/analysis-framework.md](references/analysis-framework.md)；成稿模板见 [references/report-template.md](references/report-template.md)。

1. **接通双 MCP**：按优先级读取 `LINGXING_MCP_KEY` → `~/.gemini/config/mcp_config.json` → `~/.codex/config.toml`；同步校验 `xydc-mcp`。连不上时指导配置，绝不拿旧数据冒充。
2. **定位组合工作区**：根目录 `<WORKSPACE_DIR>/<广告组合名>/`（默认 `./lingxing-ads/<广告组合名>/`，可通过环境变量 `LINGXING_ADS_WORKSPACE` 或 `--base-dir` 指定）；不存在则初始化 `outputs/`、`db/{daily_records,ledger,snapshots,expectations,entity_memory}/`、`work/lx-ads/`、`README.md`。
3. **一键取数与全量分析**：
   ```bash
   python ~/.gemini/config/skills/lingxing-ads-playbook/scripts/run_portfolio_audit.py \
       --portfolio <广告组合名> --asin <ASIN> --country <US|UK|DE> --shop <SHOP> \
       [--mode AUTO|LAUNCH|GROWTH|PROFIT|DEFEND|STOP_LOSS|CLEARANCE] [--peak|--no-peak] \
       [--deal-end-date YYYY-MM-DD] [--deal-ended] \
       [--rules <rules.json>] [--target-acos <float>] [--concurrency 1]
   ```
   脚本自动向下兼容既有 `db/` 全部历史快照、台账、预期与实体记忆文件。
4. **对账上期 → 阶段定标 → 作战表 → 全量诊断**：核验 `summary.txt`（含 `v2_mismatch_data_first_watch`）、`macro_scorecard.tsv`、`post_deal_analysis.tsv`（促后如有）、`core_keyword_battlecard.tsv`、`budget_reallocation.tsv`、`brand_display_health.tsv`、`conflict_converting_watch.tsv`（如有带单冲突观察词）、`action_plan_details.tsv`、`next_cycle_queue.tsv`、`ledger_calibration.json` 与 `bulk_adjustments.tsv`。
5. **成稿、三方对齐与 Agent 交付前反盲信五维自检（`v2.3.0` + `v2.3.1` 必做）**：先定第 4 节总表，再把完全一致的数值逐字写入第 5 节与 `bulk_adjustments.tsv`（全部启用活动逐一覆盖）。**Agent 严禁充当脚本输出的机械复读机**，定稿前必须独立核验以下 5 项高危盲区（发现脚本与商业常识或活数据冲突时必须查明并修正/显式说明）：
   - ① **T-0 大促边界与促后纯净切片**：核查 `deal_info.json` 的 `promotionEndTime`、实时售价是否已恢复、促后独立切片 `post_deal_analysis.tsv` 与三轨保本（防已结束 Deal 滞留 `PEAK_DAY`、大促+平销混均值定目标或促销/MCF 失真误判 `STOP_LOSS`）；
   - ② **人工拆仓与 ROS/PP 专位定位**：核查近 14d `sp_change_op_logs.json`、活动命名与 `real_placements_7d` vs `30d`，确认未向 7d 顶部失血、近期人工拆仓或专吃 ROS/PP 的活动盲目拉高 TOS 或砍杀盈利展位；
   - ③ **孤儿/复活词跨活动真实投产与带单冲突防误否**：对每条 `Unpause_Keyword` / `Harvest_To_Exact` 交叉核验全组合跨活动累计花费/点击/直接单/真实 ACOS（按常态 `base_target_acos`）及价格带匹配度，拦截单仓 1 单幸存者与高价打低价大泛词；同时核查每条非 Level 0 `Negative_Exact` / `Pause_Keyword` 与 `conflict_converting_watch.tsv`，确认零健康/低样本带单词（含 `1~4` 点击 `1` 单低花费词与已滚出 30d 的僵尸继承否词）被误否，且 Level 0 违禁词 100% P0 拦截；
   - ④ **低基价切策略安全与实体级落地**：对所有 `提高和降低 → 仅降低` 活动验算各承接词切后 `基础竞价 × (1 + TOS%)` 是否跌破近期 CPC 的 `80%~85%`（核对 Regime A/B/C 与 E3b/分步路径），并抽查竞价指令确认有独立设价词的活动全部落到单词/单 ASIN、零偷懒 `CampaignDefaultBid`；
   - ⑤ **改后近期轨迹 vs 30d 旧账偏差**：对照 14d 操作日志与 `14d/7d/3d` 切片，排查是否有刚重启/降价转好（含 1 单低 ACOS 恢复或 3d 盈利放量）被 30d 旧账误砍，以及 30d 均值达标但近 14d/7d 持续恶化漏判的词。
6. **强制硬门禁校验并自动渲染 HTML 驾驶舱**：运行 §9.3 标准命令 `validate_playbook_report.py ... --strict-goal-card --render-html` 直至 `[PASS]` 并自动产出同名离线单文件 `.html`（默认 100% 全宽、聚焦第 5 章实操卡片、保留完整 13 章），随后按 §9.1 在对话窗同步交付 `.md` 与 `.html` 完整路径。

---

## 9. 交付规范

### 9.1 对话窗口 5 段式摘要

1. **阶段与盘面结论**：本期模式（及 `PEAK` 相位）+ 一句话定性；7d 环比日均销额（促后如有则并列纯净促后切片）、日均贡献利润、总单量、自然单占比、TACOS、三轨保本 → 目标 ACOS/TACOS/TCPA、可售天数与库龄、外部干扰、上期目标卡达成情况。
2. **3~5 个核心病灶**（数据 + 商业因果），直指利润黑洞或核心词自然位瓶颈。
3. **按顺位行动指南**（每条写明实体 + 改前 → 改后纯美元值 + 理由 + 验证点/回滚条件）：P0 止血消雷 → P1 策略/溢价/预算再分配（注明单杠杆锁与多期 `planned_path`）→ P2 基础竞价与分时基准同步 → P3 收割/复活/盲区拓词 → **今日不碰清单** → **下期队列**（变更预算或单杠杆顺延项）。
4. **2~3 天熔断巡检点 + 7 天目标卡验收线**（日均销额地板、自然单占比、TACOS、核心词目标 OR）。
5. **交付物完整路径（须同时交付 `.md` 手册、同名 `.html` 交互式驾驶舱与批量表路径）+ `validate_playbook_report.py --strict-goal-card --render-html` `[PASS]` 与 `[HTML] Rendered` 确认**。

### 9.2 落盘 13 节手册（`## 0` ~ `## 12`，含必选 `### 0.0`，结构零删减）

严格遵循 [references/report-template.md](references/report-template.md)：
- 报告头 + **首屏复核速览卡**（含阶段模式、PEAK、TCPA、全局变更预算占用率）；
- `## 0`（`0.0 阶段模式与本期目标卡`、`0.1`、`0.2`、`0.3`、`0.4`）→ `## 1`（`1.1`~`1.9.3`，含 `1.5` 核心词作战表）→ `## 2`（`2.1` 含预期/验证/回滚与 §10 校准率、`2.2`）→ `## 3`（含多期路径与红线）→ `## 4`（唯一真相总表）→ `## 5`（全活动逐一展开 + 预算再分配 + SB/SBV/SD 独立体检，四行卡片末行附 `验证：…；回滚：…`）→ `## 6` → `## 7` → `## 8` → `## 9` → `## 10` → `## 11`（含下期队列）→ `## 12`（全套带时间戳 TSV/JSON 索引）。
- **配套离线 HTML 调价驾驶舱（v2.2.5+ 必交付，v2.3.1 升级）**：通过 §9.3 `validate_playbook_report.py --strict-goal-card --render-html` 校验 `[PASS]` 时自动调用 `scripts/render_html_report.py` 关联同时间戳 `bulk-adjustments.tsv` / `action-plan-details.tsv` / `macro-scorecard.json` 及可选 `conflict_converting_watch.tsv`（`*-conflict-converting-watch-*.tsv`）生成同名 `.html`（默认全屏宽 + 居中宽开关，完整显示 `30d $X.XX · Y点Z单` 微标并在对应活动卡片内渲染只读 `👁 冲突观察 ×N` 抽屉，与可勾选批量动作严格隔离；规范见 [references/report-template.html](references/report-template.html)；严禁替代 13 节 `.md` 原稿及校验门禁）。

### 9.3 交付硬门禁（不参与动作裁决）

- 第 4 节、第 5 节与 `bulk_adjustments.tsv` 三方 100% 一致，且已完成 §8 第 5 步五维反盲信业务自检；`bulk_adjustments.tsv` 严格 7 列、无制表符污染、竞价与预算（含 `Probe_Conflict_To_Exact` 与 `Compensated_Strategy_Base_Bid_Floor`）为纯美元绝对值、零同实体冲突、零单杠杆违规、**零孤立例外动作（`BULK_ORPHAN_EXEMPT_ACTION`，覆盖 E3 与 `Placement_*` 配对及 E3b 与 `Update_Bidding_Strategy → 仅降低` 配对）**、**零偷懒默认竞价替代独立设价词（`BULK_LAZY_DEFAULT_BID_OVERRIDE`）**、零超步长溢价跳变、零违禁正向词（`v2_policy.DEFAULT_RESTRICTED_TERMS` 同源）、**零自锁否定（`BULK_NEGATIVE_BLOCKS_ACTIVE_KEYWORD`）**、**零误否健康或低样本带单词（`BULK_NEGATE_HEALTHY_CONVERTING_TERM`，豁免 Level 0 违禁词、二阶段移词闭环隔离、0 单及已证伪高耗亏损词；带单冲突观察词统一走只读伴随表 `conflict_converting_watch.tsv`）**、**零纯间接光环收割/复活/提权（`BULK_HARVEST_PURE_INDIRECT_HALO`）**、**零无 SP 证明 SBV→SP 硬收割（`BULK_CROSS_TYPE_SBV_HARVEST`）**、**零分时限流或加码口径打架（`BULK_DAYPARTING_*` / `REPORT_DAYPARTING_THROTTLE_CONFLICT` / `REPORT_DAYPARTING_BOOST_CONFLICT` / `REPORT_UNVERIFIED_LEGACY_TEMPLATE_KEEP`）**、**零已结束大促滞留 `PEAK_DAY`（`REPORT_STALE_PEAK_DAY_ON_ENDED_DEAL`）**、**零保本失真遗漏常态保本披露（`REPORT_MISSING_NORMALIZED_BE`）**。
- 交付前必跑标准校验与自动 HTML 渲染命令直至返回码 `0`（`[PASS]` 即自动产出同名 `.html`；不传 `--render-html` 时严格只读）：
  ```bash
  python ~/.gemini/config/skills/lingxing-ads-playbook/scripts/validate_playbook_report.py \
      --report <手册路径> --analysis-dir <analysis目录> --bulk-tsv <批量表路径> --strict-goal-card --render-html [--rules <rules.json>]
  ```
  （审计历史 v1 旧报告时可去掉 `--strict-goal-card --render-html` 并附加 `--legacy-v1` 保持只读兼容；新产出 v2.2.5+ 手册必带 `--strict-goal-card --render-html`，且对话窗须同步交付 `.md` 与 `.html` 完整路径。）
- 所有输出写入组合 `outputs/`，文件名带 `YYYYMMDD-HHmmss`，禁止覆盖历史文件。

### 9.4 安全底线

- 默认只读，只输出手册与批量表；仅当用户明确要求写后台时才调用写接口，且执行前须列出完整变更清单请用户确认（暂停/归档活动、单次预算变动 `> 30%` 需二次确认）。
- 永不打印或回显 `X-Mcp-Key`、西柚 Token、Open API Secret 或任何认证凭据。

---

## 10. 持续校准

- 脚本每次运行通过 `v2_policy.compute_ledger_calibration` 按动作类型（降价、提价、溢价调整、预算调整、竞价策略、暂停/状态）汇总历史台账的预期达成率并输出 `ledger_calibration.json`。
- 任一动作类型累计追踪 `≥ 3` 笔且达成率 `< 50%` 时，在 `summary.txt` 与报告 `### 2.1` 显式提出 `rules.json` 参数校准建议（需人工确认后写入）。

---

## 附录：可配置参数与脚本实现契约

为完整保留所有规则且保持主手册清晰可读，原附录 A（`rules.json` / `product_rules.json` 全部可配置参数，含 `v2.3.0` 新增 21 项与 `v2.3.1` 新增 3 项带单冲突数据优先参数及 CLI 标志，完整对照 [references/product-rules-template.json](references/product-rules-template.json)）与原附录 B（脚本底层实现契约、17 列 `conflict_converting_watch.tsv` 契约及 `v2.3.0` / `v2.3.1` 全部校验器硬门禁码总表）已 100% 无损迁移至独立参考文档：

- **[references/config-and-contracts.md](references/config-and-contracts.md)**（附录 A：可配置参数全量参考；附录 B：脚本实现契约与校验器门禁码）
