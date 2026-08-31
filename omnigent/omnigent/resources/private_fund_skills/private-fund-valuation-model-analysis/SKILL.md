---
name: private-fund-valuation-model-analysis
description: Lock, inspect, and explain one broker or analyst Excel valuation model; trace EPS and valuation formulas to their source assumptions; identify operating drivers; and produce auditable EPS and target-price sensitivity tables. Use when the user asks to拆解/分析估值模型、Excel模型逻辑、核心驱动、盈利预测、EPS敏感性、收入/毛利率/费用率情景、P/E目标价矩阵、公式错误影响，或点名某券商/公司的模型文件。
---

# Private Fund Valuation Model Analysis

Analyze one exact workbook through read-only tools. Let tools select sources, trace formulas,
and calculate sensitivities; use the LLM to interpret and write.

## Workflow

1. Call `mcp__omnigent__private_fund_valuation_workbook_list` with the company, broker, or
   filename from the request. Select exactly one `document_id`. If more than one workbook
   plausibly matches and no version is clearly current, ask the user instead of merging them.
2. Inspect the returned sheet inventory. Call
   `mcp__omnigent__private_fund_valuation_workbook_search` separately for:
   - valuation method, rating, target price, and valuation date;
   - revenue and segment/volume/ASP drivers;
   - margins, R&D/SG&A, tax, diluted shares, net profit, and EPS;
   - P/E, EV/EBITDA, DCF, WACC, terminal growth, and sensitivity assumptions.
   Restrict searches to relevant sheets when their roles are visible.
3. Open decisive areas with `mcp__omnigent__private_fund_valuation_read_range`. Preserve
   formulas, cached values, units, periods, and exact `Sheet!Cell` locations.
4. Call `mcp__omnigent__private_fund_valuation_formula_trace` for the requested EPS periods.
   Explain the traced path from operating inputs to EPS. Treat named ranges or external links
   reported as unresolved as data-quality limitations; never invent their contents.
5. Call `mcp__omnigent__private_fund_valuation_eps_sensitivity`. Pass the requested periods,
   explicit shocks, and workbook-supported P/E values. If the user gives no shocks, use the
   tool defaults. Do not calculate sensitivity mentally or rewrite tool outputs.
6. Use `mcp__omnigent__private_fund_dataset_search` only for supplementary industry or
   competitive context. Never use another broker's report as evidence for the locked model's
   numbers, formulas, forecasts, rating, or valuation.
7. Read [references/output-contract.md](references/output-contract.md) before composing the
   final answer, and follow it.

## Execution Budget and Completion

- Use the valuation MCP tools above as the only way to inspect the workbook. Do not use Bash,
  Python, openpyxl, shell commands, file reads, or ad-hoc scripts while these tools are
  available.
- For a general model review, stay within ten data-tool calls after loading this skill:
  one workbook list, at most three workbook searches, at most three bounded range reads, one
  formula trace, and one EPS sensitivity call. Read no more than 120 cells per range. Never
  dump a whole sheet.
- Call formula trace and EPS sensitivity before optional supplementary searches. For an
  unspecified period request, analyze no more than three representative forecast periods.
- Once the required calls have returned, stop gathering evidence and write the answer. Never
  end the turn on a tool call. If a tool fails or the budget is exhausted, answer from the
  evidence already collected and disclose the limitation.

## Evidence Rules

- Put the locked workbook filename, broker/model identity, version, and valuation date first.
- Cite every material model number with evidence from the locked `document_id` and its
  `Sheet!Cell`. Keep outside-report evidence in a clearly separate section.
- Label each number as `模型原值`, `系统测算`, or `分析推断`.
- Keep P/E/DCF changes under valuation or target-price sensitivity, never EPS sensitivity.
- State each sensitivity method and held-constant assumption. Present unavailable results as
  unavailable when tax, shares, revenue, margin, period, or formula evidence is insufficient.
- Report `#REF!` or another formula error as material only when formula trace shows it lies on
  a requested EPS or valuation-output path.
- Preserve conflicts. Do not average competing model values or silently choose another period.

## Quality Gates

Before answering, verify:

- EPS reconciles to net profit divided by diluted shares within the tool's tolerance, or the
  mismatch is disclosed.
- Revenue growth agrees with the cited revenue series.
- Target price is reconciled to EPS × P/E or explicitly attributed to DCF/another method.
- Sensitivity baseline matches the cited model EPS.
- No table mixes workbook document IDs or labels a third-party report as the model source.
