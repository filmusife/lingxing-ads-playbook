# lingxing-ads-playbook (v2.2.2)

亚马逊广告全链路智能诊断与实操调优 Skill（v2 阶段驱动 · 利润约束 · 自然排名导向）：深度融合 **领星 OpenMCP (`LingXing-MCP`)** 多时间切片活数据（30d/14d/7d/3d 切片、真实四展位报表、SP/SB/SD 静态否定列表、订单级财务毛利、全域业务报告流量与后台操作审计日志）与 **西柚洞察 (`xydc-mcp`)** 六维全域搜索情报（自然位 vs 广告位排名、本品与竞品 7d 自然/广告流量护城河、父体四渠道占比、14d 收录词数趋势、大小类 BSR 走势与每日秒杀/价格轨迹），先定产品阶段与经营目标，再执行 **TCPA/CVR 动态缩放、双向单杠杆变更纪律、E4/E5 防静音保护、全局变更预算与北极星预期闭环对账**，输出完整 **13 节（`## 0` ~ `## 12`，含必选 `0.0` 阶段目标卡）专业操盘手册** 与 **零冲突可直接上传的 7 列批量操作表**。

本仓库仅包含 Skill 源代码、诊断框架与模版规范，**绝不包含**：
- 任何真实的领星 MCP Key / 西柚洞察 Token / Open API Secret / 个人 MCP 配置文件或认证凭据
- 任何特定店铺的私有数据、真实品牌/组合/ASIN、真实销售额、采购成本或历史快照
- 任何本地运行产物（`work/`、`db/`、`outputs/`、`mcp_config.json`、`config.toml` 均已被 `.gitignore` 严格忽略）

---

## 核心特性

1. **北极星总览预期闭环与价格敏感权责利润 (`macro_scorecard.tsv`)**：
   - 自动按市场当地时区（美西/英/欧/日 `T-1`）追踪全店真实美元销售额、总单量、自然单量与占比、价格敏感权责贡献利润（`S*(1 - var_rate) - U*fix_u - A`）、真实全店 TACOS、访客 Sessions（含末日 API `0-session` 延迟监测）、购物车率与小类 BSR，逐期核验是否达成上期持久化预期 (`db/expectations/`)；
   - 前置剥离断货、低库存、购物车丢失、日常涨价、秒杀结束降温、大促后 10~14 天回落（`CONF_PEAK_POST_COOLDOWN`）与 Listing 文案改动 7 类非广告干扰；一旦监测到砍广告引发大盘单量萎缩，立即激活 `VELOCITY_SHRINKAGE_ALERT` 缩量防线。
2. **领星 OpenMCP 全契约同步与 5 接口静态否定自适应拉取 (`v2.2.0` / `v2.2.1`)**：
   - 接入官方 `get_sb_campaign_placement_report`、真实 NTB 字段（`bn_orders`/`bn_orders_percentage`/`bn_sales`/`vtr`/`dpv`）、`ad_operation_log_standard` 与 `sales_promotional_listing_detail`；
   - 全量集成 5 个 SP/SB/SD 静态否定只读查询接口（`ad_{sp,sb,sd}_negative_{keyword,target}_profile_list`），内置实时 Schema 自适应探测（严守 `additionalProperties: false` 零 HTTP 422；未来服务端开放分页/活动筛选自动无缝升级），并在 `meta.json["static_negatives_meta"]` 诚实透传 `recordsFiltered` 与截断状态。
3. **西柚洞察 (`xydc-mcp`) 六接口全栈深度协同与额度风控红线**：
   - 接入 `get_asin_keywords`（含零成本 `trafficRatio`/`searchTermZh`/`sbv`/`ac`/`oor`/`sor`）、`get_asin_traffic`、`get_parent_asin_ad_overview`、`get_asin_keyword_count_trends`、`get_asin_bsr_trends`（10 国站点保护）、`get_asin_info_trends`（含零成本每日星级/评论数观测）；
   - 构建五阶自然排名 vs 广告排名双轨协同矩阵 (`rank_synergy.tsv`)、竞品 7d 自然流量护城河表 (`xydc_competitor_benchmark.tsv`) 与 **Tier 5 自然流量盲区高潜拓词表 (`xydc_blindspot_opportunities.tsv`)**；严禁日常自动化流程调用高耗额度接口。
