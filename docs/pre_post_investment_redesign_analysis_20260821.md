# 投前/投后重建需求 × 代码库现状分析

> 日期:2026-08-21。背景:投前/投后功能面已在 commit `9ce0147` 前后端整体退役,等待重新设计。本文对照用户提出的八项核心需求,基于对当前代码库的多子系统摸底(8 个并行分析 + 完整性核查),给出逐项差距分析、跨领域风险与待拍板问题。**本文只做分析,不含实现。**

## 0. 结论摘要

- **底座很强,业务面很空。** 文档批量上传→多格式解析→证据溯源(页码/单元格级)→前端原文校验这条链路端到端可用,是 A1/A2 的直接依托;Cordis 插件化后端(Phase 0–11 已落地,3531 tests 绿)给了新领域清晰的接入范式。但八项需求中,只有 B1(投前信息延续)接近"数据层免费",其余七项的核心能力——LLM 字段抽取、自定义字段、舆情源、IM 群联动、外部填报、管理风格、权益/SPV 建模——在当前代码中**为零**。
- **三个架构级决策阻塞设计,必须先拍板:** ① 部署形态(canonical 交付是 127.0.0.1 桌面单机,而 A3/A4/B3 都要求 always-on 公网可达);② 领域方向(现有全部领域模型是二级市场证券投研——ticker/akshare/三情景估值,八项需求是一级市场 PE/VC 工作流);③ 身份模型(tenant=单用户,无组织/成员/角色/外部身份,而 A3/A4/B2/B3 全部隐含团队与外部协作语义)。
- **合规红线:** 仓库内唯一微信实现是个人微信 iLink 灰色通道(伪造客户端指纹),不满足基金业务留痕要求;企业微信适配器不存在。八项需求的 PRD/验收标准在 docs/ 中零命中,需求细节需用户补充。

### 0.1 决策记录(2026-08-21,用户拍板)

| 问题 | 决策 | 直接后果 |
|---|---|---|
| 部署形态 | **纯本地桌面** | 不引入云端中继。A3 推送降级为**站内通知中心**;B3 免注册在线填报降级为**文件/邮件式收集**(生成模板→用户转发→回收文件自动解析入库);所有"自动/定时"任务只在桌面进程运行期间执行,需"错过窗口开机补跑"语义 |
| 产品方向 | **双轨并存** | 保留二级市场投研能力;project 需引入市场类型/赛道区分,一级市场实体(company/轮次/权益/SPV)建**新表**,不复用二级市场休眠 valuation 表(仅借其审计形态) |
| 身份模型 | **本轮引入组织/多用户**(org/成员/角色) | 重建的第一块基建,影响所有仓储查询/触发器/路径约定,应最先落地,后续新表全部原生带 org 维度 |
| IM 平台 | **暂不接 IM** | A4"群聊转跟进记录"原始形态搁置,降级为**应用内转跟进记录**(会话消息/粘贴的聊天文本一键结构化);A3 的"项目群联动"按**项目组合(portfolio)维度**理解;IM 网关整阶段推迟 |
| B3/A4 降级形态 | **已确认**(同日) | B3 = 模板文件收集闭环(到期生成模板→站内提醒用户转发→回收文件自动解析入库,复用 A1 管道,不做在线表单);A4 = 应用内转跟进记录(不做 IM 抓取) |
| LLM 出域策略 | **分级混合**(同日) | 组织/项目级出域开关:默认允许云端 API,标敏感的项目只用本地模型或禁用 AI 解析;需建数据分级机制 |
| B4 输入权威 | **人工确认**(同日) | AI 解析结果只作草稿预填,人工确认后才进入权益计算,与 A2 字段校验状态机同一套闭环 |
| 舆情监控 | **暂缓**(同日) | 第一期 A3 只做阶段变更提醒 + 站内通知中心;舆情数据源选型后置 |
| B2/A1 规格 | **Claude 起草**(同日) | 三种管理风格定义 + BP 目标字段清单由 Claude 出草案,用户在草案上修改;草案见 `docs/pre_post_investment_spec_draft_20260821.md` |

