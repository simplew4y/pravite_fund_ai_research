# BankerToolBench 接入与跑分追踪

> 状态：调研完成，未动代码。最后更新 2026-08-28。
> 本文档是 BTB 接入工作的**唯一进度锚点**，每次跑分后回来更新「跑分记录」。
> 具体执行步骤见 [bankertoolbench_handoff_20260828.md](./bankertoolbench_handoff_20260828.md)。

## 1. 目标

把私募投研 agent 接到 [BankerToolBench][btb]（下称 BTB）上拿到可对外引用的分数，并通过 A/B 对照
把「底模能力」和「我们的 agent 设计价值」拆开。

[btb]: https://github.com/Handshake-AI-Research/bankertoolbench

**不做**：自建 benchmark。理由不是工作量，而是**没有对照组** —— BTB 的价值有一半在于 502 名投行
专家标注 + 公开 paper + 其他 agent 的公开分数。自建的只能跟自己比，对内对外都没有说服力。
（廉价版本保留：等 adapter 跑通后，用同一套 Harbor + gandalf-the-grader 框架攒 10~20 个我们
真实业务的任务 + rubric，边际成本很低。不急。）

## 2. BTB 是什么（已核实）

- 100 个投行端到端任务，产出 Excel / PPT / Word 多文件交付物。
- 打包成 [Harbor][harbor] task suite，任何 Harbor 兼容 agent harness 都能跑。
- 评分由 gandalf-the-grader（agentic verifier）执行，rubric 平均 150 条，每条二元
  pass/fail，按 1/3/5/10 加权，任务分 = 加权通过率。
- 人类完成单任务平均 5 小时（最长 21 小时）。

[harbor]: https://github.com/laude-institute/harbor

### 容器里 agent 实际能拿到什么

| 类别 | 内容 |
|---|---|
| MCP 工具 | VDR（行情/财务/分析师预测）、SEC EDGAR（10-K/10-Q/8-K/proxy）、Company Logos |
| 输入文件 | 任务自带 xlsx/pdf，落在 `/home/agent/workspace/` |
| Python 库 | openpyxl、xlsxwriter、xlrd、python-pptx、reportlab、pypdf、pdfplumber、python-docx、odfpy、pandas、numpy、matplotlib、seaborn、pillow |
| 系统工具 | LibreOffice headless（Excel 公式重算）、poppler-utils、nodejs/npm、tmux |
| 网络 | `task.toml` 里 `allow_internet = true`（agent 要连模型 API），但 system prompt 明令禁止用它做资料检索 |

**BTB 本身不发 skill**，只发一个 system prompt（`prompts/system_prompt.j2`）。skill 由 agent 侧
带入 —— 这是我们的注入点，Harbor 支持 `agents[].skills`。

### 关键路径与约束

- **只有 `/home/agent/workspace/banker_workspace/deliverables/` 会被评分**
  （见 `adapters/btb/adapter.py` 里 `grader.toml` 的 `workdir`）。
- 默认只把 `final_prompt` 给 agent；`prompt_context` / `formatting_context` 需要显式
  `--include-prompt-context` / `--include-formatting-context`。**paper 主结果两个都是关的**，
  要对齐 paper 就保持关闭。
- 默认 agent timeout 3000s / 任务，verifier timeout 1800s。
- openpyxl 写公式不算值，必须 `soffice --headless --convert-to xlsx` 重算后才能读到数，
  且输出目录不能与源文件同目录。BTB 的 system prompt 用了整段 `<FORMULA_RECALCULATION_RULES>`
  讲这件事 —— 说明是普遍失败点。

## 3. 我们能不能接（已实测）

### 结论：能，接的是 cc-haha 这一层 CLI

Harbor 内置 `claude-code` agent（`harbor/agents/installed/claude_code.py`，1900 行），
而 cc-haha 是 Claude Code 的 fork —— 这是最大的利好，等于现成 90%。

**已实测通过**（在本 cloud 容器内，非 BTB 环境）：

- `bun install` 后 `claude-haha --verbose --output-format=stream-json
  --permission-mode=bypassPermissions --print` 正常启动，init 事件完整输出 tools /
  mcp_servers / model / `apiKeySource: ANTHROPIC_API_KEY`。唯一失败是连不上 LiteLLM
  （本容器没起 4000 端口），与 harness 无关。
- `bin/claude-haha` 会 `cd $ROOT_DIR`，但 `preload.ts` 读 `CALLER_DIR` 再 `process.chdir()`
  回来 —— 在 `/home/agent/workspace` 下调用，cwd 正确。
- cc-haha 支持 `--print` / `--output-format` / `--mcp-config` / `--strict-mcp-config` /
  `--append-system-prompt` / `--max-turns` / `--settings` / `--plugin-dir`，
  MCP 也读 `$CLAUDE_CONFIG_DIR/.claude.json` 的 `mcpServers` —— 正是 Harbor 注入
  BTB 三个 MCP server 的方式。
