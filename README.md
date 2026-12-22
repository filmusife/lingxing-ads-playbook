# lingxing-ads-playbook (v2.3.1)

亚马逊广告全链路智能诊断与实操调优 Skill（v2 阶段驱动 · 利润约束 · 自然排名导向）：深度融合 **领星 OpenMCP (`LingXing-MCP`)** 多时间切片活数据（30d/14d/7d/3d 及大促后独立纯净切片、真实 30d/7d 四展位报表、订单级三轨财务保本、全域业务报告流量与 14d 后台操作审计日志）与 **西柚洞察 (`xydc-mcp`)** 全域搜索情报（自然位 vs 广告位排名、本品与竞品 7d 自然/广告流量护城河、父体四渠道占比、14d 收录词数趋势、大小类 BSR 走势、每日秒杀/价格轨迹及可选周缓存词级市场 CVR/均价 `get_keyword_info`），先定产品阶段与经营目标，再执行 **T-0 促销结束实时退出与促后独立分析、三轨保本纠偏、TCPA/CVR 动态缩放、带单冲突词「数据优先」保护（`conflict_converting_watch.tsv`）、7d 展位失血与专位/拆仓保护、全组合孤儿词/大泛词门禁、切仅降低三态托底（例外 E3b）、实体级逐词竞价优先（禁偷懒 `CampaignDefaultBid`）、改后主窗口剥离 30d 旧账与北极星预期闭环对账**，输出完整 **13 节（`## 0` ~ `## 12`，含必选 `0.0` 阶段目标卡）专业操盘手册**、**离线单文件 HTML 调价驾驶舱**与 **零冲突可直接上传的 7 列批量操作表**。

本仓库仅包含 Skill 源代码、诊断框架与模版规范，**绝不包含**：
- 任何真实的领星 MCP Key / 西柚洞察 Token / Open API Secret / 认证凭据
- 任何特定店铺的私有数据、真实销售额、真实采购成本或历史快照
- 任何本地运行产物（`work/`、`db/`、`outputs/` 均已被 `.gitignore` 严格忽略）

---

## 核心特性

1. **北极星总览预期闭环、大促后独立切片与三轨财务保本 (`macro_scorecard.tsv` & `post_deal_analysis.tsv`)**：
   - 自动按日追踪全店真实美元销售额、总单量、自然单量与占比、真实全店 TACOS、访客 Sessions、购物车率与小类 BSR，逐期核验是否达成上期持久化预期 (`db/expectations/`)；
   - **`v2.3.0` 大促 T-0 退出与促后反均值失真**：解析 `promotionEndTime` + 实时 `listing.json` 价格恢复（支持 `--deal-end-date` / `--deal-ended`），Deal 当日/刚结束自动退出 `PEAK_DAY` 切入 `POST_COOLDOWN`（冻结扩量限前 5 天），同步切分 `in_deal`/`post_deal`/`non_deal` 与可选 `*_post_deal.json`，将 `next_7d_expectations` 与 `CVR_base` 锚定纯净促后切片；三轨保本（30d 全口径 / 剔除已结束促销与 MCF 的常态保本 `normalized_break_even_acos` / 乐观边际）拯救被大促或测评扭曲误判 `STOP_LOSS` 的健康 SKU；
   - 前置剥离断货、低库存、购物车丢失、日常涨价、秒杀结束降温、大促后 10~14 天回落（`CONF_PEAK_POST_COOLDOWN`）与 Listing 文案改动 7 类非广告干扰；一旦监测到砍广告引发大盘单量萎缩，立即激活 `VELOCITY_SHRINKAGE_ALERT` 缩量防线。
2. **西柚洞察 (`xydc-mcp`) 六接口 + 可选周缓存词级市场 CVR/均价协同**：
   - 接入 `get_asin_keywords`、`get_asin_traffic`、`get_parent_asin_ad_overview`、`get_asin_keyword_count_trends`、`get_asin_bsr_trends`、`get_asin_info_trends` 及可选周缓存 `get_keyword_info`（`≤ 12` 词，含 `market_cvr` 与 `avg_price`，严禁 500 积分高耗接口）；
   - 构建五阶自然排名 vs 广告排名双轨协同矩阵 (`rank_synergy.tsv`)、竞品 7d 护城河表 (`xydc_competitor_benchmark.tsv`) 以及经过自然前 5 稳占过滤与分批标注的 **Tier 5 自然流量盲区拓词表 (`xydc_blindspot_opportunities.tsv`)**。
