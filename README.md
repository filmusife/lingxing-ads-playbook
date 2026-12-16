# lingxing-ads-playbook (v2.2.8)

亚马逊广告全链路智能诊断与实操调优 Skill（v2 阶段驱动 · 利润约束 · 自然排名导向）：深度融合 **领星 OpenMCP (`LingXing-MCP`)** 多时间切片活数据（30d/14d/7d/3d 切片、真实四展位报表、订单级财务毛利、全域业务报告流量与后台操作审计日志）与 **西柚洞察 (`xydc-mcp`)** 全域搜索情报（自然位 vs 广告位排名、本品与竞品 7d 自然/广告流量护城河、父体四渠道占比、14d 收录词数趋势、大小类 BSR 走势、每日秒杀/价格轨迹及可选周缓存词级市场 CVR `get_keyword_info`），先定产品阶段与经营目标，再执行 **TCPA/CVR 动态缩放、按杠杆分级冷却与快速止损熔断、双向单杠杆变更纪律、精准仓容量闸门、三层移词校验与北极星预期闭环对账**，输出完整 **13 节（`## 0` ~ `## 12`，含必选 `0.0` 阶段目标卡）专业操盘手册**、**离线单文件 HTML 调价驾驶舱**与 **零冲突可直接上传的 7 列批量操作表**。

本仓库仅包含 Skill 源代码、诊断框架与模版规范，**绝不包含**：
- 任何真实的领星 MCP Key / 西柚洞察 Token / Open API Secret / 认证凭据
- 任何特定店铺的私有数据、真实销售额、真实采购成本或历史快照
- 任何本地运行产物（`work/`、`db/`、`outputs/` 均已被 `.gitignore` 严格忽略）

---

## 核心特性

1. **北极星总览预期闭环与外部干扰剥离 (`macro_scorecard.tsv`)**：
   - 自动按日追踪全店真实美元销售额、总单量、自然单量与占比、真实全店 TACOS、访客 Sessions、购物车率与小类 BSR，逐期核验是否达成上期持久化预期 (`db/expectations/`)；
   - 前置剥离断货、低库存、购物车丢失、日常涨价、秒杀结束降温、大促后 10~14 天回落（`CONF_PEAK_POST_COOLDOWN`）与 Listing 文案改动 7 类非广告干扰；一旦监测到砍广告引发大盘单量萎缩，立即激活 `VELOCITY_SHRINKAGE_ALERT` 缩量防线。
2. **西柚洞察 (`xydc-mcp`) 六接口 + 可选周缓存词级市场 CVR 协同**：
   - 接入 `get_asin_keywords`、`get_asin_traffic`、`get_parent_asin_ad_overview`、`get_asin_keyword_count_trends`、`get_asin_bsr_trends`、`get_asin_info_trends` 及可选周缓存 `get_keyword_info`（`≤ 12` 词，严禁 500 积分高耗接口）；
   - 构建五阶自然排名 vs 广告排名双轨协同矩阵 (`rank_synergy.tsv`)、竞品 7d 护城河表 (`xydc_competitor_benchmark.tsv`) 以及经过自然前 5 稳占过滤与分批标注的 **Tier 5 自然流量盲区拓词表 (`xydc_blindspot_opportunities.tsv`)**。
3. **多切片双轨保鲜、分级冷却快速止损、手动操作日志首轮补种与真实全展位（含 `OFF AMAZON`）穿透**：
   - 同步拉取截至 `T-1` 的 30d / 14d / 7d / 3d 鲜活切片、14d 人工调价/预算/溢价变更日志（`sp_change_op_logs.json`，自动剔除领星分时自动化与 OOB 告警，解决首轮无快照与跨期人工改价重复砍价盲区并按 `local_time` 校准时间戳）及真实 `TOS / PP / ROS / OFF AMAZON` 全展位表现 (`real_placement_performance.tsv`)；实施按杠杆分级冷却（`budget=3d 不锁整组 / bid=4d / placement=5d`，保留 `2d` 归因缓冲）与 4+2 通道失血快停熔断。