## 1. 现状盘点

### 1.1 保留且可直接依托的底座

| 底座 | 位置 | 状态 |
|---|---|---|
| Cordis 插件化内核 | `packages/kernel` + `apps/api/src/main.ts`(12 插件) | 已落地。新域 = `defineKernelPlugin` + contracts 扩展 + `routes/` 新文件 + job executor case;安全不变量(commit-before-send、intent-before-effect、租户隔离)由内核强制,插件不可绕过 |
| 批量上传收件箱 | `apps/api/src/global-upload-service.ts` + `/v1/uploads` | 20 文件/批、256MiB/文件、1GiB/批;公司识别自动路由(文件名启发式)+ needs_review 人工改派;项目内上传限 4 文件/请求 |
| 多格式确定性解析 | `python/compute-worker` + `packages/compute-projector` | pdf(页+块 bbox)/docx(段落/表格坐标)/pptx(slide)/xlsx(单元格值+公式+缓存值)/csv/md/txt;严格校验后投影为 evidence;**无 OCR**(扫描件停在 `needs_ocr` 终态)、旧格式 .doc/.ppt/.xls 直接 415 |
| 证据溯源(全仓最强资产) | `packages/research-store` + `apps/web/src/features/evidence/` | evidence 四类 `chunk/fact/cell/page`,locator 平铺页码/bbox/sheet/cellRef/公式;`trace()` 一次 JOIN 回原文件版本;agent 工具 `evidence.search/get` + `[chunk:id]` 引用协议;前端 EvidenceViewer 支持 PDF 页图 bbox 高亮与 Excel 单元格定位 |
| Memo 管道 | `apps/api/src/insights-service.ts`(5 条路由)+ `memo.generate` | 生成→版本→结构化对比→HTML/PDF 工件,唯一保留的业务面;但生成器是**纯确定性正则拼接**(`ts-deterministic-memo-v1`),无 LLM 参与 |
| 持久任务队列 | `packages/job-queue` + `apps/job-worker` | 幂等入队、租约+心跳、指数退避、崩溃恢复、`availableAt` 一次性延时;**无 cron/周期调度**,且 availableAt 目前零调用方 |
| 休眠存储基底 | `packages/workflow-store`(约 40 张表) | watch_rules/alerts(去重键+snooze 状态机)、research_items 不可变版本、valuation_model_nodes(数值+公式+证据+版本 diff+materiality);migration checksum 禁删;旧完整实现可从 `6229a6c` 考古 |
| Web 工作台 | `apps/web`(三栏:项目 rail / Workbench+Chat / ResearchBoard) | v4 HeroUI 设计稿提取的手写 CSS tokens(主色 #006FEE,仅浅色);InboxPanel、EvidenceViewer、ChatView(SSE 流式+引用 chip)、MemoDiff 可复用;**无路由库、无图表库、无通知中心** |

### 1.2 已删除/已退役(不要当欠账补回)

- `9ce0147`:估值跟踪(20 条路由)、风险/催化剂跟踪、9 节点研究工作流图、`packages/market-data`(死代码,从未装配)——前后端 -14169 行。
- `99087be`:Obsidian 投影子系统;`71b5a9f`:Pi agent worker 与 `packages/agent-runtime`(agent loop 已内嵌 apps/api)。
- `apps/agent-worker`、`packages/market-data`、`packages/obsidian-projector` 工作树只剩构建残留,不参与构建。

### 1.3 关键的"看似有、实际没有"

- **"DeepSeek Harness" 只是架构代号**:模型网关是单一 OpenAI 兼容环境变量端点(`PRIVATE_FUND_MODEL_GATEWAY_BASE_URL`,未配则 AI 能力 503),`deepseek` 在 model-runtime 与 api 源码中零命中;请求体纯文本,**无视觉/图像通道**——扫描件 BP 既无 OCR 也无视觉模型,两条路都断。
- **cc-haha 五个 IM 适配器全部只支持私聊**:飞书/钉钉/Telegram/WhatsApp/微信的群聊消息在入站处即被丢弃;与 `apps/api` 零集成(grep webhook/feishu/wechat 为空);出站只能发文本+图片,**发不了文件**(模板/PDF)。
- **`kind='fact'` 结构化证据无生产者**:compute-projector 只产 page/cell/chunk,fact 仅来自 legacy 迁移——"结构化字段抽取结果"这一层在新栈没有写入方。
- **FinSagent 的语义检索(BGE-M3 + reranker + 专家路由)未接入新栈**:TS 栈证据检索是 FTS5 字面检索,无向量/语义召回。

## 2. 逐项差距分析

就绪度:●●● 底座基本现成 / ●●○ 有底座缺关键层 / ●○○ 只有积木 / ○○○ 空白。

### A1 AI 解析 BP/尽调底稿,多格式批量上传 — ●●○

**现有支撑**:上传收件箱+版本链+去重+解析状态机+重试完整;七类格式确定性解析带精确 locator;`document.ingest` 管道有崩溃恢复测试。
**缺口**:① 整条管道零 LLM——"AI 解析"的字段抽取层需从零新建(建议:新 job 类型 + 基于 harness agent 的抽取任务,套用 memo.generate 骨架);② 无 OCR/视觉通道,扫描件 BP(一级市场常态)不可用;③ .ppt/.doc 旧格式被拒;④ 项目内上传 4 文件/请求,"批量"名不副实;⑤ 无解析质量验收语料(`test_doc/` 为空)。

### A2 字段可自定义,解析结果标注来源便于校验 — ●●○

**现有支撑**:来源标注是全仓最强能力——evidenceId 协议、trace 闭环、EvidenceViewer 原文高亮;`research_assets` 版本化 + `research_asset_evidence`(quote 列已建未用);`docs/evidence_schema_design.md` 已有 claim 级 citation(claim/quote/reason/display)完整设计未实现。
**缺口**:① 全库无字段定义层(grep customField/fieldDef 零命中)——缺 field_definitions 注册表(名称/类型/校验规则/租户或项目级)、管理 API 与编辑器 UI;② 缺"字段值→evidenceId→置信度→人工确认状态机(待校验/已确认/已修正)"的数据模型与校验视图;③ Citation Gate 未实现(needs_review 只在 section 证据数为 0 时置位)。

### A3 项目群联动,自动推送舆情与阶段变更提醒 — ●○○

**三头都缺**:事件源(无舆情数据源——market-data 已删且只做过 OHLCV 行情;无阶段模型——projects 表无 stage 字段,阶段变更没有触发点)、调度器(无 cron)、推送通道(无 IM 出站/email/webhook;SSE 仅 per-session)。
**可复用**:休眠的 `research_watch_rules/research_alerts`(去重、snooze 状态机、evidence 关联)零改动可用;job-queue + `availableAt` 自动重入队可实现无 cron 周期任务;`project_lifecycle_events` 的"状态列+不可变事件表+触发器护栏"模式可复制为阶段事件表;历史 `tracking.scan` 流水线(证据分类→item 版本→变更事件→按规则出 alert)可整段从 `6229a6c` 恢复,把证据来源从项目内文档扩展为外部舆情即可。
**待定义**:"项目群"语义是"每项目绑定一个 IM 群"还是"项目组合维度联动"——两种理解架构完全不同。

### A4 群聊信息一键转为跟进记录 — ●○○

**现状为零**:五个适配器入站处丢弃群聊;apps/api 无 IM ingest 端点;无跟进记录(follow-up)实体;ChatView 连"回复转资产"入口都没有(仅 Copy 按钮)。
**可复用积木**:cc-haha `adapters/common/`(ws-bridge、配对、去重、附件落盘管线);钉钉 helpers 已能生成 `dingtalk:group:<id>` 会话键、飞书已有 @提及解析(均为死代码,解锁群聊成本最低);飞书/钉钉交互卡片可改造成"一键转跟进记录"按钮;session_journal 的 hash 链+outbox 模式适合跟进记录留痕。
**需新建**:IM 网关(接 apps/api 而非 cc-haha desktop server)、项目↔群绑定模型、消息存档、follow-up 实体与转换交互。

### B1 投前信息自动同步,无需二次录入 — ●●●

**数据层近乎免费**:project 是唯一长生命周期聚合根,所有数据(sessions/jobs/每项目 research.sqlite3/文件区)按 project_id 悬挂,且只能墓碑不能物删——投前→投后同一 project 不换 ID,信息天然延续。
**缺口**:缺阶段语义(phase 字段+阶段事件表)与"投前产出的结构化出口"(字段抽取结果、尽调结论以何种契约被投后消费);跨项目组合视图受每项目分库约束,投后组合聚合需在 control DB 层新增汇总实体。

### B2 三种管理风格(监督监控/退出导向/投后赋能)— ○○○

八项需求中唯一**连可借鉴形态都不存在**的:仓库内无任何"管理风格/模板化流程"概念,docs 亦零命中。需要用户先给出业务定义——三种风格各自改变什么(指标集?数据收集频率?工作流模板?提醒规则?仪表盘布局?)。
**可借鉴形态**:`6229a6c` 的工作流节点状态机(节点生命周期+依赖门控+按节点开会话)把硬编码 9 节点改为可配置模板后,三种风格可落地为三套投后工作流模板;休眠 watch_rules 可按风格配不同提醒规则集。

### B3 自动发送数据收集模板,被投企业免注册填报 — ○○○

**与现有安全模型根本冲突,需专门设计**:四道租户隔离防线全部假设"写入者=已认证租户";identity 插件仅 development/cloud 两模式,无 token 化外部身份、无公开路由、无表单模板域。且 canonical 交付是 127.0.0.1 桌面进程,外部企业根本够不到。
**设计要点**:签名一次性填报链接(时效/防转发)、外部提交独立落库+内部审核后才入证据链(避免污染 A2/B1 的可信来源)、独立 profile 进程或云端中继承载公开面(kernel 多 profile 装配已有示范)、附件走同一解析管道;"自动发送"依赖调度器与出站通道(同 A3 缺口,且 IM 出站现在发不了文件)。

### B4 权益变动自动计算,支持 SPV 嵌套 — ○○○

**全历史零建模**:equity/round/SPV/shareholding/cap table 在代码、docs、git 全历史零命中(仓库所有 "equity" 均指 legacy 股票研报表)。
**可借鉴形态**:休眠 `valuation_model_nodes/node_values/changes` 的"canonical_key 节点+版本化数值+公式指纹+证据锚定+版本间 materiality diff"模式,可平移为股权节点图(实体节点+持股边),SPV 嵌套即图上穿透计算;按插件准入纪律,确定性计算应做**纯函数包**(golden case 可测),不做插件。
**高风险**:B4 是确定性金融计算,若输入来自 A1/A2 的 LLM 抽取且无人工确认闭环,就是"垃圾进—精确错出",而计算结果直接影响权益披露。范围需拍板:支持哪些工具(优先股/可转债/期权池/对赌回购)、舍入/多币种口径、人工录入还是 AI 解析为权威输入。

## 3. 跨领域风险(按影响面排序)

1. **部署形态冲突(最大架构级风险,影响 A3/A4/B3)**:canonical 交付是 Electron 桌面 + 127.0.0.1:6768 单机进程,用户可能随时关机;而定时舆情推送、IM 入站 webhook、公网填报都要求 always-on 可达。仓库既有产品承诺"原始资料/索引/权限/日志必须本地"(产品计划 pptx slide 7)——不引入云端中继这三条做不了,引入则违背既有承诺,必须显式设计混合架构。
2. **单用户租户模型 × 协作型需求(影响 A3/A4/B2/B3)**:无 org/成员/角色。后补组织层要动所有 repository 查询、触发器、文件路径约定,爆炸半径覆盖全部存量代码——越晚拍板迁移代价越大。
3. **免注册外部写入 × 租户隔离(影响 B3/B1/A2)**:外部匿名写入需全新信任模型;设计不当会击穿隔离不变量,外部数据直接入证据链会污染可信来源体系。
4. **IM 合规**:个人微信 iLink 通道伪造客户端指纹(随机 X-WECHAT-UIN),封号+留痕合规双重风险;WhatsApp 走 Baileys 逆向协议同理;企业微信(自建应用+会话存档)是合规刚需但完全缺失;飞书/钉钉官方通道有代码但群聊被丢弃。
5. **敏感数据出域**:BP/被投企业财务数据经第三方 IM 云传输、经云端 LLM 解析,与"本地、可引用、可审计"定位矛盾;目前无数据分级/出网标记机制。
6. **领域模型错位**:现有模型是二级市场(ticker/akshare/三情景估值),若不先定"休眠表复用 vs 新 schema"策略,会在二级市场旧模型上堆一级市场语义,加深错位。
7. **"自动"语义悬空**:无调度器 × 桌面进程生命周期,所有"定时/自动"类需求两个缺口相乘。

## 4. 待拍板的问题

**已拍板(2026-08-21,见 0.1 决策记录)**:部署形态=纯本地桌面;产品方向=双轨并存;身份模型=本轮引入组织/多用户;IM=暂不接;B3/A4 降级形态已确认(原 IM 选型、"项目群"语义、外部填报信任模型等问题随之关闭)。

**仍待定:**
1. B2 三种风格定义与 A1 字段清单:草案已出(`pre_post_investment_spec_draft_20260821.md`),待用户修改确认。
2. B4 工具范围与验收口径:支持哪些权益工具(优先股/可转债/期权池/对赌回购)、舍入与多币种口径、golden case 从哪来。(输入权威已定为人工确认。)
3. A1 格式范围(.ppt/.doc/邮件?)与扫描件本地 OCR 的硬件条件。
4. 舆情数据源选型(已定暂缓,恢复时再选)。

## 5. 建议的建设顺序(按已定决策修订)

- **阶段 0 — 补齐规格**:上节 1–3(B2 风格定义、B4 范围、A1 字段清单)+ LLM 出域策略。
- **阶段 1 — 组织与领域基座**:org/成员/角色模型(最大爆炸半径,最先做,后续新表原生带 org 维度)→ company 实体 → project 市场类型(双轨)+ 阶段模型(phase + 阶段事件表,复制 lifecycle_events 模式)→ 字段定义层(field_definitions + 字段值→evidence 关联)。同时服务 A2/A3/B1。
- **阶段 2 — 投前解析闭环(A1+A2)**:LLM 字段抽取 job(套 memo.generate 骨架,走 modelGateway 自动获得审计)+ 本地 OCR 接入 + 字段校验视图(复用 EvidenceViewer)。八项中"可感知价值/前置依赖"比最高。
- **阶段 3 — 站内提醒与跟进(A3 降级形态 + A4 替代形态)**:调度机制(schedules 表+调度循环插件或完成时重入队,含开机补跑)→ 阶段变更事件接休眠 alert 底座 → per-tenant 通知流 + 通知中心 UI → follow-up 实体 + 应用内"转跟进记录"入口。(舆情 provider 已定暂缓,恢复时套旧 market-data 瀑布抽象、桌面直连。)
- **阶段 4 — 投后(B1–B4)**:阶段切换与投前出口契约 → 管理风格模板(等 B2 规格)→ 模板文件收集闭环(生成→回收→解析入库,复用 A1 管道)→ 权益计算纯包(先 golden case 后实现)。
- **后续(本轮不做)**:IM 网关(企业微信/飞书/钉钉)、免注册在线填报(需部署形态变化)、语义检索(FinSagent 能力移植)。

## 附:分析方法

8 个并行子系统读取器(退役面考古 / 插件架构 / 解析管道 / 证据与 Memo / IM 层 / 数据模型 / 前端 / 任务与通知)+ 1 个完整性 critic,共 368 次工具调用;另人工复核 PRD v0.1、研究工作流设计文档。全部结论带文件/commit 证据,关键证据已内联正文。