3. **多切片双轨保鲜、7d 展位失血/拆仓保护、改后主窗口剥离 30d 旧账与实体级竞价优先**：
   - 同步拉取截至 `T-1` 的 30d / 14d / 7d / 3d 鲜活切片、14d 人工变更日志（`sp_change_op_logs.json`）与真实 30d/7d `TOS / PP / ROS / OFF AMAZON` 全展位表现 (`real_placement_performance.tsv`)；**`v2.3.0`** 联合 7d 展位失血、专属 `ROS`/`PP` 定位与 14d 人工拆仓信号保护展位溢价不被 30d 旧账盲改；
   - **关键词改后窗口切分与 7d 豁免修复**：利用 14d 切片与 14d 重大变动日志剥离改前 30d 旧账，同时捕捉被 30d 均值掩盖的 14d/7d 持续恶化漂移；区分 3d 盈利放量与 3d 失血并保护刚重启/降价 1 单健康恢复词；
   - **实体级竞价优先 + 切仅降低三态托底（例外 E3b）**：有独立设价词的活动严禁偷懒发 `CampaignDefaultBid`（校验码 `BULK_LAZY_DEFAULT_BID_OVERRIDE`）；`提高和降低 → 仅降低` 执行 Regime A/B/C 托底核算（Regime B 配套 E3b `Compensated_Strategy_Base_Bid_Floor`，Regime C 先提基价再切换）。
4. **四级合规防火墙、带单冲突「数据优先」保护、全链路间接单陷阱识别与跨会话实体记忆 (`db/ledger/` & `db/entity_memory/`)**：
   - 区分 `LEVEL_0_POLICY`（入口短路零豁免违禁，哪怕 1 直接单也强制 P0 否定/暂停）与非 Level 0 冲突词：**`v2.3.1` 数据优先保护**确保健康直接带单词与低样本纯间接变体带单词严禁秒发 `Negative_Exact`/`Pause_Keyword`（统一导出 17 列只读 `conflict_converting_watch.tsv` 并在 HTML 驾驶舱渲染只读 `👁 冲突观察 ×N` 抽屉；纯间接词同步禁止收割）；`§11.7b` 实时复核并自动销账历史低样本/健康/已滚出 30d 窗口的僵尸否定；全链路识别 `HIGH_INDIRECT_DOMINATED` 跨品/高间接单陷阱（`indirect_halo_audit.tsv`），阻断误提权并按直接单重算保本竞价；核心出单词自然位下滑 `≥ 4` 名自动触发 `Rank_Slide_Protection_Hold`。
5. **三层+1.5层移词校验、补丁 A 二阶段双门禁、精准仓容量闸门、单一真相源分时调度与零冲突仲裁**：
   - 以 `≥80%` 启用 `EXACT` 关键词作为 SP 精准仓权威结构判定；移词收割与孤儿词复活严格按未膨胀 `base_target_acos` 过 L1/L1.5（全组合跨活动真实 ACOS/CVR）/L2（词群效率 + 市场 CVR + 大泛词/价格带错配拦截）/L3 门禁、目标精准仓自身盈利 CPC 优先定锚、新仓容量闸门与 `§11.7b` 14d TTL 闭环销账；二阶段源仓隔离执行**补丁 A 双门禁**（源仓花费 `≥ max($5, 0.35×TCPA)` + 目标精准 3d 在跑且首页占位）；分时调度锚定 `eval_target_acos` 校准高峰并自动抑制高 ACOS/高退货/OOB 期加码；`validate_playbook_report.py` 强制硬校验（含五维反盲信自检与 `BULK_NEGATE_HEALTHY_CONVERTING_TERM` 等 `v2.3.0`/`v2.3.1` 门禁码）后自动渲染离线 `.html` 驾驶舱。
6. **完整 13 节 (`## 0` ~ `## 12`) 高信息密度手册交付**：
   - 严格保持 `## 0` 产品对标与财务北极星底线 → `## 1` 多窗口大盘与西柚全域双轨协同 → `## 2` 历史调控台账对账 → `## 3` 执行时序 → `## 4` 位置溢价一套数总表 → `## 5` 全活动分仓逐词四行卡片 → `## 6` 目标架构 → `## 7` 否定词全生命周期 → `## 8` 因果逻辑 → `## 9` Listing 协同 → `## 10` 熔断与 7 天量化验收 → `## 11` 今日可勾选清单 → `## 12` 配套批量表索引。

---

## 安装与配置

### 1. 安装路径
放置于 `~/.gemini/config/skills/lingxing-ads-playbook`（Windows 为 `%USERPROFILE%\.gemini\config\skills\lingxing-ads-playbook`）。