4. **三级合规防火墙、全链路间接单陷阱识别与跨会话实体记忆 (`db/ledger/` & `db/entity_memory/`)**：
   - 区分 `LEVEL_0_POLICY`（零豁免违禁）与 `LEVEL_1_ATTR_CONFLICT`（探索仓物理冲突词默认先 `Probe_Conflict_To_Exact` 隔离精准观察，坏数据再闭环否定）；全链路识别 `HIGH_INDIRECT_DOMINATED` 跨品/高间接单陷阱（`indirect_halo_audit.tsv`），阻断误提权并按直接单重算保本竞价；核心出单词自然位下滑 `≥ 4` 名自动触发 `Rank_Slide_Protection_Hold`。
5. **三层移词校验、精准仓容量闸门、目标仓 CPC 定锚、单一真相源分时调度与零冲突仲裁**：
   - 以 `≥80%` 启用 `EXACT` 关键词作为 SP 精准仓权威结构判定；移词收割严格过三层校验（跨广告类型 SBV→SP 隔离 / 词群主题仓与市场 CVR 经济性 / 自然位前 5 免高价抢流）、目标精准仓自身盈利 CPC 优先定锚、新仓容量与预算点击闸门（溢出入 `next_cycle_queue.tsv`）及 `§11.7b` 14d TTL 闭环销账；分时调度（`reconcile_dayparting_plan`）锚定 `eval_target_acos` 校准高峰（Top `≤6` 小时），高 ACOS/高退货/OOB 期自动抑制 `Dayparting_Boost` 消除与正文控费打架；`validate_playbook_report.py` 强制硬校验后自动渲染离线 `.html` 驾驶舱。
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
    [--mode AUTO|LAUNCH|GROWTH|PROFIT|DEFEND|STOP_LOSS|CLEARANCE] [--peak|--no-peak] [--rules <rules.json>]
```

---

## 目录结构

```
lingxing-ads-playbook/
├── SKILL.md                          # v2 阶段驱动决策框架（§0~§10 + 附录A可配参数 + 附录B脚本契约）
├── README.md                         # 仓库说明与部署使用指南
├── CHANGELOG.md                      # 版本演进与校准变更日志
├── agents/
│   └── openai.yaml                   # LingXing-MCP + xydc-mcp 双引擎依赖声明
├── references/
│   ├── analysis-framework.md         # 全量深度分析框架（含 §19 单一真相源分时、§40 v2 阶段引擎与持续校准）
│   ├── hypothesis-registry.md        # 规则演进假设登记与校准追踪台账
│   ├── mcp-connection.md             # 领星 MCP 与西柚洞察 MCP 连接与鉴权规范
│   ├── mcp_capability_snapshot.json  # 领星 + 西柚 MCP 实测能力快照基线
│   ├── product-rules-template.json   # v2 全品类通用规则与附录A参数覆盖模板（向下兼容旧版）
│   ├── report-template.html          # 离线单文件交互式 HTML 调价驾驶舱设计规范与模板
│   ├── report-template.md            # 13 节（## 0 ~ ## 12，含必选 ### 0.0 阶段目标卡）全量深度手册模板
│   └── tool-params.md                # 领星 MCP 与西柚洞察接口参数与避坑指南
└── scripts/
    ├── v2_policy.py                  # v2 核心策略引擎（6阶段+PEAK、分级冷却、精准仓容量闸门、三层移词门禁、单杠杆、作战表、预算再分配与持续校准）
    ├── run_portfolio_audit.py        # 广告组合专属工作区一键调度入口（支持 --mode / --peak / --no-peak）
    ├── fetch_ads_bundle.py           # 领星多窗口切片（30d/14d/7d/3d）+ 真实四展位 + 14d 手动变更日志 + 西柚6接口与可选周缓存词级市场 CVR 取数器
    ├── analyze_ads_bundle.py         # 智能分析引擎（100%兼容本地历史 db/ 数据，支持手动日志首轮冷却补种，输出零冲突7列批量表、间接单审计表、单一真相源分时表及配套计划表）
    ├── validate_playbook_report.py   # 交付前硬门禁校验脚本（13节+0.0完整性、零KaTeX、单杠杆、溢价步长、分时/间接单/跨类SBV收割校验及 --render-html 渲染）
    ├── render_html_report.py         # 零外部依赖离线单文件 HTML 调价驾驶舱渲染器（含冲突观察/间接单陷阱/容量校验徽章）
    ├── lx_client.py                  # 领星 OpenMCP JSON-RPC 客户端
    └── xydc_client.py                # 西柚洞察 (xydc-mcp) 6+1 接口客户端（含周缓存 get_keyword_info）
```

---

## 许可证

MIT License
