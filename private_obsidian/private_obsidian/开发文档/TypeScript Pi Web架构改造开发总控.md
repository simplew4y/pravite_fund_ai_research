---
title: TypeScript + Pi Web 架构改造开发总控
aliases:
  - TS Pi 改造总控
  - 私募投研工作台重构计划
tags:
  - project/private-fund
  - architecture/refactor
  - development/plan
  - review/acceptance
status: code-complete-review
priority: P0
branch: codex/ts-pi-web-refactor-20260813
baseline: origin/main@cb1b3c7
architecture_doc: docs/typescript_pi_web_refactor_plan_20260813.md
created: 2026-08-13
updated: 2026-08-14
progress: 96
related:
  - "[[分工]]"
  - "[[飞书投资云]]"
---

# TypeScript + Pi Web 架构改造开发总控

> [!abstract] 项目目标
> 将当前基于 Omnigent Server / Host / Runner / Harness 的私募投研工作台，改造成
> **现有 React UI + TypeScript API + TypeScript Worker + 受限 Pi Agent SDK +
> Python 纯计算 Sidecar** 的传统 Web 应用。

> [!important] 本文定位
> 本文是日常开发总控页，负责计划、分工、阶段审核、验收证据、风险、决策和发布
> 状态。完整技术方案以仓库中的
> `docs/typescript_pi_web_refactor_plan_20260813.md` 为架构基线。

## 1. 快速状态

| 项目 | 当前值 |
|---|---|
| 当前阶段 | 最终代码审核与发布审核 |
| 当前状态 | 代码改造及自动验收完成；生产签字与跨平台发布审核待执行 |
| 实施分支 | `codex/ts-pi-web-refactor-20260813` |
| 初始代码基线 | `main@4e576f5` |
| 最终同步基线 | `origin/main@cb1b3c7` |
| 架构文档提交 | `c62eb91`（最终分支中的等价提交） |
| 最终验收报告 | `docs/typescript_pi_web_refactor_completion_20260814.md` |
| 总体进度 | 代码 100%；发布审核 80%；综合 96% |
| 当前负责人 | 代码交付：Codex；业务/数据/安全/发布审核人待指定 |
| 下一审核 | G7 发布审核 / 产品业务走查 |
| 首要阻塞 | 无代码阻塞；Windows 原生实包、正式签名和真实 provider soak 待目标环境执行 |

### 当前关键事项

- [x] 历史 TS/Pi 源码备份已由同事完成（用户确认，本轮不复核）
- [x] 在独立 worktree 恢复原型源码并完成可构建性审计
- [x] 冻结并验证 187 个 legacy API route、58 个 SQLite table 和现有 UI 能力基线
- [x] 完成传统 Web 架构改造、245/245 兼容退役门和 macOS 打包态烟测
- [ ] 由产品、数据、安全和发布负责人完成最终人工审核与签字

### 最近更新

- 2026-08-13：创建迁移分支和完整架构改造方案。
- 2026-08-13：创建本 Obsidian 开发总控文档。
- 2026-08-13：依据用户确认，将历史 TS/Pi 原型备份标记为已由同事完成；本轮不重复检查。
- 2026-08-13：隔离恢复原型并完成可构建性审计；根 workspace、Python compute 和 React 前端全部验证通过。
- 2026-08-14：完成当前 `main` 后续产品提交的逐项整合，保留现有 UI、账号、Skills、i18n、Tracking 与 Valuation 能力。
- 2026-08-14：严格退役门通过；兼容矩阵为 187 routes + 58 tables，245/245 均为 `verified` 或 `retired-verified`。
- 2026-08-14：macOS arm64 目录包构建和隔离 packaged smoke 通过；React、TS API、上传/任务、Pi 与 Obsidian 全链路健康。
- 2026-08-14：补齐最终实施与验收报告；代码进入人工审核阶段。
- 2026-08-14：交付前发现并合入 `origin/main@cb1b3c7` 的 Memo Markdown Monaco Diff；同步修复 canonical TS 的精确内容/Evidence 变化判断。

## 2. 成功标准

项目成功必须同时满足：

- [x] 用户能够通过当前风格 UI 完成核心私募投研流程（自动化与 packaged smoke 通过；待产品负责人最终走查）
- [x] 浏览器只访问 TypeScript API，不再调用 Omnigent Runtime API
- [x] TypeScript API 是唯一鉴权、租户和业务事务边界
- [x] Pi 是受限的智能组件，而不是新的通用应用框架
- [x] Pi 默认没有 shell、任意文件系统、数据库或任意网络权限
- [x] Python 只承担 PDF、Office、Excel、行情和报告等纯计算
- [x] 会话、任务、版本、Evidence 和产物均可恢复、可审计
- [x] 旧数据和引用链具备无损迁移、对账与二次幂等实现和测试
- [x] macOS / Windows 桌面配置均不依赖 Omnigent、cc-haha 或 tmux
- [x] 旧运行时只读归档，不再成为生产写入路径

## 3. 不可突破的架构边界

> [!warning] 强制约束
> 以下约束需要在代码评审和阶段验收中逐项检查，不能仅靠 prompt 或开发约定保证。

1. Agent 不接收客户端声明的租户身份作为授权依据。
2. Agent 不直接连接业务数据库。
3. Agent 不直接读取任意绝对路径或用户主目录。
4. Agent 不直接把 operation、job 或 artifact 标记为完成。
5. Agent 输出必须经过 Zod/schema、Evidence 和业务规则校验。
6. 所有长任务必须持久化，不依赖进程内队列保证完成。
7. Python Sidecar 不监听 HTTP、不鉴权、不提交业务数据库事务。
8. 文档、Memo、报告和估值模型的新内容必须创建新版本，不覆盖旧版本。
9. 同一业务能力只有一个权威写入路径，不做无状态约束的双写。
10. 退役旧运行时前必须完成数据备份、对账、灰度和回滚演练。

## 4. 目标运行拓扑

