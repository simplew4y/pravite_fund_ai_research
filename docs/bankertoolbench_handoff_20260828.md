# BankerToolBench 接入 —— 本地 session 交接单

> 2026-08-28 写。**给一个在本机跑的新 session 用**（cloud session 没有 Docker daemon，
> 也访问不到本地 clone，跑不了 BTB）。
>
> 背景、调研结论、资产盘点、A/B 方案见
> [bankertoolbench_adaptation_20260828.md](./bankertoolbench_adaptation_20260828.md)。
> 本文只讲**接下来怎么做**。

## 0. 一句话现状

调研完成，adapter 写了草稿但**从未执行过**。A0（native Claude Code 基线）**不需要任何代码**，
可以立刻跑。

## 1. 已有产出

| 文件 | 内容 | 状态 |
|---|---|---|
| `docs/bankertoolbench_adaptation_20260828.md` | 调研结论 + 资产盘点 + 跑分记录表 | 结论已核实 |
| `scripts/btb/btb_agents/cc_haha.py` | Harbor agent，驱动 cc-haha | **未测试**，见 §5 |

## 2. 环境准备（本机）

```bash
cd ~/Documents/projects
git clone https://github.com/Handshake-AI-Research/bankertoolbench.git
cd bankertoolbench

uv tool install --upgrade 'harbor>=0.3.0'
harbor --version          # 需 >= 0.3.0

export HF_TOKEN="hf_..."          # 或 uv run hf auth login
export GEMINI_API_KEY="..."       # verifier，必须是 API key，订阅覆盖不到
```

Docker Desktop 要在跑；预留 20–30GB 磁盘（共享工具数据约 2GB 压缩 / 10GB 解压）。

## 3. 先跑 A0：native Claude Code 基线（零代码）

`claude-code` 是 Harbor 内建 agent（`AgentName.CLAUDE_CODE`），直接改 job yaml 即可。

```bash
uv run python -m adapters.btb.generate_smoke_test
```

新建 `job-a0-smoke.yaml`：

```yaml
job_name: btb-a0-smoke
datasets:
  - path: datasets/btb-smoke
    task_names: [btb-smoke]
agents:
  - name: claude-code
    model_name: "anthropic/claude-opus-4-6"    # 换成实际要测的
    kwargs:
      prompt_template_path: prompts/system_prompt.j2
      reasoning_effort: high
environment:
  type: docker
artifacts:
  - /home/agent/workspace
```

订阅认证（可选，A0 用订阅是合理的）：

```bash
claude setup-token                      # 产出长期 token
export CLAUDE_CODE_OAUTH_TOKEN="..."
export CLAUDE_FORCE_OAUTH=1             # 不设的话 CLI 优先用 ANTHROPIC_API_KEY
```

跑：

```bash
harbor run -c job-a0-smoke.yaml --job-name "btb-a0-smoke-$(date +%s)"
```

**smoke 应该拿 1.0。** 不是的话看 `jobs/<job-name>/*/logs/verifier/info.json`。

通过后跑 5 个真任务：

```bash
uv run python -m adapters.btb.run_adapter --task-ids <id1> <id2> ... 
harbor run -c job-a0.yaml -p datasets/btb -l 5 --job-name "btb-a0-$(date +%s)"
```

> ⚠️ 全量 100 个任务先别跑。100 × 3000s timeout + 150 条 rubric 全过 LLM judge，
> 时间和钱都不便宜；订阅还可能中途撞限流，导致前后半批条件不一致、整批作废。

**A0 跑完把 `logs/verifier/info.json` 留好** —— 它是 §6 的输入。

## 4. 再做 A1/A2：cc-haha

### 4.1 base 镜像（一次）

BTB 的 Dockerfile 是 per-task 模板，docker build context 只有 `environment/`。
把 cc-haha 塞进每个 task 目录 = 100 份拷贝 + 100 次 `bun install`，不可接受。

做法：**先 build 一个 base 镜像**，再把模板 Dockerfile 的第二个 `FROM ubuntu:24.04`
改成 `FROM btb-cc-haha:latest`。

```dockerfile
# btb-cc-haha.Dockerfile
FROM ubuntu:24.04
RUN apt-get update && apt-get install -y curl bash git unzip && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://bun.sh/install | bash && \
    ln -s /root/.bun/bin/bun /usr/local/bin/bun
COPY cc-haha /opt/cc-haha
RUN cd /opt/cc-haha && bun install --frozen-lockfile && chmod -R a+rX /opt/cc-haha
```

```bash
# build context 需要包含 cc-haha 副本
cp -r ~/Documents/projects/pravite_fund_ai_research/cc-haha ./cc-haha
docker build -f btb-cc-haha.Dockerfile -t btb-cc-haha:latest .
```

> ⚠️ **`bun.lock` 里 669 处 registry 指向 `registry.npmmirror.com`。** 我在 cloud 容器里
> 装的时候全部 403，必须先
> `sed -i 's#registry.npmmirror.com#registry.npmjs.org#g' bun.lock` 才装得上。
> 你本机能不能连 npmmirror 自己确认；连不上就照上面改（改完 lockfile 里的 hash 仍有效）。

