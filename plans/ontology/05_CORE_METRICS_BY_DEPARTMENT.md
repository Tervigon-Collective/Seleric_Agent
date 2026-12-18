# 05 — Core metrics by department (deduplicated)

Status: DRAFT · 2026-12-15 · D-263. From the threshold workbook (96 KPIs, 16 departments) and the Agent_Core catalogue (346 metrics).

Rules used to cut the list:
- **One metric, one owner.** A metric shared by two departments is listed once, under the department that can move it.
- **Slices are not separate metrics.** Meta / Google / campaign / product versions are the same node cut by a dimension.
- **Twins dropped.** `order_pnl_*`, `product_order_*`, `event_*` and allocated `product_*` measure the same quantity again. Use the base id.
- **Components dropped.** The ratio stays, its numerator/denominator are graph inputs, not KPIs (except volume drivers such as sessions and ad spend).

Data: ✓ in warehouse · ◐ partial · ✗ not collected yet.

## Management (A01–A03)
| Metric | Catalogue id | Data |
|---|---|---|
| Net sales | `net_sales` | ✓ |
| Orders | `sale_orders` | ✓ |
| Net profit (after ads) | `net_profit` | ✓ |
| Net margin % | `net_margin_pct` | ✓ |
| Sales vs plan / forecast deviation | — | ✗ |

## Finance & Accounts (A04, A38, A39)
| Metric | Catalogue id | Data |
|---|---|---|
| Contribution before ads % (net sales − net COGS) | `contribution_before_ads` ÷ `net_sales` | ✓ |
| Operating cost per order (shipping, packaging, gateway, COD, checkout) | `operating_cost` ÷ `sale_orders` | ✓ |
| Cash balance | — | ✗ |
| Payment commitments covered (30 days) | — | ✗ |
| Overdue vendor payment ratio | — | ◐ |
| Reconciliation match | — | ◐ |

## Performance Marketing (A05–A08)
| Metric | Catalogue id | Data |
|---|---|---|
| Ad spend | `ad_spend` | ✓ |
| Ad spend ÷ net sales | 1 ÷ `mer` | ✓ |
| Blended CAC | `pnl_cac` | ✓ |
| Net ROAS | `net_roas` | ✓ |
| CPA vs contribution per order | `cost_per_order` vs contribution ÷ orders | ✓ (contribution per order: add) |
| Profitable campaign spend share | — | ✓ (add) |
| CPM | `cpm` | ✓ |
| Link CTR | — (`ctr` is all clicks) | ✓ (add) |
| Link CPC | `cost_per_link_click` | ✓ |
| Frequency | — | ◐ |
| Spend on out-of-stock products | — | ◐ |
| Marginal ROAS | — | ✗ |

## Creative & Design (A09–A11)
| Metric | Catalogue id | Data |
|---|---|---|
| Hook rate | `hook_rate` | ◐ |
| Hold rate | `hold_rate_15s` | ◐ |
| Creative fatigue risk | — (`bot_eda.fatigue`) | ◐ |
| Active creatives | — | ✓ (add) |
| Winning creative ratio | — | ◐ |
| Creative output / turnaround | — | ✗ |
| First-pass approval rate | — | ✗ |

## Website & Technology (A12–A14)
| Metric | Catalogue id | Data |
|---|---|---|
| Sessions | `sessions` | ✓ |
| Conversion rate | `conversion_rate` | ✓ |
| Session → cart | `add_to_cart_rate` | ✓ |
| Cart → checkout | `add_to_cart_to_checkout_rate` | ✓ |
| Checkout → purchase | `checkout_to_purchase_rate` | ✓ |
| PDP add-to-cart rate | `pdp_add_to_cart_rate` | ◐ |
| Payment failure rate | — | ✓ (add) |
| Uptime, page load p75 | — | ✗ |

## Merchandising (A15–A17)
| Metric | Catalogue id | Data |
|---|---|---|
| AOV | `aov` | ✓ |
| Units per order | `units_per_order` | ✓ |
| Discount rate | `discount_rate` | ✓ |
| Realisation | — | ✓ (add) |
| Price elasticity | — | ✗ |

## Inventory (A18–A20)
| Metric | Catalogue id | Data |
|---|---|---|
| Demand-weighted availability | — | ◐ |
| Out-of-stock SKUs | `out_of_stock_items` | ✓ |
| Aged inventory share | — | ✓ (add) |
| Stock value (FIFO) | `stock_value_fifo` | ✓ |
| Inventory accuracy | — | ✗ |
| Demand forecast error (WAPE) | — | ✗ |

## Procurement (A21–A22)
| Metric | Catalogue id | Data |
|---|---|---|
| PO lead time | `avg_actual_lead_days` | ✓ |
| On-time supplier delivery | actual vs `avg_planned_lead_days` | ◐ |
| PO fill rate | `po_fill_rate` | ✓ |
| Landed cost per unit | — | ◐ |

## Quality Control (A23)
| Metric | Catalogue id | Data |
|---|---|---|
| Damage rate | `qc_damage_rate` | ◐ |
| Shortfall rate | `qc_shortfall_rate` | ◐ |
| Rejection rate | `rejected_quality_checks` ÷ `qc_count` | ◐ |

## Warehouse (A24–A27)
| Metric | Catalogue id | Data |
|---|---|---|
| Packaging cost per order | `packaging_cost` ÷ orders | ✓ |
| On-time dispatch | — | ✗ |
| Order accuracy | — | ✗ |
| Dispatch backlog | — | ✗ |

## Logistics (A28–A30)
| Metric | Catalogue id | Data |
|---|---|---|
| Delivery success rate | — | ◐ |
| RTO rate | `units_rto` / `rto_orders` ÷ orders | ◐ |
| Courier cost per order | `shipping_cost` ÷ orders | ◐ |
| COD share | `cod_orders` ÷ orders | ✓ |
| Return rate | `return_rate` | ✓ |
| Cancellation rate | `cancel_rate` | ✓ |

## Customer Service (A31)
| Metric | Catalogue id | Data |
|---|---|---|
| Exchange / refund requests per 100 orders | `refund_count`, `exchange_refund_count` | ✓ |
| First response time | — | ✗ |
| Resolution rate | — | ✗ |
| SLA compliance | — | ✗ |

## Retention & CRM (A32–A33)
| Metric | Catalogue id | Data |
|---|---|---|
| Repeat rate | `repeat_rate` | ✓ |
| 90-day LTV (contribution) | `ltv_90d` | ◐ |
| LTV : CAC | `ltv_cac_ratio` | ✓ |
| CRM net sales | `net_sales` sliced by channel = crm | ✓ |

## Product Development (A34–A35)
| Metric | Catalogue id | Data |
|---|---|---|
| Product gross margin | `product_contribution_margin_pct` | ✓ |
| Sell-through (60 days) | — | ◐ |
| Launch delay | — | ✗ |

## Human Resources (A36–A37)
| Metric | Catalogue id | Data |
|---|---|---|
| Attendance rate | — (Horilla) | ◐ |
| Critical-task SLA compliance | — | ✗ |
| Task completion rate | — | ✗ |

## Seleric Intelligence (A40)
| Metric | Catalogue id | Data |
|---|---|---|
| Prediction error | — | ✗ |
| Intervention success rate | — | ✗ |
| False alert rate | — | ◐ |
| Decision latency | — | ◐ |