```mermaid
flowchart TD
    UI[现有 React / TypeScript UI] -->|REST / Upload / SSE| API[TypeScript API / BFF]
    API --> AUTH[Auth + TenantContext]
    API --> CDB[Control DB]
    API --> PDB[Project Stores]
    API --> AW[Pi Agent Worker]
    AW --> PI[Pi AgentSession SDK]
    PI --> TOOLS[白名单业务工具]
    TOOLS --> API
    CDB --> QUEUE[Durable Job Queue]
    QUEUE --> JW[TypeScript Job Worker]
    JW --> PY[Python Compute Sidecar]
    JW --> PDB
    PDB --> OUTBOX[Obsidian Outbox]
    OUTBOX --> OW[Obsidian Worker]
    OW --> VAULT[Managed Markdown]
```

### 组件责任

| 组件 | 唯一责任 | 禁止承担 |
|---|---|---|
| React UI | 页面、交互、展示、REST/SSE 客户端 | Agent 权限判断、数据库真值 |
| TS API | 鉴权、租户、业务 API、事务、事件、Worker 监督 | PDF/Excel 重计算、自由 Agent 编排 |
| Pi Worker | 研究推理、证据综合、结构化草拟 | 业务数据库写入、租户解析 |
| Job Worker | 可恢复长任务、租约、重试、结果投影 | 依赖聊天进程常驻 |
| Python Sidecar | 文档/表格/报告纯计算 | HTTP、Cookie、任务最终状态 |
| Obsidian Worker | outbox 到受管 Markdown 的可靠投影 | 业务真值存储 |

## 5. 范围管理

### 必须保留

- [x] 账号、登录、注册、密码和多租户隔离
- [x] 项目创建、编辑、切换和删除
- [x] 全局上传、项目上传、资料目录和文档版本
- [x] 多格式文档入库
- [x] Evidence 搜索、来源详情、PDF 页图和 Excel 定位
- [x] 流式对话、停止、引导、压缩、恢复和分支
- [x] 研究资产、研究节点和上下文选择
- [x] Memo、专业报告、版本、引用门禁和下载
- [x] 风险与催化剂追踪
- [x] 估值系列、版本、对比、分析和安全派生
- [x] Obsidian 投影
- [x] 产品级 Skills 管理
- [x] 中英文界面和桌面打包配置

### 主动退役

- [x] 多 Harness/Agent 选择器
- [x] Host / Runner 管理页面
- [x] 通用终端、环境和 worktree UI
- [x] TUI 镜像和 transcript forwarder
- [x] 通用 MCP Server 配置
- [x] Harness-specific approval / model / mode UI
- [x] cc-haha 运行依赖
- [x] tmux 运行依赖
- [x] Omnigent Server / Host / Runner 生产入口

### 暂不包含

- [ ] 全新视觉重设计
- [ ] 新的通用多 Agent 平台
- [ ] 全量 TypeScript 重写 PDF/Office/Excel 解析库
- [ ] 在首期同时完成多实例云原生化
- [ ] 自动投资决策或交易执行

## 6. 分支与开发规则

### 分支

- 实施分支：`codex/ts-pi-web-refactor-20260813`
- 基线分支：`main`
- 架构文档提交：`c62eb91`（最终分支中的等价提交）
- 功能提交应按模块拆分，避免一次提交同时修改前端、数据迁移和旧运行时退役。

### 提交建议

```text
chore: restore TypeScript workspace skeleton
feat(api): add canonical project and session endpoints
feat(agent): embed Pi AgentSession worker
feat(web): switch chat to canonical session events
feat(research): add document and evidence stores
feat(jobs): add durable ingest pipeline
test(migration): reconcile legacy evidence lineage
chore(runtime): retire Omnigent startup path
```

### Definition of Ready

一项任务进入开发前必须具备：

- [ ] 明确用户价值或迁移价值
- [ ] 明确输入、输出和错误行为
- [ ] 明确租户/项目权限边界
- [ ] 明确数据库和文件副作用
- [ ] 明确幂等与失败恢复方式
- [ ] 明确测试类型和验收证据
- [ ] 明确是否影响旧数据或兼容层

### Definition of Done

一项任务完成必须具备：

- [ ] 代码实现完整，无占位逻辑
- [ ] TypeScript 类型和 Zod schema 一致
- [ ] 单元/集成/安全测试按风险完成
- [ ] 日志不泄漏敏感信息
- [ ] API/数据库/事件文档已同步
- [ ] 前端错误态和加载态可用
- [ ] 相关迁移与回滚策略明确
- [ ] 审核人记录结论和证据

## 7. 总体里程碑

| 阶段 | 目标 | 预计 | 状态 | Gate |
|---|---|---:|---|---|
| Phase 0 | 恢复、冻结与审计 | 3–5 天 | 🟩 已通过 | G0 |
| Phase 1 | TS 平台骨架 | 1 周 | 🟩 已通过 | G1 |
| Phase 2 | Pi 会话最小闭环 | 1 周 | 🟩 已通过 | G2 |
| Phase 3 | 资料与 Evidence | 1–2 周 | 🟩 已通过 | G3 |
| Phase 4 | 资产、Memo 与报告 | 1 周 | 🟩 已通过 | G4 |
| Phase 5 | Tracking、Valuation、Obsidian | 1–2 周 | 🟩 已通过 | G5 |
| Phase 6 | 账号、Skills、i18n、桌面 | 1 周 | 🟨 条件通过 | G6 |
| Phase 7 | 数据迁移、灰度和退役 | 1 周 | 🟨 待发布审核 | G7 |

状态约定：`⬜ 未开始`、`🟦 进行中`、`🟨 待审核`、`🟩 已通过`、`🟥 阻塞`。

## 8. Phase 0：恢复、冻结与审计

### 目标

安全恢复历史 TypeScript + Pi 原型，冻结当前产品基线，建立完整迁移矩阵。

### 开发任务