- Harbor 捞 trajectory 用 `rglob("sessions/projects/**/*.jsonl")`，不写死 `-app` 这个
  cwd slug，所以 cwd 为 `/home/agent/workspace` 也能捞到。
- `ClaudeCode.run()` 带 `@with_prompt_template` 装饰器 —— BTB 的 `system_prompt.j2` 能直接生效。

### 关于 Omnigent：不是「不能」，是「不值」

Harbor 的 agent adapter 是**宿主机上的 Python 类**，可以 `exec()` 任意命令、
`upload_file` / `download_file`，甚至在容器里起常驻进程再轮询；BTB 用 docker-compose，
Harbor 还有 `service_exec` 支持多 service。所以 Omnigent 作为 compose service 跑起来
理论上做得到。但：

1. Omnigent 给 claude 的**输入路径是 tmux send-keys**，为「人在浏览器里打字」设计。BTB 里没有人打字。
2. `claude_native_bridge.py` 模块注释明确：MCP server 对外只暴露
   「workspace `sys_os_*` tools outside an active turn，active-turn Omnigent tools
   **via a per-turn relay**」—— **私募工具只在 Omnigent harness turn 活跃期间对 claude 可见**。
   要让它们在 BTB 里可用，就得把 server + runner + 会话状态全搬进容器。

投入极大，BTB 一分不多给。**不做。**

## 4. 资产盘点：哪些能带进 BTB

| 资产 | 位置 | 能否带入 | 说明 |
|---|---|---|---|
| cc-haha 执行外壳 | `cc-haha/` | ✅ | 实测通过。**但不含任何私募逻辑** —— grep `private_fund` / `私募` / `finsagent` / `finrobot` / `omnigent` 全为空，是纯 Claude Code fork |
| 8 个私募金融 skill | `omnigent/omnigent/resources/private_fund_skills/` | ⚠️ 需改写 | 见 4.1 |
| 13 个前端设计 skill | `.agents/skills/` | ❌ | brandkit / gpt-taste / minimalist-ui 等，全是网页设计。带入大概率**减分**（把 agent 往落地页审美带 + 白吃 context） |
| finrobot HTML 渲染器 | `finrobot/finrobot_equity/core/src/modules/html_template_professional.py` | ⚠️ 形态错配 | 1065 行纯函数、只依赖 `re`，主入口 `render_professional_html_report(data) -> str`，真的可复用。但渲染的是**股票研究报告**（评级/目标价/催化剂/散户情绪 → HTML→PDF），BTB 四条线是 DCM/ECM/Levfin/M&A，要的是 pitch deck / 财务模型 / memo |
| `FinSagent/build_ppt.py` | `FinSagent/` | ❌ | 1688 行，但是**一次性脚本，硬编码生成一份特定 PPT**（文件头："Build DCI-PageIndex 路由增强 PPT from scratch"）。全仓库**零 caller**。不是可复用库 |
| `private_fund_*` RAG 工具 | `omnigent/omnigent/tools/builtins/` | ❌ | 是对**用户上传 PDF** 做 RAG。BTB 不给 PDF 语料，给的是 EDGAR + VDR 的 MCP —— **没有输入可咬** |
| FinSagent vLLM / web-search | `FinSagent/` | ❌ | BTB system prompt 的 `<SECURITY>` 段明令禁止联网检索（点名禁 requests/curl/wget/browser），容器里也起不了 vLLM |

### 4.1 8 个私募 skill 的具体情况

`omnigent/omnigent/resources/private_fund_skills/`：

`private-fund-valuation-metrics`、`private-fund-valuation-impacts`、
`private-fund-risk-catalyst-tracking`、`private-fund-memo`、`private-fund-report`、
`private-fund-report-update`、`private-fund-node`、`private-fund-knowledge-base`

**不能直接搬**，三个原因：

1. 深度耦合 Omnigent MCP 工具 —— 8 个 skill 共 28 处 `mcp__omnigent__*` 调用
   （`private_fund_dataset_search` 6、`source_detail` 5、`research_context` 4…）。
   BTB 容器里没有这些工具，skill 一加载 agent 就去调不存在的东西。
2. 输出形态不对 —— 多数是「回传定形 JSON 给 Omnigent 追踪系统」或「生成版本化 memo」，
   不是产出 xlsx/pptx/docx 交付物。
3. 依赖 Omnigent 会话概念 —— `用户选择的问题上下文`、`memo:<mv_...>` 版本标记、
   `dataset_id`、版本谱系。BTB 里全不存在。

**但里面的领域知识是真金**，改写后可直接用。例：valuation-metrics 里的

- Forward PE 只认 Forward/FWD/NTM/FY1，绝不用 TTM/trailing 顶替
- 累计 YTD 推单季度，必须口径、单位、币种、财年基准全部一致
- 百分比归一化为小数；2.1 个百分点 → `0.021`
- 冲突候选值报 warning，不许平均、不许静默选低置信

