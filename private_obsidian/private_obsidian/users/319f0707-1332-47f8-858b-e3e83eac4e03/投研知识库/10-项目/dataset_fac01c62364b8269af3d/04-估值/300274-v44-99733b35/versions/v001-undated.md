---
title: 300274 v44估值模型 · v001
aliases: []
tags:
- private-fund
- managed
- valuation-version
entity_type: valuation-version
entity_id: vmv_c1068dbbe8522f1764481c79
dataset_id: dataset_fac01c62364b8269af3d
source_system: omnigent
source_version: '1'
sync_key: dataset:dataset_fac01c62364b8269af3d:valuation-version:vmv_c1068dbbe8522f1764481c79:1
managed_by: omnigent
projector_version: private-fund-obsidian-v3.1
sensitivity: internal
updated_at: '2026-08-25T00:27:16.724888+00:00'
company: 300274 v44
valuation_series_id: vms_a5ba2afa789f0f9d99733b35
model_version_id: vmv_c1068dbbe8522f1764481c79
version_no: 1
model_type: dcf_model
version_state: immutable
review_state: needs-review
evidence_state: partial
evidence_coverage: 798 可读 / 798 原始节点
usable_node_count: 798
quarantined_node_count: 0
decision_status: 结构化数据可读
created_at: '2026-08-25T00:27:16.724888+00:00'
target_price: 0.08374384236453203
wacc: 0.082
terminal_growth: 0.03
---

<!-- AUTO:BEGIN -->

# 📝 300274 v44估值模型 · v001

> [!warning] 存在待复核项
> 正文展示 798 个可解释节点；隔离 0 个低质量候选。

- 模型日期：—
- 原始文件：300274 v44
- 上一版本：—
- 阅读状态：存在待复核项

## 核心输出

| 指标 | 期间/情景 | 数值 | 来源 | 状态 |
|---|---|---:|---|---|
| Enterprise Value | 2022 / base | 218,134.42 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Enterprise-Value-·-DCF!E26-09495ef8|Enterprise Value · DCF!E26]] | 候选 |
| Enterprise Value | 2023 / base | 7.70% | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Enterprise-Value-·-DCF!H26-50241dcd|Enterprise Value · DCF!H26]] | 候选 |
| Enterprise Value | 2024 / base | 40,736.57 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Enterprise-Value-·-DCF!I26-4ab95e70|Enterprise Value · DCF!I26]] | 候选 |
| Enterprise Value | 2026 / base | 321,061.06 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Enterprise-Value-·-DCF!J26-a36deda7|Enterprise Value · DCF!J26]] | 候选 |
| Enterprise Value | 2027 / base | 243,641.02 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Enterprise-Value-·-DCF!L26-54875d6e|Enterprise Value · DCF!L26]] | 候选 |
| Enterprise Value | 2028 / base | 248,015.14 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Enterprise-Value-·-DCF!M26-1c4617d9|Enterprise Value · DCF!M26]] | 候选 |
| … | — | 另有 21 个通过门禁的节点 | 见原始模型 | — |

## 关键假设

| 指标 | 期间/情景 | 数值 | 来源 | 状态 |
|---|---|---:|---|---|
| Debt Beta | 2022 / base | 0 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Debt-Beta-·-DCF!E38-baad68c9|Debt Beta · DCF!E38]] | 候选 |
| Cost of Debt | 2022 / base | 3.00% | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Cost-of-Debt-·-DCF!E36-39b48206|Cost of Debt · DCF!E36]] | 候选 |
| Net cash from operating activities | 2000 / base | 16,561.24 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Net-cash-from-operating-activities-·-PL_BS_CFS!O151-c677e718|Net cash from operating activities · PL_BS_CFS!O151]] | 候选 |
| END_NET_CASH_IND | 2000 / base | 0 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/END_NET_CASH_IND-·-Upload-Sheet!U124-d84488f0|END_NET_CASH_IND · Upload Sheet!U124]] | 待复核 |
| END_NET_CASH_IND | 2010 / base | 0 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/END_NET_CASH_IND-·-Upload-Sheet!D124-af1917e6|END_NET_CASH_IND · Upload Sheet!D124]] | 待复核 |
| END_NET_CASH_IND | 2011 / base | 0 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/END_NET_CASH_IND-·-Upload-Sheet!E124-c908d956|END_NET_CASH_IND · Upload Sheet!E124]] | 待复核 |
| END_NET_CASH_IND | 2012 / base | 0 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/END_NET_CASH_IND-·-Upload-Sheet!F124-cb38e0ce|END_NET_CASH_IND · Upload Sheet!F124]] | 待复核 |
| Net debt | 2013 / base | -1,208.1 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Net-debt-·-PL_BS_CFS!B122-62e342e8|Net debt · PL_BS_CFS!B122]] | 候选 |
| … | — | 另有 123 个通过门禁的节点 | 见原始模型 | — |

## 经营预测