- [x] 记录 `refs/stash` 当前对象和父提交 SHA（同事已完成，用户确认；本轮不复核）
- [x] 为迁移源码快照建立不会被 Git GC 清理的备份引用（同事已完成，用户确认；本轮不复核）
- [x] 在独立临时 worktree 恢复 `refs/stash^3` 源码
- [x] 禁止在当前脏工作区执行 `git stash pop`（本轮已遵守）
- [x] 在隔离 worktree 恢复根 `package.json`、workspace 和 tsconfig
- [x] 在隔离 worktree 恢复 `apps/*/src` 与 `packages/*/src`
- [x] 在隔离 worktree 恢复 Python compute worker 源码和测试
- [x] 在隔离 worktree 恢复 React canonical API adapter 和相关测试
- [x] 确认原型依赖可从根和 React lockfile 干净重建
- [x] 运行原型 typecheck 并记录结果
- [x] 运行原型单元测试并记录结果
- [x] 对比并整合原型基点之后的全部 `main` 产品提交
- [x] 审计重叠的前端、账号、Skills、追踪和估值文件
- [x] 冻结当前 API route inventory：187 项
- [x] 冻结当前 SQLite table inventory：58 项
- [x] 冻结当前事件类型和关键 UI 页面
- [x] 使用 PDF/XLSX/XLSM/DOCX/PPTX/CSV/Markdown 黄金 fixture 验收
- [x] 建立 capability disposition：replacement / external-cloud-proxy / intentional-retire
- [x] 为兼容矩阵每项建立代码 owner 和验收测试

### 交付物

- [x] 原型恢复说明与 commit/tree SHA：`docs/ts_pi_prototype_buildability_audit_20260813.md`
- [x] 当前基线清单：`docs/legacy_migration_baseline.json`
- [x] 迁移兼容矩阵：`docs/legacy_compatibility_matrix.json`
- [x] 重叠改动整合记录：最终 Git 提交序列与验收报告
- [x] 可执行 backlog：本总控各 Phase 清单
- [x] 风险初版与最终风险状态

### G0 审核