路径是**剥离 Omnigent 工具依赖 + 输出目标换成文件交付物**，骨架和纪律都能留。

## 5. 接入要动的地方

| # | 内容 | 量级 |
|---|---|---|
| 1 | Harbor 自定义 agent 类：subclass `ClaudeCode`，override `install()`（装 bun + cc-haha）与可执行名 `claude` → `claude-haha`、version command | ~100 行 |
| 2 | BTB `adapters/btb/template/environment/Dockerfile` 预装 bun + cc-haha（否则 100 个 task 各装一遍） | 几行 |
| 3 | 模型路由：容器内 `127.0.0.1:4000` 不通，`ANTHROPIC_BASE_URL` 指向 `host.docker.internal:4000`；或把 LiteLLM 放进容器 | 配置 |
| 4 | `job.yaml` 的 `agents[].name` 换成 `模块:类名` import path，保留 `prompt_template_path` | 配置 |

Harbor 的 `AgentFactory` 支持 `name` 里直接写 `module.path:ClassName`（含 `:` 即按 import path 处理），
不必改 Harbor 源码。

## 6. 跑分方案：A/B 对照

| 组 | 内容 | 意义 |
|---|---|---|
| **A** | cc-haha 裸跑 | 基线 = Claude Code + 我们的底模。**这个数字不能对外称作「我们的 agent 的分数」** |
| **B** | cc-haha + 改写后的金融 skill + 可用的预装库 | 这才是「我们的 agent」 |

**A/B 的 delta 才是我们的产品价值**，也才是对外能讲的故事。A 组边际成本几乎为零（adapter 写完就能跑）。

### 执行顺序（重要）

1. 写 adapter → 跑 A 组 smoke + 5 个任务 → 拿到 `logs/verifier/info.json`
2. **读 info.json 反推该做什么 skill**。5 任务 × 150 条 = 750 条带判定理由的
   pass/fail，比现在拍脑袋准得多
3. 按真实失败点改造 skill（预计集中在：Excel 公式重算、投行 pptx 排版规范、
   三个 MCP 的正确调用顺序、四条产品线的交付物骨架）

先做 finrobot skill 化是「我们有什么就塞什么」；先跑基线是「bench 说缺什么就补什么」。后者效率高一个量级。

## 7. 运行前置条件

- Docker Desktop 运行中（**本 cloud session 不满足**：有 docker client 但无 daemon，
  `/var/run/docker.sock` 不存在）
- `uv tool install --upgrade 'harbor>=0.3.0'`
- HF token（`HF_TOKEN` 或 `uv run hf auth login`）—— 首次下载约 2GB 共享工具数据
- verifier 的 API key（默认 `gemini/gemini-3-flash-preview` → `GEMINI_API_KEY`）
- 磁盘 20–30GB

**首次务必只跑 smoke + 5 个任务**。100 任务 × 3000s timeout × 150 条 LLM judge，全量跑一次
时间和 token 都不便宜。

## 8. 认证方式：不要用 Claude 订阅

Harbor 技术上支持订阅认证（`CLAUDE_FORCE_OAUTH=1` + `CLAUDE_CODE_OAUTH_TOKEN`，
见 `claude_code.py::_resolve_auth_env`），cc-haha 也支持 `setup-token` 与该环境变量。
**但跑分不要用**，四个理由见正文讨论：ToS 定位、限流不可控、cost/token 统计缺失导致不可复现、
以及最根本的——用 Claude 订阅跑等于在测 Claude，不是测我们的底模。

跑分统一用 **API key + 明确的 model id**。

## 9. 跑分记录

> 每次跑完回来填。`reward` 取 `jobs/<job-name>/<trial>/logs/verifier/reward.json`。

| 日期 | 组 | job-name | agent | model | 任务数 | 平均 reward | 备注 |
|---|---|---|---|---|---|---|---|
| — | — | — | — | — | — | — | 尚未开跑 |

### 失败点归档

> 从 `logs/verifier/info.json` 里摘出反复出现的失败 criterion，作为 skill 改造的输入。

| 失败模式 | 出现次数 | 涉及任务 | 对应改造 | 状态 |
|---|---|---|---|---|
| — | — | — | — | — |

## 10. 开放问题

- [ ] **finance agent v2 是指哪个 bench？** 若不是 Harbor 系，接入成本完全不同，需单独评估。
- [x] APEX-Agents 是否 Harbor 系 → **是**（`josancamon19/apex-agents`，仓库描述即
      "APEX-Agents benchmark for Harbor"）。**一个 adapter 同时解锁 BTB + APEX-Agents**，
      大幅提高 path 1 性价比。
- [ ] 跑分分支名待定（当前工作分支 `claude/bankertoolbench-private-fund-adapt-fqnpt0`）。
- [ ] B 组是否需要把 finrobot 渲染器纳入 —— 待 A 组 info.json 出来后再定。