4. **多切片双轨保鲜、真实全展位（含 `OFF AMAZON`）与 E4/E5 防静音保护 (`v2.2.2`)**：
   - 同步拉取截至市场当地 `T-1` 的 30d / 14d / 7d / 3d 鲜活切片及 `get_sp_campaign_placement_report` 真实 `TOS / PP / ROS / OFF AMAZON` 全展位表现 (`real_placement_performance.tsv`，单活动 100% 归一化)；
   - 内置 `evaluate_anti_drift_throttle_gate` 四道防静音门禁与 `is_campaign_near_dark` 极低流量保护，严防自动/广泛仓在近期已缩量、低曝光或近期已好转时因 E4/E5 叠砍基础竞价而永久静音。
5. **全链路单复数/词组否定防自锁与活动级/广告组级精准作用域 (`resolve_entity_action_conflicts`)**：
   - 融合静态否定快照、搜索词内嵌否定与操作日志时间轴，严格区分活动级（`ad_group_id="0"` 全组生效）与广告组级作用域；全链路拦截 `Negative_Exact` 单复数/标点近义自锁与 `Negative_Phrase` 词元包含自锁，自动输出带真实 `negative_id` 的 P0 `Remove_Negative`，并抑制对自锁词误触发 `Probe_Bid_Recovery`；
   - 跨窗口按 `keyword_id`/`target_id` 精确绑定并强制 `enabled` 状态优先，杜绝多广告组暂停副本覆写活跃投放；确保 `bulk_adjustments.tsv` 零重复冲突、严格 7 列纯绝对美元数值。
6. **完整 13 节 (`## 0` ~ `## 12`) 高信息密度手册交付与硬门禁校验**：
   - 严格保持 `## 0`（含 `### 0.0` 阶段目标卡）→ `## 12` 结构，由 `validate_playbook_report.py` 在交付前执行 13 节完整性、三方数值对齐、单杠杆/步长上限、防自锁否定与目标卡渲染校验。

---

## 安装与配置

### 1. 安装路径
放置于 `~/.gemini/config/skills/lingxing-ads-playbook`（Windows 为 `%USERPROFILE%\.gemini\config\skills\lingxing-ads-playbook`）。

### 2. MCP 配置（用户本地私有配置，切勿提交到仓库）
在本地环境变量或个人 `~/.gemini/config/mcp_config.json` 中自行配置 `lingxing-mcp`（`headers.X-Mcp-Key`）与 `xydc-mcp`（详见 `references/mcp-connection.md` 中的占位符模板）。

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
├── SKILL.md                          # v2.2.2 阶段驱动决策框架（§0~§10 + 附录A可配参数 + 附录B脚本契约）
├── README.md                         # 仓库说明与部署使用指南
├── CHANGELOG.md                      # 版本变更记录（脱敏版）
├── agents/
│   └── openai.yaml                   # LingXing-MCP + xydc-mcp 双引擎依赖声明
├── references/
│   ├── analysis-framework.md         # 全量深度分析框架（含 §40 v2 阶段引擎、防自锁、E4/E5 防静音、单杠杆与持续校准）
│   ├── hypothesis-registry.md        # 策略假设观察台账与 27 规则校准门禁框架
│   ├── mcp-connection.md             # 领星 MCP 与西柚洞察 MCP 连接规范（仅含占位符模板）
│   ├── product-rules-template.json   # v2 全品类通用规则与附录A参数覆盖模板（向下兼容旧版）
│   ├── report-template.md            # 13 节（## 0 ~ ## 12，含必选 ### 0.0 阶段目标卡）全量深度手册模板
│   └── tool-params.md                # 领星 MCP（含 5 静态否定新接口）与西柚洞察接口参数与避坑指南
└── scripts/
    ├── v2_policy.py                  # v2 核心策略引擎（6阶段+PEAK、TCPA/贝叶斯CVR、E4/E5防静音门禁、单杠杆、全局变更预算、作战表、SB/SD体检）
    ├── run_portfolio_audit.py        # 广告组合专属工作区一键调度入口（支持 --mode / --peak / --no-peak）
    ├── fetch_ads_bundle.py           # 领星多窗口切片（30d/14d/7d/3d）+ 5 静态否定自适应拉取 + 真实四展位 + 西柚6接口取数器
    ├── analyze_ads_bundle.py         # 智能分析引擎（100%兼容本地历史 db/ 数据，输出零冲突7列批量表及配套计划表）
    ├── validate_playbook_report.py   # 交付前硬门禁校验脚本（13节+0.0完整性、零KaTeX、防自锁否定、单杠杆与溢价步长校验）
    ├── lx_client.py                  # 领星 OpenMCP JSON-RPC 客户端（从本地环境变量/配置读取凭据）
    └── xydc_client.py                # 西柚洞察 (xydc-mcp) 6 接口多账号容灾客户端（从本地环境变量/配置读取凭据）
```

---

## 许可证

MIT License
