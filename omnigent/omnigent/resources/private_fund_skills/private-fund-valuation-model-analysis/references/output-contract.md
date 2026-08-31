# Valuation Model Analysis Output Contract

Use the following sections when the requested evidence is available. Omit empty tables rather
than filling them with assumptions.

## 1. Model identity and conclusion

State workbook filename, broker/model owner, company, version/date, current/model price when
available, rating, target price, valuation method, anchor year, and implied multiple. Add exact
cell citations.

## 2. Model logic

Explain the causal chain in plain language:

`market/volume/ASP → revenue → gross profit → operating expenses → operating profit → tax and
minorities → attributable net profit → diluted shares → EPS → valuation multiple/DCF → target`

Describe only paths supported by formula trace or labelled model cells. Mark interpretation as
`分析推断`.

## 3. Core drivers

Provide a compact table with:

- driver;
- historical/base/forecast values and periods;
- formula path or operating mechanism;
- EPS/valuation direction;
- workbook evidence.

Prioritize revenue build, volume/ASP or segment mix, gross margin, R&D/SG&A, effective tax,
diluted shares, working capital/capex for DCF, and valuation multiple.

## 4. Forecast bridge

Show comparable period series for revenue, growth, gross margin, operating margin, net profit,
EPS, and valuation multiples. Do not compare cumulative and standalone-quarter values without
an explicit conversion.

## 5. EPS sensitivity

Separate these tool-produced views:

1. Revenue sensitivity under constant net margin.
2. Revenue sensitivity with gross margin fixed and operating expenses held fixed.
3. Gross-margin point sensitivity.
4. Expense-ratio point sensitivity.
5. Two-dimensional revenue × gross-margin EPS matrix.

For each view, state the deterministic formula, the held-constant assumptions, baseline EPS,
period, tax source, share-count source, and `系统测算` label.

## 6. Target-price sensitivity

Present EPS × P/E separately from EPS sensitivity. If DCF is the anchor, present workbook DCF
scenarios and WACC/terminal-growth evidence instead. Never call a P/E table an EPS sensitivity.

## 7. Risks and data quality

Separate economic risks from workbook risks. Include extreme growth assumptions, margin or
opex leverage required, dilution, multiple compression, unresolved external links/named ranges,
formula errors on traced paths, inconsistent periods/units, and EPS reconciliation failures.

## Calculation labels

- `模型原值`: a displayed/cached workbook value.
- `系统测算`: arithmetic returned by the deterministic sensitivity tool.
- `分析推断`: qualitative interpretation grounded in cited model facts.

Never present LLM arithmetic as `系统测算`.

## Citation and formatting rules

- Use each valuation tool result's complete `markdown_citation` immediately after the model
  number or claim it supports. Preserve the URL exactly.
- Never emit Markdown footnotes such as `[^1]`, `[^k27]`, footnote definitions, or a detached
  `Footnotes` section. Never invent a citation from a bare `Sheet!Cell` when
  `markdown_citation` is available.
- Keep source labels compact. Do not repeat a separate source list after every table when each
  material row is already cited inline.
- Use Chinese section titles, leave one blank line around headings and tables, and write model
  identity fields as a compact table or list with a space after the label separator.
- Preserve financial dimensions: a per-share target price is `CNY/share`, while enterprise
  value, revenue, profit, and terminal value may be `CNYm`. Flag a suspicious unit instead of
  silently presenting it as valid.