### 4.2 job yaml

```yaml
agents:
  - name: btb_agents.cc_haha:CcHaha
    model_name: "anthropic/claude-opus-4-6"      # A1；A2 换成走 LiteLLM 的别名
    kwargs:
      prompt_template_path: prompts/system_prompt.j2
      reasoning_effort: high
```

### 4.3 跑（注意 PYTHONPATH）

Harbor 的 `import_class` 是裸 `importlib.import_module`，**harbor 源码里没有任何地方把 cwd
塞进 `sys.path`**，而 harbor 装成 uv tool 后是独立 venv。所以必须显式给路径：

```bash
PYTHONPATH=~/Documents/projects/pravite_fund_ai_research/scripts/btb \
  harbor run -c job-a1.yaml --job-name "btb-a1-$(date +%s)"
```

否则报 `Failed to import module 'btb_agents.cc_haha'`。

### 4.4 A2：路由到我们的底模

宿主机起 LiteLLM：

```bash
cd ~/Documents/projects/pravite_fund_ai_research
./scripts/start_litellm_dashscope.sh     # 127.0.0.1:4000
```

容器内 `127.0.0.1:4000` 不通，要走 `host.docker.internal:4000`：

```yaml
agents:
  - name: btb_agents.cc_haha:CcHaha
    model_name: "anthropic/qwen3-max"
    env:
      ANTHROPIC_BASE_URL: "http://host.docker.internal:4000"
```

> ⚠️ **Linux 上 `host.docker.internal` 默认不解析**，需要 compose 里加
> `extra_hosts: ["host.docker.internal:host-gateway"]`。而
> `adapters/btb/adapter.py::_write_docker_compose` 是**整个覆写** `docker-compose.yaml`
> （只写 shared/tools 那个 volume），所以得改那个方法，或在 `run_adapter` 之后
> 对生成的 task 目录做后处理。macOS 上 Docker Desktop 自带解析，可以先不管。

LiteLLM 暴露的模型别名见
`omnigent/omnigent/server/private_fund_llm_config.py`（`qwen3-max`、`claude-sonnet-4-6` 等）。

## 5. 已知风险点（adapter 未测，按概率排序）

1. **`install()` 整体未执行过。** shim 的生成和可用性我在本地验过：生成的
   `~/.local/bin/claude` 内容正确，`claude --version` 返回 `999.0.0-local (Claude Code)`，
   且 headless init 事件里 `cwd` 正确继承调用目录（`CALLER_DIR` → `preload.ts` 的
   `process.chdir()` 穿过 shim 没问题）。但 `ensure_system_dependencies`、以 `agent`
   用户执行、BTB 容器里的权限，都没验过。
2. **`--effort` 取值范围不一致。** Harbor 的 `reasoning_effort` CliFlag 允许
   `low/medium/high/xhigh/max/ultracode`，但 cc-haha 的 `--effort` 只接受
   **`low/medium/high/max`**。传 `xhigh` 或 `ultracode` 会过 Harbor 校验、然后被 cc-haha 拒掉。
3. **`bun.lock` 的 npmmirror registry**，见 §4.1。
4. **`host.docker.internal` on Linux**，见 §4.4。
5. **cc-haha 版本不可复现。** 版本号写死 `999.0.0-local`。adapter 里 `parse_version` 会优先
   用 `cc_haha_ref`，所以**要引用的跑分务必 pin 一个 commit**，否则 trial 记录里分不清跑的是哪版。

## 6. 跑完之后（最重要的一步）

不要急着做 skill。先读 `jobs/<job-name>/<trial>/logs/verifier/info.json` ——
每条 rubric 的 pass/fail **带判定理由**。5 任务 × 150 条 ≈ 750 条具体反馈。

把反复出现的失败模式填进
[bankertoolbench_adaptation_20260828.md](./bankertoolbench_adaptation_20260828.md) 的
「失败点归档」表，**用它反推该做哪些 skill**，而不是现在拍脑袋。

预判会集中在（待验证）：Excel 公式重算、投行 pptx 排版规范、三个 MCP 的正确调用顺序、
四条产品线的交付物骨架。

## 7. 给新 session 的开场白

> 我要在本机跑 BankerToolBench。先读 `docs/bankertoolbench_handoff_20260828.md`
> 和 `docs/bankertoolbench_adaptation_20260828.md`，然后按 handoff 的 §2→§3 走，
> 先把 A0（native claude-code）的 smoke 跑通。BTB clone 在 `~/Documents/projects/bankertoolbench`。

## 8. 仍未决

- [ ] 跑分分支名（当前 `claude/bankertoolbench-private-fund-adapt-fqnpt0`）
- [ ] finance agent v2 指哪个 bench —— 若非 Harbor 系，接入成本另算
- [ ] A1/A2 是否值得做，取决于 A0 的分数落点