| 指标 | 期间/情景 | 数值 | 来源 | 状态 |
|---|---|---:|---|---|
| Total Capex (CNY m) | 2000 / base | 3,459.22 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Total-Capex-(CNY-m)-·-PL_BS_CFS!O217-cf56b8b5|Total Capex (CNY m) · PL_BS_CFS!O217]] | 候选 |
| CAPEX_IND | 2010 / base | 0 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/CAPEX_IND-·-Upload-Sheet!D107-1b6c1941|CAPEX_IND · Upload Sheet!D107]] | 待复核 |
| CAPEX_IND | 2011 / base | 0 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/CAPEX_IND-·-Upload-Sheet!E107-e6c11340|CAPEX_IND · Upload Sheet!E107]] | 待复核 |
| CAPEX_IND | 2012 / base | 0 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/CAPEX_IND-·-Upload-Sheet!F107-bf07b869|CAPEX_IND · Upload Sheet!F107]] | 待复核 |
| CAPEX_IND | 2013 / base | -104.16 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/CAPEX_IND-·-Upload-Sheet!G107-e06bb918|CAPEX_IND · Upload Sheet!G107]] | 待复核 |
| CAPEX_IND | 2014 / base | -86.16 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/CAPEX_IND-·-Upload-Sheet!H107-15ef9cd0|CAPEX_IND · Upload Sheet!H107]] | 待复核 |
| CAPEX_IND | 2015 / base | -252.12 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/CAPEX_IND-·-Upload-Sheet!I107-d780d587|CAPEX_IND · Upload Sheet!I107]] | 待复核 |
| CAPEX_IND | 2016 / base | -1,357.09 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/CAPEX_IND-·-Upload-Sheet!J107-6541ea09|CAPEX_IND · Upload Sheet!J107]] | 待复核 |
| CAPEX_IND | 2017 / base | -356.46 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/CAPEX_IND-·-Upload-Sheet!K107-62c3b1fd|CAPEX_IND · Upload Sheet!K107]] | 待复核 |
| CAPEX_IND | 2018 / base | -839.73 | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/CAPEX_IND-·-Upload-Sheet!L107-2999ef4c|CAPEX_IND · Upload Sheet!L107]] | 待复核 |
| … | — | 另有 625 个通过门禁的节点 | 见原始模型 | — |

## 敏感性

| 指标 | 期间/情景 | 数值 | 来源 | 状态 |
|---|---|---:|---|---|
| Net profit (CNYm) | 2020e / base | 1,954.31 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Net-profit-(CNYm)-·-Sensitivity-!C9-d5d98204|Net profit (CNYm) · Sensitivity !C9]] | 候选 |
| Net profit (CNYm) | 2021e / base | 1,582.71 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Net-profit-(CNYm)-·-Sensitivity-!D9-3d924897|Net profit (CNYm) · Sensitivity !D9]] | 候选 |
| Net profit (CNYm) | 2022e / base | 3,593.41 CNYm | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/Net-profit-(CNYm)-·-Sensitivity-!E9-f325f7f6|Net profit (CNYm) · Sensitivity !E9]] | 候选 |
| PV inverter sales volume | 2021e / base | 0.00% | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/PV-inverter-sales-volume-·-Sensitivity-!C2-305b8caf|PV inverter sales volume · Sensitivity !C2]] | 候选 |
| PV inverter sales volume | current / base | 0.00% | [[投研知识库/10-项目/dataset_fac01c62364b8269af3d/04-估值/300274-v44-99733b35/evidence/PV-inverter-sales-volume-·-Sensitivity-!D2-7c786eda|PV inverter sales volume · Sensitivity !D2]] | 待复核 |

> [!abstract]- 公式审计
> | 指标 | 单元格 | 公式 |
> |---|---|---|
> | Debt Beta | `DCF!E38` | `=E44/E41` |
> | Net cash from operating activities | `PL_BS_CFS!O151` | `=SUM(O137:O150)` |
> | Net debt | `PL_BS_CFS!B122` | `=B121-B60` |
> | Total Capex (CNY m) | `PL_BS_CFS!O217` | `=N217*(1+O218)` |
> | CAPEX_IND | `Upload Sheet!G107` | `=-PL_BS_CFS!B160` |
> | CAPEX_IND | `Upload Sheet!H107` | `=-PL_BS_CFS!C160` |
> | CAPEX_IND | `Upload Sheet!I107` | `=-PL_BS_CFS!D160` |
> | CAPEX_IND | `Upload Sheet!J107` | `=-PL_BS_CFS!E160` |
> | CAPEX_IND | `Upload Sheet!K107` | `=-PL_BS_CFS!F160` |
> | CAPEX_IND | `Upload Sheet!L107` | `=-PL_BS_CFS!G160` |
> | Enterprise Value | `DCF!E26` | `=E24+E25` |
> | Enterprise Value | `DCF!H26` | `=H27-0.005` |
> | Enterprise Value | `DCF!I26` | `=XNPV(H26,$G$13:$M$13,$G$3:$M$3)/((1+H26)^(($G$3-$E$3)/365))` |
> | Enterprise Value | `DCF!J26` | `=$N$13/(H26-$E$19)` |
> | Enterprise Value | `DCF!L26` | `=I26+K26` |
> | Enterprise Value | `DCF!M26` | `=L26-$E$27` |
> | Net profit (CNYm) | `Sensitivity !C9` | `=PL_BS_CFS!I26` |
> | Net profit (CNYm) | `Sensitivity !D9` | `=PL_BS_CFS!J26` |
> | Net profit (CNYm) | `Sensitivity !E9` | `=PL_BS_CFS!K26` |
> | PV inverter sales volume | `Sensitivity !D2` | `=I14` |

> [!info]- 审计信息
> Model version ID：`vmv_c1068dbbe8522f1764481c79`  
> 原始节点：798；公式节点：689  
> 上游待复核节点：120

<!-- AUTO:END -->

<!-- USER:BEGIN -->

## 研究员批注

> [!note] 手写区
> 本区域由研究员维护，后台同步不得覆盖。

<!-- USER:END -->