- [x] 所有关键路由、表、页面和 Worker 已分类
- [x] 无默认兜底的“以后再看”项
- [x] 原型源码与编译产物边界明确
- [x] 当前未跟踪目录没有被误提交
- [x] 备份按用户确认由同事完成且本轮免检；黄金 fixture 可重复生成
- [x] Node、Pi、Python 版本已锁定并记录
- [x] 审核结论已记录在 [[#阶段 Gate 审核记录]]

## 9. Phase 1：TypeScript 平台骨架

### 目标

建立不依赖 Omnigent 的标准 TypeScript API、数据库、契约和服务生命周期。

### 开发任务

- [x] 建立 npm workspaces 与 project references
- [x] 创建 `packages/contracts`
- [x] 创建 `packages/core`
- [x] 创建 `packages/db`
- [x] 定义统一 DomainError 与 HTTP 映射
- [x] 定义 TenantIdentity / TenantContext
- [x] 建立 Control DB migration
- [x] 建立 Project CRUD repository
- [x] 建立 session / operation / event repository
- [x] 建立 Fastify API composition root
- [x] 实现 development auth
- [x] 实现 request ID 和结构化日志
- [x] 实现 canonical `/health` 与 Worker ready probe
- [x] 实现 Project CRUD canonical API
- [x] 实现 session CRUD 骨架
- [x] 建立 SSE replay 基础设施
- [x] 新建前端 API runtime adapter
- [x] 保持现有 UI 样式不变接入项目 API
- [x] 建立服务 start/status/logs/stop 管理脚本

### G1 审核

- [x] 前端可通过 TS API 创建、编辑、切换和删除项目
- [x] A/B 租户互不可枚举项目
- [x] API 重启后数据完整
- [x] 浏览器不能提交 namespace 覆盖服务端身份
- [x] unknown API route 返回 JSON 404，不落入 SPA 页面
- [x] 所有跨包类型来自 contracts
- [x] 无 Omnigent 运行时依赖进入新 API 进程图

## 10. Phase 2：Pi 会话最小闭环

### 目标

使用 Pi SDK 完成 session、流式回答、打断、压缩和恢复，不引入通用 Harness。

### 开发任务

- [x] 固定 Pi SDK 版本并记录兼容性
- [x] 定义薄运行时 Port，隔离业务代码与 Pi SDK 类型
- [x] 创建 Agent Worker IPC contract
- [x] 使用 `child_process.fork` 启动 Worker
- [x] 实现最小环境变量 allowlist
- [x] 创建/恢复每 session 独立 AgentSession
- [x] 关闭 Pi 默认工具和自动资源发现
- [x] 实现 prompt
- [x] 实现 steer
- [x] 实现 interrupt
- [x] 实现 compact / abortCompaction
- [x] 实现 session dispose
- [x] 实现 Pi event -> canonical event mapper
- [x] 实现 durable append 后再 SSE publish
- [x] 实现 Worker crash operation reconciliation
- [x] 实现 control-plane restart reconciliation
- [x] 建立 fake model / fake agent 测试
- [x] 前端 Chat Store 切换到 session/operation/event
- [x] 实现 REST replay + SSE cursor/reconnect

### G2 审核

- [x] 16 个并发 session 不串流
- [x] 同一 session 并发 prompt 返回 409
- [x] steer 只进入正确运行回合
- [x] interrupt 幂等且 UI 状态收敛
- [x] SSE 断线恢复不重复、不丢 durable event
- [x] Worker 崩溃不终止 API
- [x] Worker 崩溃后下一回合能创建干净进程
- [x] Pi 子进程没有 Cloud Cookie/refresh secret
- [x] Pi 无 shell、任意 FS、数据库和任意网络工具

## 11. Phase 3：资料与 Evidence

### 目标

打通上传、持久化任务、Python 计算、Evidence 搜索和来源复核。

### 开发任务

- [x] 创建 research-store
- [x] 定义 Document / DocumentVersion / Evidence schema
- [x] 实现流式 multipart upload
- [x] 实现全局 upload batch/item/route
- [x] 实现 source folder tree 与 assignment
- [x] 建立 durable job queue
- [x] 建立 claim/lease/heartbeat/retry/cancel
- [x] 定义 ComputeRequest / ComputeResponse
- [x] 实现 Python `--once` NDJSON Sidecar
- [x] 实现 PDF 抽取与页图
- [x] 实现 XLSX/XLSM 抽取
- [x] 实现 DOCX/PPTX/CSV/Markdown/TXT 抽取
- [x] 实现 path/checksum/artifact 校验
- [x] 实现 compute result projector
- [x] 实现 evidence search/detail API
- [x] 实现 PDF page 与 Excel cell/range API
- [x] 注册 Pi `evidence.search` 工具
- [x] 注册 Pi `evidence.get` 工具
- [x] 接入资料 UI、上传 UI 和来源面板

### G3 审核

- [x] 所有黄金资料抽取与定位通过
- [x] XLSM/VBA 源文件不被修改
- [x] 坏文件和 zip bomb 有明确失败状态
- [x] 路径穿越、symlink 越界被拒绝
- [x] 跨租户文档、Evidence 和下载返回 404
- [x] Pi 引用可点击到原始页/单元格
- [x] 不存在的 Evidence ID 不显示为已验证引用
- [x] Job Worker 崩溃和 lease 过期可恢复

## 12. Phase 4：研究资产、Memo 与报告

### 目标

恢复研究资产、Memo、专业报告、版本历史和 Citation Gate。

### 开发任务

- [x] 实现 Research Asset CRUD 与 immutable versions
- [x] 实现 evidence relations
- [x] 实现 asset context selection
- [x] 实现受限 workspace/research 写入工具
- [x] 实现 `memo.generate` durable handler
- [x] 实现 `report.generate` durable handler
- [x] 实现 Memo/report artifact renderer
- [x] 实现 Markdown/HTML/PDF/JSON 产物
- [x] 实现 citation whitelist
- [x] 实现 claim-level Citation Gate
- [x] 实现一次有界修复与 needs_review 降级
- [x] 实现 Memo/report series 与 current version
- [x] 实现 adjacent version diff
- [x] 接入笔记、资产、Memo、历史 UI
- [x] 恢复富内容块安全渲染

### G4 审核

- [x] 版本创建不覆盖历史文件
- [x] 同 job 重放不创建重复 current version
- [x] 事实句引用属于当前项目且能解析
- [x] 无证据内容明确标识待复核/资料未覆盖
- [x] HTML 产物无脚本、表单、远程资源和父页面访问
- [x] 生成失败不升级 current version
- [x] 产物 checksum、大小和来源索引可审计

## 13. Phase 5：Tracking、Valuation、Obsidian

### 目标

迁移长期研究跟踪、估值工作流和知识投影。

### Tracking

- [x] items / versions / canonical key
- [x] watch rules
- [x] scan jobs
- [x] alerts 生命周期
- [x] item timeline
- [x] `not_mentioned` 与失效/撤回语义分离
- [x] 当前瀑布流 UI 接入

### Valuation

- [x] model series / immutable versions
- [x] workbook nodes / metric facts
- [x] deterministic adjacent diff
- [x] materiality summary
- [x] Agent analysis schema
- [x] evidence ownership validation
- [x] safe derive workbook
- [x] `Agent_Analysis` 审计页
- [x] 加入项目资源的显式动作
- [x] 当前估值 UI 接入
- [x] A 股/港股证券身份目录、ticker/name 校验与身份审计

### Obsidian

- [x] transactional outbox
- [x] atomic managed Markdown write
- [x] note registry 与 checksum
- [x] retry / reconcile
- [x] `AUTO` / `USER` 区域保护
- [x] Vault 冲突和只读错误处理

### G5 审核

- [x] Tracking 重复扫描不产生重复版本/提醒
- [x] 新版未提及旧事项时不自动判定失效
- [x] 估值抽取优先使用确定性数据
- [x] Agent 建议不能直接覆盖源 workbook
- [x] 模糊定位、公式、表头和越界数值不自动写入
- [x] 派生模型与加入资源是两个独立动作
- [x] Obsidian USER 区在重复投影后字节级保留
- [x] stale job、outbox lag 和冲突可观测

## 14. Phase 6：账号、Skills、i18n 与桌面

### 目标

补齐正式产品边界和可安装发布形态。

### 开发任务

- [x] Cloud Account login/register/refresh/logout
- [x] HttpOnly / SameSite / Secure Cookie
- [x] refresh token 加密存储
- [x] cloud 不可达时禁止静默降级 development
- [x] 账号用量、账单和反馈代理
- [x] 用户资料和 `preferred_locale` 更新
- [x] 用户 Skills 列表、安装、启用、禁用和删除
- [x] Skill version/checksum/tool allowlist
- [x] Skill 不能扩大服务端权限
- [x] 中英文 key 和格式化回归
- [x] Electron 启动 TS API/Job/Obsidian Worker
- [x] Electron 退出时清理拥有的子进程
- [x] macOS arm64 package 与 packaged smoke
- [x] Windows x64 构建配置、资源校验与进程树回收测试
- [x] packaged data path 与升级保留策略

### G6 审核

- [x] Cloud 与 development 两种模式显式、互不混淆
- [x] Cookie 和跨租户测试通过
- [x] 用户 Skill 不获得未声明工具
- [x] 中英文关键页面无缺失 key
- [x] 桌面包不包含运行时 Omnigent/cc-haha/tmux 依赖
- [x] macOS 安装、首次启动、退出和重启 smoke 通过
- [ ] Windows x64 原生安装与升级 smoke（需 Windows 构建机）
- [x] 用户数据目录不会被覆盖或删除

## 15. Phase 7：数据迁移、灰度与退役

### 目标

无损迁移真实数据，切换正式入口，验证后退役旧运行时。

### 数据迁移

- [x] 旧库只读打开
- [x] dry-run 零写入
- [x] manifest 与 checkpoint
- [x] namespace/project 映射
- [x] documents/versions/evidence
- [x] assets/context/relations
- [x] sessions 与可迁移历史
- [x] Memo/report/workflow
- [x] tracking
- [x] valuation
- [x] Obsidian outbox/registry
- [x] 行数与 checksum 对账
- [x] Evidence 引用闭合
- [x] quarantine 记录
- [x] 二次执行幂等

### 灰度

- [ ] 新 API 读取迁移副本
- [ ] 冻结问题集 A/B 对比
- [ ] 内部用户试用
- [ ] 观察 SSE、Pi、job、citation、provider 指标
- [ ] 冻结旧系统写入
- [ ] 执行最终增量迁移
- [ ] 正式入口切换
- [ ] 完成回滚演练

### 旧运行时退役

- [x] 默认启动清单移除 Omnigent Server
- [x] 移除 Host / Runner
- [x] 移除 native bridge / forwarder
- [x] 移除 tmux 依赖
- [x] 移除 cc-haha 依赖
- [x] 关闭 terminal/environment/MCP/policy 产品路由
- [x] canonical 产品入口移除 Harness picker 和终端 UI
- [x] 更新 README、部署和故障手册及机器退役门
- [x] 旧数据备份由用户确认同事完成；本轮按指示不检查

### G7 最终审核

- [x] 所有关键能力自动验收通过
- [x] 备份按用户确认由同事完成；本轮免检，不声明独立恢复验证
- [x] 自动迁移 fixture 报告无不可解释差异
- [x] 新生产进程图不包含旧运行时
- [ ] 观察期内无 P0/P1 未解决问题
- [ ] 回滚责任人和条件明确
- [ ] 发布负责人签字
- [ ] 数据负责人签字
- [ ] 安全负责人签字
- [ ] 产品负责人签字

## 16. 审核机制

### 16.1 设计审核

在实现新模块前检查：

- [ ] 是否属于确定性业务还是 Agent 推理
- [ ] 是否能通过普通 API 完成而无需 Agent tool
- [ ] 权威数据存放在哪里
- [ ] 事务和 outbox 边界在哪里
- [ ] 身份和项目上下文从哪里获得
- [ ] 失败后如何恢复
- [ ] 是否引入新的常驻进程
- [ ] 是否扩大 Pi 权限
- [ ] 是否影响数据迁移或回滚

### 16.2 代码审核

每个 PR 至少检查：

- [ ] 变更范围与任务一致
- [ ] 无顺带重构或无关格式化
- [ ] 输入/响应使用共享 contract
- [ ] 跨租户资源统一 404
- [ ] 路径已做 lexical + realpath 校验
- [ ] 写操作具备幂等或版本冲突控制
- [ ] 事件先持久化再发布
- [ ] Job completion 有 lease/token 校验
- [ ] Agent 工具使用服务端 session context
- [ ] Python 没有获得业务秘密
- [ ] 日志经过脱敏
- [ ] 测试能证明关键失败路径

### 16.3 阶段 Gate 审核规则

每个 Gate 必须有：

1. 范围清单；
2. 自动化测试结果；
3. 手工验证记录；
4. 未解决问题；
5. 数据/安全影响；
6. 明确结论：通过、条件通过或不通过；
7. 审核人和日期。

“代码已完成”不等于 Gate 通过。“测试以后补”只能判定为不通过或条件通过。

## 17. 阶段 Gate 审核记录

| Gate | 日期 | 结论 | 审核人 | 证据 | 条件/问题 |
|---|---|---|---|---|---|
| G0 | 2026-08-14 | 🟩 通过 | Codex（代码） | 原型审计、187 route / 58 table baseline | 备份按用户指示标记完成且不复核 |
| G1 | 2026-08-14 | 🟩 通过 | Codex（代码） | contracts/core/db/API/UI adapter 全量测试 | 无代码阻塞 |
| G2 | 2026-08-14 | 🟩 通过 | Codex（代码） | Pi、SSE、16 会话并发、重启与 crash recovery | 真实 provider soak 属发布项 |
| G3 | 2026-08-14 | 🟩 通过 | Codex（代码） | 多格式 ingest、Evidence preview 与安全测试 | 无代码阻塞 |
| G4 | 2026-08-14 | 🟩 通过 | Codex（代码） | Asset/Memo/Report/citation/artifact 测试 | 无代码阻塞 |
| G5 | 2026-08-14 | 🟩 通过 | Codex（代码） | Tracking/Valuation/Obsidian 集成与幂等测试 | 无代码阻塞 |
| G6 | 2026-08-14 | 🟨 条件通过 | Codex（代码） | Cloud Account、Skills、i18n、macOS packaged smoke | Windows x64 原生实包待 Windows 构建机 |
| G7 | 2026-08-14 | 🟨 条件通过 | Codex（代码） | `verify:retirement`、245/245、迁移对账测试 | 待业务/数据/安全/发布负责人签字与生产切换 |

### Gate 记录模板

```markdown
### Gx 审核 — YYYY-MM-DD

- 审核范围：
- 审核人：
- 对应提交：
- 自动测试：
- 手工验证：
- 数据影响：
- 安全影响：
- 未解决问题：
- 结论：通过 / 条件通过 / 不通过
- 附加条件与截止时间：
```

## 18. 总体验收矩阵

| 编号 | 领域 | 验收项 | 方法 | 证据 | 状态 |
|---|---|---|---|---|---|
| A-001 | 架构 | 浏览器只访问 TS API | bundle/static scan | 391 files / forbidden 0 | 🟩 |
| A-002 | 架构 | 新进程图无 Omnigent Host/Runner | process manifest | 退役负测与 packaged info | 🟩 |
| A-003 | 架构 | Pi 通过 SDK Worker 工作 | integration test | Worker ready + session tests | 🟩 |
| A-004 | 架构 | Python 无 HTTP/鉴权/业务事务 | static + process test | compute protocol tests | 🟩 |
| A-005 | 架构 | 长任务使用 durable queue | crash recovery | Job Worker 51 tests | 🟩 |
| F-001 | 项目 | 项目 CRUD 完整 | API + UI | API + React + packaged smoke | 🟩 |
| F-002 | 资料 | 上传、版本和目录完整 | E2E | runtime/document tests | 🟩 |
| F-003 | Evidence | 搜索、详情、PDF/Excel 定位 | golden fixtures | source-preview tests | 🟩 |
| F-004 | 会话 | prompt/steer/interrupt/compact/resume | integration | session control-plane tests | 🟩 |
| F-005 | 资产 | 研究资产与上下文选择 | API + UI | asset-context tests | 🟩 |
| F-006 | Memo | 生成、版本、比较和下载 | E2E | workflow/artifact tests | 🟩 |
| F-007 | 报告 | 专业报告与 provenance | E2E | report job/citation tests | 🟩 |
| F-008 | Tracking | 事项、规则、提醒、时间线 | integration | insights/workflow tests | 🟩 |
| F-009 | Valuation | 版本、对比、分析、派生 | golden workbook | valuation tests + schema v9 | 🟩 |
| F-010 | Obsidian | outbox、投影、冲突、USER 区 | integration | projector 21 + worker 8 | 🟩 |
| S-001 | 安全 | A/B/C 租户隔离 | adversarial tests | tenant isolation suite | 🟩 |
| S-002 | 安全 | 文件路径和 symlink 防护 | security tests | secure-files/resource tests | 🟩 |
| S-003 | 安全 | Pi tool allowlist 不可绕过 | negative tests | agent-runtime/RPC tests | 🟩 |
| S-004 | 安全 | Cookie/token/日志无泄漏 | static + runtime | Cloud proxy/session cipher tests | 🟩 |
| S-005 | 安全 | HTML/产物 sandbox | integration tests | artifact safety tests | 🟩 |
| R-001 | 可靠性 | API 重启状态收敛 | lifecycle test | control-plane restart tests | 🟩 |
| R-002 | 可靠性 | Agent Worker 崩溃恢复 | crash test | worker recovery tests | 🟩 |
| R-003 | 可靠性 | Job lease 过期恢复 | worker test | job queue/worker tests | 🟩 |
| R-004 | 可靠性 | Compute 超时/坏 JSON/大输出 | negative test | compute-client tests | 🟩 |
| R-005 | 可靠性 | SSE backlog/reconnect | load test | 5005 backlog + reconnect | 🟩 |
| D-001 | 数据 | 旧库行数与 checksum 对账 | migration report | migrator reconciliation tests | 🟩 自动化 |
| D-002 | 数据 | Evidence 引用闭合 | reconciliation | evidence ledger tests | 🟩 自动化 |
| D-003 | 数据 | 原文件和旧版本不覆盖 | file audit | snapshot/immutable tests | 🟩 自动化 |
| D-004 | 数据 | 二次迁移幂等 | migration rerun | migrator rerun tests | 🟩 自动化 |
| P-001 | 性能 | 普通 API p95 < 300 ms | benchmark | 未执行正式基准 | ⬜ 发布审核 |
| P-002 | 性能 | Evidence search p95 < 800 ms | benchmark | 未执行正式基准 | ⬜ 发布审核 |
| P-003 | 性能 | 16 会话并发不串流 | load test | 并发隔离通过 | 🟩 |
| U-001 | UI | 当前核心布局无明显退化 | screenshot review | 现有 UI 保留、React render 通过 | 🟨 待产品走查 |
| U-002 | UI | 中英文关键路径完整 | E2E | i18n/React 全量测试 | 🟩 |
| U-003 | UI | 错误、空态、加载态完整 | manual + test | 自动测试通过 | 🟨 待产品走查 |
| REL-001 | 发布 | macOS 安装与升级 | packaged smoke | arm64 目录包 + 隔离 smoke | 🟨 待签名/公证 |
| REL-002 | 发布 | Windows 安装与升级 | packaged smoke | 配置/测试通过 | ⬜ 待 Windows 实包 |
| REL-003 | 发布 | 回滚演练完成 | runbook drill | runbook 已完成 | ⬜ 待目标环境演练 |

## 19. 测试证据台账

> [!tip] 记录方式
> 每次阶段审核前，把关键命令、提交 SHA、测试时间、结果摘要和产物路径登记在此。
> 大型日志只记录路径与 checksum，不直接粘贴全文。

| 日期 | 提交 | 范围 | 命令/场景 | 结果 | 证据路径 | 执行人 |
|---|---|---|---|---|---|---|
| 2026-08-13 | stash `b8c1b97c` | Phase 0 / 根依赖 | `npm ci --no-audit --no-fund` | 通过；611 packages；Pi postinstall 校验通过 | `docs/ts_pi_prototype_buildability_audit_20260813.md` | Codex |
| 2026-08-13 | stash `b8c1b97c` | Phase 0 / TypeScript | `npm run typecheck && npm run build` | 通过 | `docs/ts_pi_prototype_buildability_audit_20260813.md` | Codex |
| 2026-08-13 | stash `b8c1b97c` | Phase 0 / Node | `npm test` | 369/369 通过 | `docs/ts_pi_prototype_buildability_audit_20260813.md` | Codex |
| 2026-08-13 | stash `b8c1b97c` | Phase 0 / Python | `npm run test:compute` | 37/37 通过 | `docs/ts_pi_prototype_buildability_audit_20260813.md` | Codex |
| 2026-08-13 | stash `b8c1b97c` | Phase 0 / React | `type-check`、`test`、`verify:canonical-bundle` | 通过；3385 pass、3 expected fail、1 skipped；forbidden token 0 | `docs/ts_pi_prototype_buildability_audit_20260813.md` | Codex |
| 2026-08-14 | `654c389` | 全部代码门禁 | `npm run verify:retirement` | 通过；TS workspace 379、legacy 65、Python 37、React 3439，矩阵 245/245 | `docs/typescript_pi_web_refactor_completion_20260814.md` | Codex |
| 2026-08-14 | `654c389` | React production | canonical bundle build/scan | 通过；696 files，forbidden token 0 | `docs/typescript_pi_web_refactor_completion_20260814.md` | Codex |
| 2026-08-14 | `654c389` | macOS arm64 | `desktop:package:mac:dir` + `desktop:smoke` | 通过；React/API/project/session/upload/job/Pi/Obsidian | `docs/typescript_pi_web_refactor_completion_20260814.md` | Codex |

### 推荐验证命令

```bash
npm run typecheck
npm test
npm run test:compute
npm run test:security
npm run test:migration
npm --prefix apps/web run test
npm --prefix apps/web run build
```

真实命令以恢复后的 root `package.json` 为准；变更命令时同步更新本节。

## 20. 数据迁移对账台账

| Namespace/项目 | 备份 | Dry Run | 行数 | Checksum | Evidence | Quarantine | 二次幂等 | 结论 |
|---|---|---|---|---|---|---|---|---|
| 自动化黄金 fixture | 用户确认完成且免检 | ✅ | ✅ | ✅ | ✅ | 已验证 | ✅ | 通过 |
| 目标生产环境 | 用户确认完成且免检 | ⬜ | ⬜ | ⬜ | ⬜ | 待运行 | ⬜ | 待数据负责人审核 |

### 单项目必查项

- [ ] 项目元数据和当前版本指针一致
- [ ] 原始文档 checksum 一致
- [ ] Document Version 数量一致
- [ ] Evidence 数量和 locator 可解析
- [ ] Research Asset 与引用关系闭合
- [ ] Memo/report series 和 current version 一致
- [ ] Tracking item/version/rule/alert 关系闭合
- [ ] Valuation series/version/analysis/derived model 关系闭合
- [ ] Obsidian registry/outbox 可重新投影
- [ ] 无路径指向另一个 namespace

## 21. 风险登记

| ID | 风险 | 概率 | 影响 | Owner | 缓解措施 | 触发信号 | 状态 |
|---|---|---|---|---|---|---|---|
| R-01 | 历史原型与当前 main 漂移 | 高 | 高 | Codex | 逐提交整合并全量回归 | 大量重叠冲突 | 🟩 已关闭 |
| R-02 | 数据迁移遗漏隐式关系 | 中 | 高 | 数据负责人 | 58 表矩阵、引用闭合、checksum 与 quarantine | 真实数据出现不可解释差异 | 🟨 代码已缓解，待生产对账 |
| R-03 | 前端绑定旧事件模型 | 高 | 中 | Codex | canonical Adapter/Event Mapper 与 bundle scan | 生产 bundle 出现旧端点 | 🟩 已关闭 |
| R-04 | Pi SDK 版本变化 | 中 | 中 | 开发负责人 | 固定 0.83.0、薄适配层、依赖门禁 | SDK type/build 变化 | 🟨 持续监控 |
| R-05 | Agent 权限过大 | 中 | 高 | 安全负责人 | no default tools + 8 个 allowlist RPC | 出现 shell/任意路径需求 | 🟩 已缓解 |
| R-06 | SQLite 锁竞争 | 中 | 中 | 待定 | WAL、短事务、压测 | busy/timeout 增多 | 🟦 开放 |
| R-07 | Python Sidecar 性能不足 | 中 | 中 | 待定 | 并发池、超时、基准 | 队列积压 | 🟦 开放 |
| R-08 | 强规则只存在 Prompt | 高 | 高 | Codex | 下沉 schema、citation、identity 与业务 gate | 错误内容成功入库 | 🟩 已关闭 |
| R-09 | 一次切换范围过大 | 中 | 高 | 发布负责人 | 模块提交、离线迁移、灰度 runbook | 回归无法定位 | 🟨 待环境演练 |
| R-10 | 旧运行时长期成为 fallback | 中 | 中 | Codex | 245 项退役门、入口退出 78 | 新旧双写持续存在 | 🟩 已关闭 |
| R-11 | 根测试隐式依赖 Python venv | 中 | 中 | 开发负责人 | `npm run setup` 统一创建 compute venv | 新环境 compute ENOENT | 🟩 已缓解 |
| R-12 | Electron 打包链存在弃用传递依赖 | 中 | 中 | 发布负责人 | packaged smoke 已通过；后续单独升级 | 供应链告警或构建不兼容 | 🟨 持续监控 |
| R-13 | React production bundle 大 chunk | 高 | 低 | 前端负责人 | 真实基准后按路由动态加载 | 首屏和内存指标超标 | 🟨 发布性能项 |
| R-14 | Windows 原生包未在 Windows 构建机验证 | 中 | 中 | 发布负责人 | 在 Windows x64 执行 setup/package/smoke | 安装或 frozen compute 失败 | 🟦 开放 |
| R-15 | macOS 外部分发未签名公证 | 高 | 中 | 发布负责人 | CI 配置 Developer ID 与 notarization | Gatekeeper 阻止启动 | 🟦 开放 |

### 风险关闭标准

风险只有在缓解措施已经实现且有证据时才能关闭；“目前没有发生”不等于关闭。

## 22. 架构决策记录

| ADR | 决策 | 状态 | 日期 | 理由 | 影响 |
|---|---|---|---|---|---|
| ADR-001 | 使用传统 TS BFF，不新建通用 Agent Server | 建议接受 | 2026-08-13 | 业务路由更直接 | 主控制面重构 |
| ADR-002 | Pi 使用 SDK + 子进程 Worker | 建议接受 | 2026-08-13 | 类型与故障隔离兼得 | 新 AgentPort/IPC |
| ADR-003 | Pi 只使用白名单业务工具 | 建议接受 | 2026-08-13 | 最小权限 | 删除默认 coding tools |
| ADR-004 | 长任务与 Agent 回合解耦 | 建议接受 | 2026-08-13 | 可恢复、可审计 | durable jobs |
| ADR-005 | Python 仅保留计算 Sidecar | 建议接受 | 2026-08-13 | 保留成熟生态 | NDJSON stdio 协议 |
| ADR-006 | 保留现有 UI，替换适配层 | 建议接受 | 2026-08-13 | 降低迁移变量 | API/store 大改 |
| ADR-007 | 首期 SQLite，预留 PostgreSQL repository | 建议接受 | 2026-08-13 | 本地优先 | 云端后续演进 |

### 新 ADR 模板

```markdown
### ADR-XXX：标题

- 日期：
- 状态：提议 / 接受 / 拒绝 / 已替代
- 背景：
- 决策：
- 替代方案：
- 正面影响：
- 负面影响：
- 验证方式：
```

## 23. 问题与阻塞

| ID | 类型 | 问题 | Owner | 需要的决策/输入 | 截止 | 状态 |
|---|---|---|---|---|---|---|
| Q-01 | 产品 | 首发目标是桌面、单机 Web 还是多实例云？ | 产品负责人 | 当前同时支持本地桌面/单机 Web；多实例云另立项目 | 发布前 | 🟨 待确认 |
| Q-02 | 模型 | 模型统一走云网关还是保留本地 provider？ | 模型负责人 | Cloud 仅 platform gateway；本地桌面保留 server-side provider | 已决策 | 🟩 已关闭 |
| Q-03 | Skills | Skills 市场是否首发必需？ | 产品负责人 | 租户级 Skills 已完整保留 | 已实现 | 🟩 已关闭 |
| Q-04 | 会话 | 是否完整迁移历史会话和 fork 语义？ | 数据负责人 | 迁移器与 fork lineage 已实现；真实范围待数据审核 | 发布前 | 🟨 待确认 |
| Q-05 | Obsidian | 默认常驻还是可选能力？ | 产品负责人 | Worker 常驻，未配置 Vault 时健康空闲 | 已实现 | 🟩 已关闭 |
| Q-06 | 工作区 | 未跟踪编译产物何时归档/清理？ | 仓库负责人 | 本轮未覆盖、未提交用户既有目录 | 后续维护 | 🟨 待确认 |
| Q-07 | Git | 是否给 TS/Pi stash 建永久 tag/ref？ | 仓库负责人 | 用户确认同事已备份，本轮不检查 | 用户已裁决 | 🟩 已关闭 |

## 24. 周报模板

```markdown
## 周报 YYYY-MM-DD

### 本周目标
- 待填写

### 已完成
- [x] 待填写

### 验证证据
- 提交：
- 测试：
- 截图/日志/报告：

### 未完成及原因
- [ ] 待填写

### 风险变化
- 新增：
- 升级：
- 关闭：

### 需要审核/决策
- 待填写

### 下周计划
- [ ] 待填写
```

## 25. 发布切换清单

### 切换前

- [ ] 发布候选提交冻结
- [ ] 所有 G0–G7 通过
- [ ] P0/P1 问题清零
- [ ] 真实 provider soak 通过
- [x] 备份按用户确认由同事完成；本轮按明确指示不检查
- [ ] 最终增量迁移演练通过
- [ ] 监控面板和报警阈值就绪
- [ ] 回滚负责人和命令确认
- [ ] 用户通知和维护窗口确认

### 切换中

- [ ] 停止旧系统写入
- [ ] 记录旧系统最终水位
- [ ] 执行最终增量迁移
- [ ] 运行 reconciliation
- [ ] 启动新服务
- [ ] 健康检查通过
- [ ] 核心用户路径 smoke 通过
- [ ] 切换入口
- [ ] 观察错误率、SSE、jobs、Pi 和数据库锁

### 切换后

- [ ] 30 分钟检查
- [ ] 2 小时检查
- [ ] 24 小时检查
- [ ] 72 小时检查
- [ ] 一周观察期完成
- [ ] 旧服务保持关闭
- [ ] 旧数据保持只读
- [ ] 形成发布复盘

### 回滚条件

- 数据对账出现不可解释差异；
- Evidence 链接大面积失效；
- 出现跨租户或路径安全问题；
- Job 大规模不可恢复；
- provider 正常但 Agent Worker 系统性失败；
- 核心研究路径持续不可用。

> [!danger] 回滚限制
> 不能让旧运行时继续写已被新 schema 升级的数据库。安全回滚必须恢复切换前旧库
> 快照，并保持新系统数据独立留存用于后续对账。

## 26. 会议与审核记录

### 2026-08-13 — 项目启动

- 结论：采用传统 Web + TypeScript + Pi Agent SDK 的改造方向。
- 分支：`codex/ts-pi-web-refactor-20260813`。
- 已完成：完整架构改造方案。
- 待办：恢复历史 TS/Pi 原型、冻结当前基线、形成迁移矩阵。

### 会议记录模板

```markdown
### YYYY-MM-DD — 会议主题

- 参会人：
- 背景：
- 结论：
- 决策：
- 待办：
  - [ ] 任务 — Owner — 截止时间
- 风险：
- 相关 ADR/Gate：
```

## 27. 变更日志

| 日期 | 变更 | 作者 |
|---|---|---|
| 2026-08-13 | 创建开发总控、阶段计划、审核与验收框架 | Codex |
| 2026-08-13 | 按用户确认将历史源码备份标记为已完成，不做重复检查 | Codex |
| 2026-08-13 | 完成 TS/Pi 原型隔离恢复与可构建性审计，登记验证证据和非阻断问题 | Codex |
| 2026-08-14 | 完成传统 Web 架构改造、现有 UI 接线、账户/Skills/i18n/Tracking/Valuation 合并 | Codex |
| 2026-08-14 | 严格退役门通过：187 routes、58 tables、245/245 最终状态 | Codex |
| 2026-08-14 | macOS arm64 目录包与隔离 packaged smoke 通过 | Codex |
| 2026-08-14 | 总控状态更新为代码完成、待业务和发布审核 | Codex |

## 28. 相关资料

- 架构基线：`docs/typescript_pi_web_refactor_plan_20260813.md`
- 原型可构建性审计：`docs/ts_pi_prototype_buildability_audit_20260813.md`
- 最终实施与验收：`docs/typescript_pi_web_refactor_completion_20260814.md`
- 机器兼容矩阵：`docs/legacy_compatibility_matrix.json`
- 旧运行时退役清单：`docs/legacy_retirement_checklist.md`
- 桌面发布说明：`apps/desktop/README.md`
- 当前分工：[[分工]]
- 协同背景：[[飞书投资云]]
- 当前系统手册：`docs/private_fund_system_modules_and_beginner_guide_20260720.md`
- 当前 Skills/Tools：`docs/private_fund_skills_and_mcp_tools.md`
- 历史 Pi 测试计划：`docs/pi_global_agent_memory_test_plan_20260723.md`

> [!todo] 下一动作
> 由产品、数据、安全和发布负责人审核
> `docs/typescript_pi_web_refactor_completion_20260814.md`；随后在 Windows x64
> 构建机执行原生安装包 smoke，并在目标环境完成 provider soak、迁移演练和发布签字。