### 2. MCP 配置 (`~/.gemini/config/mcp_config.json`)
同时配置 `lingxing-mcp`（`headers.X-Mcp-Key`）与 `xydc-mcp`（详见 `references/mcp-connection.md`）。

---

## 使用方法

提供 ASIN 与国家/站点后触发 `/lingxing-ads` 或 `/广告调整`，或运行一体化广告组合调度脚本：

```bash
# 一键完成组合工作区建档、领星+西柚双引擎取数、全量分析与跨期对账：
python ~/.gemini/config/skills/lingxing-ads-playbook/scripts/run_portfolio_audit.py \
    --portfolio <广告组合名> --asin <ASIN> --country <US|UK|DE> --shop <SHOP_ALIAS> \
    [--mode AUTO|LAUNCH|GROWTH|PROFIT|DEFEND|STOP_LOSS|CLEARANCE] [--peak|--no-peak] \
    [--deal-end-date YYYY-MM-DD] [--deal-ended] [--rules <rules.json>]
```

---

## 目录结构

```
lingxing-ads-playbook/
├── SKILL.md                          # v2.3.1 阶段驱动决策框架（§0~§10 + 反盲信五维自检 + 带单冲突数据优先保护 + 附录指针）
├── README.md                         # 仓库说明与部署使用指南
├── CHANGELOG.md                      # 版本演进与校准变更日志
├── agents/
│   └── openai.yaml                   # LingXing-MCP + xydc-mcp 双引擎依赖声明
├── references/
│   ├── analysis-framework.md         # 全量深度分析框架（含 §19 分时、§40 v2 引擎、§41 v2.3.0/v2.3.1 实战纠偏与带单冲突数据优先体系）
│   ├── config-and-contracts.md       # 附录 A 全量可配置参数（含 v2.3.0 +21 / v2.3.1 +3）与附录 B 脚本契约/17列观察表/门禁码总表
│   ├── hypothesis-registry.md        # 规则演进假设登记与校准追踪台账
│   ├── mcp-connection.md             # 领星 MCP 与西柚洞察 MCP 连接与鉴权规范
│   ├── mcp_capability_snapshot.json  # 领星 + 西柚 MCP 实测能力快照基线
│   ├── product-rules-template.json   # v2.3.1 全品类通用规则与附录 A 参数覆盖模板（向下兼容旧版）
│   ├── report-template.html          # 离线单文件交互式 HTML 调价驾驶舱设计规范与模板
│   ├── report-template.md            # 13 节（## 0 ~ ## 12，含必选 ### 0.0 阶段目标卡与三轨保本/促后切片/带单冲突观察）全量深度手册模板
│   └── tool-params.md                # 领星 MCP 与西柚洞察接口参数与避坑指南
└── scripts/
    ├── v2_policy.py                  # v2.3.1 核心策略引擎（含带单冲突数据优先门禁 evaluate_mismatch_term_data_gate、PEAK T-0 退出、常态保本、7d 展位、E3b 托底、改后窗口）
    ├── run_portfolio_audit.py        # 广告组合专属工作区一键调度入口（支持 --mode / --peak / --no-peak / --deal-end-date / --deal-ended）
    ├── fetch_ads_bundle.py           # 领星多窗口切片（30d/14d/7d/3d + 可选 post_deal）+ 真实四展位 + 14d 手动变更日志 + T-0 促销探测 + 西柚 6+1 接口取数器
    ├── analyze_ads_bundle.py         # 智能分析引擎（100% 兼容历史 db/，输出 conflict_converting_watch.tsv、post_deal_analysis.tsv、三轨保本、逐词展开 7 列批量表及配套计划表）
    ├── validate_playbook_report.py   # 交付前硬门禁校验脚本（含 BULK_NEGATE_HEALTHY_CONVERTING_TERM / BULK_LAZY_DEFAULT_BID_OVERRIDE / E3+E3b 配对 / 已结束大促滞留 / 缺失常态保本及 --render-html）
    ├── render_html_report.py         # 零外部依赖离线单文件 HTML 调价驾驶舱渲染器（含 30d $X·Y点Z单微标修复、只读 👁 冲突观察抽屉、E3b / 间接单陷阱 / 容量校验徽章）
    ├── lx_client.py                  # 领星 OpenMCP JSON-RPC 客户端
    └── xydc_client.py                # 西柚洞察 (xydc-mcp) 6+1 接口客户端（含周缓存 get_keyword_info 市场 CVR 与 avg_price）
```

---

## 许可证

MIT License
