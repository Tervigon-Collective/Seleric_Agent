"""Build the Seleric threshold workbook (D-263): one sheet per department, owner-editable thresholds, brand-20 baselines."""
import json, os, sys
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.comments import Comment

HERE = os.path.dirname(__file__)
B = json.load(open(os.path.join(HERE, "baselines.json")))
OUT = sys.argv[1]

F = "Arial"
H_FILL = PatternFill("solid", fgColor="1F3864")
IN_FILL = PatternFill("solid", fgColor="FFFF00")
DATA_FILL = PatternFill("solid", fgColor="EDEDED")
SEC_FILL = PatternFill("solid", fgColor="D9E1F2")
BLUE, BLACK, GREEN = "0000FF", "000000", "008000"
thin = Side(style="thin", color="BFBFBF")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
FMT = {"INR": "₹#,##0;(₹#,##0);-", "INR.0": "₹#,##0.0;(₹#,##0.0);-", "%": "0.0%;(0.0%);-", "%2": "0.00%;(0.00%);-",
       "count": "#,##0;(#,##0);-", "days": "0.0", "hours": "0.0", "score": "0.00", "ratio": "0.00", "x": "0.0x"}

def font(color=BLACK, bold=False, size=10, italic=False):
    return Font(name=F, color=color, bold=bold, size=size, italic=italic)

def header(ws, row, labels, widths=None):
    for i, t in enumerate(labels, 1):
        c = ws.cell(row=row, column=i, value=t)
        c.font = font("FFFFFF", True); c.fill = H_FILL; c.border = BOX
        c.alignment = Alignment(wrap_text=True, vertical="center")
    if widths:
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

def title(ws, text, sub=None):
    ws["A1"] = text; ws["A1"].font = font(bold=True, size=14)
    if sub:
        ws["A2"] = sub; ws["A2"].font = font("595959", italic=True)

wb = Workbook()

# ---------------- README ----------------
rd = wb.active; rd.title = "README"
title(rd, "Seleric threshold workbook — base thresholds for every department",
      "D-263 · built 2026-12-02 · brand 20 (Tilting Heads) · active goal scenario: G1 (₹3 L / day in 30 days, ≥10 % margin)")
lines = [
    ("What this is", "The base thresholds Seleric's agents will read for every metric, by department. Edit the yellow cells; everything else is data or formulas. Later this sheet is loaded as reviewed config (Agent_Core catalogue_src, D-263)."),
    ("How to edit", "Yellow cells with blue text = your inputs (targets, Good and Ugly edges, owner, reviewer). Grey cells = brand-20 data from ClickHouse (do not edit; rebuilt by plans/ontology/tools). Black = formulas (do not edit)."),
    ("Good / Ugly edges", "Set two numbers per metric: the Good edge and the Ugly edge. Between them is Bad. 'Better when' says which way is good. Excellent (score 0.20) and the Bad line (score 0.60) are computed from your two edges."),
    ("Risk score", "Every metric becomes a 0–1 risk score (higher = worse): 0–0.20 Excellent · 0.20–0.40 Good · 0.40–0.60 Moderate · 0.60–0.80 Bad · 0.80–1.00 Critical. Your Good edge = score 0.40, your Ugly edge = score 0.80 (01 core requirements, C-6/C-7)."),
    ("How the prefilled edges were set", "1) The briefs gave a range → used as proposed (source 'brief'). 2) A goal target exists → Good = target, Ugly = today's median (staying where we are fails a growth goal) or a goal-math line such as break-even (source 'goal_math'). 3) Only data exists → Good = median of Oct–Nov 2026, Ugly = the worse 10 % (p10 or p90) (source 'history', formulas so they follow the data). 4) Nothing known → blank for you to set."),
    ("Today's band", "Column 'Median today is' shows where the Oct–Nov median falls against your edges, so you can see at once if a threshold marks every normal day red."),
    ("Data available", "Yes = in the warehouse and checked · Partial = some data, caveat in Notes · No = no source yet; the metric stays blank until one exists."),
    ("Baselines", "Daily p10 / median / p90 over 2026-10-01 to 2026-11-30 (61 days) unless the 'Baseline basis' column says otherwise. Return and cancel rates use orders from 2026-09-23 to 10-31 so returns have arrived. Sources: serve.ssot_pnl_daily, ssot_ad_pnl_daily, meta_ads_daily, session_funnel, commerce_orders, fct_payment, inventory_stock_current, purchase_requests, quality_checks."),
    ("Worked example", "Performance Marketing, row A06 CPA: Ugly edge = Meta break-even CPA (contribution before ads per order, Goals!B38 = ₹1,286 in Nov). The Good edge is filled by Goals once you enter the Meta monthly budget and profit target (Goals rows 36–37)."),
    ("Not in scope here", "Cause links between metrics, rupee impact per change and decision rules are later phases (see plans/ontology/02 §2)."),
]
r = 4
for k, v in lines:
    rd.cell(row=r, column=1, value=k).font = font(bold=True)
    c = rd.cell(row=r, column=2, value=v); c.font = font(); c.alignment = Alignment(wrap_text=True, vertical="top")
    rd.cell(row=r, column=1).alignment = Alignment(vertical="top")
    r += 1
r += 1
rd.cell(row=r, column=1, value="Legend").font = font(bold=True); r += 1
for txt, fill, col in [("Your input", IN_FILL, BLUE), ("Data from the warehouse", DATA_FILL, BLACK), ("Formula", None, BLACK), ("Link to the Goals sheet", None, GREEN)]:
    c = rd.cell(row=r, column=1, value=txt); c.font = font(col)
    if fill: c.fill = fill
    r += 1
rd.column_dimensions["A"].width = 30; rd.column_dimensions["B"].width = 120

# ---------------- Goals ----------------
g = wb.create_sheet("Goals")
title(g, "Enterprise goals (L0) and the equations below them", "Inputs in yellow. G1 is active (owner, 2026-12-02). Targets from the owner's briefs; baselines from ClickHouse.")
header(g, 3, ["Parameter", "G1 near-term (active)", "G2 long-term", "Unit", "Source / note"], [44, 22, 22, 10, 70])
def put(ws, row, col, val, fmt=None, inp=False, color=None, fill=None):
    c = ws.cell(row=row, column=col, value=val)
    c.font = font(color or (BLUE if inp else BLACK)); c.border = BOX
    if inp: c.fill = IN_FILL
    if fill: c.fill = fill
    if fmt: c.number_format = FMT.get(fmt, fmt)
    return c
rows = [
    (4, "Period length (days)", 30, 30, "count", True, True, "Briefs: 30-day month"),
    (5, "Net sales per day", 300000, "=C6/C4", "INR", True, False, "G1: ₹1 L → ₹3 L / day (brief B §2). G2 derived from the monthly target"),
    (6, "Net sales per period", "=B5*B4", 50000000, "INR", False, True, "G2: ₹5 Cr / month (briefs A and B)"),
    (7, "Minimum net margin", 0.10, 0.10, "%", True, True, "Both briefs. SSOT profit excludes fixed costs (Q-C2)"),
    (8, "Net profit per day", "=B5*B7", "=C5*C7", "INR", False, False, ""),
    (9, "Net profit per period", "=B8*B4", "=C8*C4", "INR", False, False, ""),
    (10, "Minimum bank balance", 500000, 500000, "INR", True, True, "Brief A §1"),
    (11, "Baseline: net sales per day (Nov 2026 actual)", 104492, 104492, "INR", False, False, "ssot_pnl_daily: ₹31,34,772 in Nov ÷ 30"),
    (12, "Growth needed vs baseline", "=B5/B11", "=C5/C11", "x", False, False, ""),
]
for (rr, name, b, cc, unit, inb, inc, note) in rows:
    put(g, rr, 1, name); put(g, rr, 2, b, unit, inp=inb); put(g, rr, 3, cc, unit, inp=inc); put(g, rr, 4, unit); put(g, rr, 5, note)
for col in (2, 3):
    g.cell(row=11, column=col).fill = DATA_FILL
g.cell(row=14, column=1, value="Website revenue equation: net sales = sessions × conversion × AOV × realisation").font = font(bold=True)
header(g, 15, ["Lever", "G1 plan", "G2 plan", "Unit", "Baseline Oct–Nov median (data)"])
g.column_dimensions["E"].width = 70
lev = [
    (16, "Sessions per day (required)", "=B5/(B17*B18*B19)", "=C5/(C17*C18*C19)", "count", False, round(B["sessions_day"]["p50"])),
    (17, "Conversion rate", 0.025, 0.025, "%2", True, B["cvr"]["p50"]),
    (18, "AOV (gross sales per order)", 2000, 2000, "INR", True, B["aov_gross"]["p50"]),
    (19, "Realisation (net ÷ gross sales)", 0.90, 0.90, "%", True, B["realisation"]["p50"]),
    (20, "Orders per day", "=B16*B17", "=C16*C17", "count", False, B["orders_day"]["p50"]),
    (21, "Implied net sales per day", "=B16*B17*B18*B19", "=C16*C17*C18*C19", "INR", False, "=E16*E17*E18*E19"),
]
for (rr, name, b, cc, unit, inp, base) in lev:
    put(g, rr, 1, name); put(g, rr, 2, b, unit, inp=inp); put(g, rr, 3, cc, unit, inp=inp); put(g, rr, 4, unit)
    put(g, rr, 5, base, unit, fill=None if isinstance(base, str) else DATA_FILL)
put(g, 22, 1, "Note")
put(g, 22, 5, "Baseline implied ≈ ₹77 k / day vs actual median ₹94 k: Amazon and other non-website sales are outside this equation, and session tracking has gaps (web funnel audit 2026-10-24).")
g.cell(row=22, column=5).alignment = Alignment(wrap_text=True)

g.cell(row=24, column=1, value="Cost budget, % of net sales (brief A level 1, illustrative)").font = font(bold=True)
header(g, 25, ["Cost line", "% of net sales (input)", "G1 ₹ per period", "G2 ₹ per period", "Actual Nov 2026 (SSOT)"])
costs = [("Cost of goods sold", 0.35, None), ("Advertising", 0.25, 0.532), ("Logistics and fulfilment", 0.08, None),
         ("Employees", 0.08, None), ("Other operating expenses", 0.10, None), ("Payment and financial costs", 0.04, None)]
for i, (name, p, act) in enumerate(costs):
    rr = 26 + i
    put(g, rr, 1, name); put(g, rr, 2, p, "%", inp=True); put(g, rr, 3, f"=B{rr}*$B$6", "INR"); put(g, rr, 4, f"=B{rr}*$C$6", "INR")
    put(g, rr, 5, act, "%", fill=DATA_FILL if act is not None else None)
put(g, 32, 1, "Net profit (what is left)"); put(g, 32, 2, "=1-SUM(B26:B31)", "%"); put(g, 32, 3, "=B32*$B$6", "INR"); put(g, 32, 4, "=B32*$C$6", "INR")
put(g, 32, 5, 0.048, "%", fill=DATA_FILL)
put(g, 33, 1, "Meets minimum margin?"); put(g, 33, 2, '=IF(B32>=B7,"Yes","No — budgets too high")')
put(g, 33, 5, "Nov actual: ad spend ₹16.67 L = 53.2 % of net sales; SSOT net profit ₹1.51 L = 4.8 % (before fixed costs)")

g.cell(row=35, column=1, value="A06 Meta Ads share of the goal (Q-A2) — fill these to set A06's CPA target").font = font(bold=True)
put(g, 36, 1, "Meta ad budget per month (₹)"); put(g, 36, 2, None, "INR", inp=True); put(g, 36, 5, "Nov 2026 actual ≈ ₹10.7 L (median ₹35.7 k / day). Leave blank until decided.")
put(g, 37, 1, "Meta profit target per month (₹, negative = allowed loss)"); put(g, 37, 2, None, "INR", inp=True); put(g, 37, 5, "Nov 2026 actual: −₹68,548 (Oct −₹3,92,074)")
put(g, 38, 1, "Meta contribution before ads per order (₹)"); put(g, 38, 2, 1286, "INR", inp=True); put(g, 38, 5, "Nov 2026 actual (Oct ₹1,051). Equals Meta break-even CPA.")
put(g, 39, 1, "Meta break-even CPA (₹)"); put(g, 39, 2, "=B38", "INR"); put(g, 39, 5, "Above this, the average order loses money")
put(g, 40, 1, "Meta CPA needed for the profit target (₹)"); put(g, 40, 2, '=IF(OR(B36="",B37=""),"",B36*B38/(B37+B36))', "INR")
put(g, 40, 5, "From profit = (budget ÷ CPA) × contribution − budget  ⇒  CPA = budget × contribution ÷ (profit + budget)")
for rr in range(4, 41):
    g.cell(row=rr, column=5).alignment = Alignment(wrap_text=True, vertical="top")
g.freeze_panes = "B4"

# ---------------- Departments + Agents ----------------
DEPTS = [  # name, sheet, objective, brief-B target, composite, agents
    ("Management", "Management", "Achieve profitable growth", "₹5 Cr monthly sales with 10 % net profit (G2); ₹3 L / day at 10 % (G1)", "Enterprise Health Index / Goal Deviation Index (CM-001)", "A01 A02 A03"),
    ("Finance & Accounts", "Finance", "Protect margins and liquidity", "10 % net profitability and ₹5 L cash floor", "Financial Stability Index / Cash Flow Pressure (CM-011)", "A04 A38 A39"),
    ("Performance Marketing", "Performance Marketing", "Generate profitable demand", "Advertising cost within 25 % of net sales", "Demand Efficiency Index (CM-004)", "A05 A06 A07 A08"),
    ("Creative & Design", "Creative", "Maintain effective creative supply", "Minimum 90 % first-pass approval rate", "Creative Effectiveness / Exhaustion (CM-005), Approval Friction (CM-006)", "A09 A10 A11"),
    ("Website & Technology", "Website", "Maximise website conversion", "Minimum 2.5 % conversion rate", "Conversion Health Index (CM-008)", "A12 A13 A14"),
    ("Merchandising", "Merchandising", "Increase basket value", "Minimum ₹2,000 AOV", "—", "A15 A16 A17"),
    ("Inventory", "Inventory", "Maintain product availability", "Minimum 98 % demand-weighted availability", "Inventory Readiness Risk (CM-009)", "A18 A19 A20"),
    ("Procurement", "Procurement", "Ensure cost-efficient replenishment", "Minimum 95 % on-time supplier delivery", "Procurement Reliability Risk (CM-012)", "A21 A22"),
    ("Quality Control", "Quality Control", "Minimise defective products", "Maximum 1 % defect rate", "—", "A23"),
    ("Warehouse", "Warehouse", "Ensure accurate and timely fulfilment", "Minimum 98 % on-time dispatch", "Fulfilment Pressure Index (CM-013)", "A24 A25 A26 A27"),
    ("Logistics", "Logistics", "Maximise successful deliveries", "Minimum 90 % successful delivery rate", "Delivery Efficiency Index", "A28 A29 A30"),
    ("Customer Service", "Customer Service", "Resolve customer issues efficiently", "Minimum 95 % SLA compliance", "Customer Friction Index (CM-014)", "A31"),
    ("Retention & CRM", "Retention & CRM", "Increase repeat purchases", "Minimum 25 % repeat customer rate", "—", "A32 A33"),
    ("Product Development", "Product Development", "Develop commercially profitable products", "Minimum 65 % product gross margin", "Product Viability Risk (CM-018)", "A34 A35"),
    ("Human Resources", "Human Resources", "Maintain productive workforce capacity", "Minimum 95 % critical-task SLA compliance", "Workforce Capacity Risk (CM-015)", "A36 A37"),
    ("Seleric Intelligence", "Seleric Intelligence", "Improve business decisions continuously", "Measurable incremental profit and prediction accuracy", "Seleric Intelligence Scorecard", "A40"),
]
d = wb.create_sheet("Departments")
title(d, "Departments (L2)", "Objectives and targets from brief B §2 (proposed). Owner column is yours to fill.")
header(d, 3, ["Department", "Sheet", "Primary objective", "Measurable target (brief, proposed)", "Composite meter", "Agents", "Accountable person (input)"], [24, 22, 38, 52, 52, 18, 26])
for i, (name, sheet, obj, tgt, cm, ags) in enumerate(DEPTS):
    rr = 4 + i
    for col, v in enumerate([name, sheet, obj, tgt, cm, ags], 1):
        c = d.cell(row=rr, column=col, value=v); c.font = font(); c.border = BOX; c.alignment = Alignment(wrap_text=True, vertical="top")
    c = d.cell(row=rr, column=2); c.hyperlink = f"#'{sheet}'!A1"; c.font = font("0563C1")
    put(d, rr, 7, None, inp=True)
d.freeze_panes = "A4"

AG = [
    ("A01", "CEO Agent", "Management", "—", "Achieve enterprise goals", "Revenue, net profit, cash"),
    ("A02", "Revenue Agent", "Management", "A01", "Achieve sales target", "Sales velocity, forecast deviation"),
    ("A03", "Profitability Agent", "Management", "A01", "Maintain target margins", "Contribution margin, net margin"),
    ("A04", "Cash Management Agent", "Finance & Accounts", "A01", "Maintain liquidity", "Cash balance, payment commitments"),
    ("A05", "Performance Marketing Agent", "Performance Marketing", "A02", "Generate profitable demand", "CAC, ROAS, marginal ROAS"),
    ("A06", "Meta Ads Agent", "Performance Marketing", "A05", "Optimise Meta acquisition", "CPM, CTR, CPC, CPA"),
    ("A07", "Google Ads Agent", "Performance Marketing", "A05", "Optimise Google acquisition", "CPC, conversion rate, ROAS"),
    ("A08", "Budget Allocation Agent", "Performance Marketing", "A05", "Allocate capital efficiently", "Marginal profit per rupee spent"),
    ("A09", "Creative Strategy Agent", "Creative & Design", "A05", "Maintain effective creative supply", "Fatigue, winning creative ratio"),
    ("A10", "Creative Production Agent", "Creative & Design", "A09", "Produce required creative assets", "Output, turnaround, accuracy"),
    ("A11", "Creative Approval Agent", "Creative & Design", "A09", "Prevent approval bottlenecks", "Backlog, review time, exposure"),
    ("A12", "Website Conversion Agent", "Website & Technology", "A02", "Maximise conversion", "ATC, checkout rate, CVR"),
    ("A13", "PDP Agent", "Website & Technology", "A12", "Improve product-level conversion", "PDP conversion, accuracy, completeness"),
    ("A14", "Website Health Agent", "Website & Technology", "A12", "Prevent technical revenue leakage", "Uptime, errors, loading speed"),
    ("A15", "Merchandising Agent", "Merchandising", "A02", "Improve product mix and AOV", "AOV, attachment rate, margin mix"),
    ("A16", "Pricing Agent", "Merchandising", "A15", "Optimise price and profitability", "Elasticity, realised margin"),
    ("A17", "Promotion Agent", "Merchandising", "A15", "Generate profitable incremental sales", "Incremental contribution, discount cost"),
    ("A18", "Demand Forecasting Agent", "Inventory", "A19", "Predict SKU-level demand", "Forecast error, forecast bias"),
    ("A19", "Inventory Agent", "Inventory", "A02", "Maintain profitable stock availability", "Stock cover, stockout risk"),
    ("A20", "Replenishment Agent", "Inventory", "A19", "Prevent inventory shortages", "Reorder timing, replenishment gap"),
    ("A21", "Procurement Agent", "Procurement", "A03", "Optimise sourcing", "Landed cost, lead time"),
    ("A22", "Supplier Agent", "Procurement", "A21", "Maintain supplier reliability", "On-time delivery, defect rate"),
    ("A23", "Quality Control Agent", "Quality Control", "A21", "Reduce product defects", "Defect rate, rejection rate"),
    ("A24", "Warehouse Agent", "Warehouse", "A03", "Fulfil demand efficiently", "Capacity, dispatch SLA"),
    ("A25", "Picking Agent", "Warehouse", "A24", "Pick orders accurately", "Accuracy, picking time"),
    ("A26", "Packing Agent", "Warehouse", "A24", "Pack orders efficiently", "Packing time, packaging cost"),
    ("A27", "Dispatch Agent", "Warehouse", "A24", "Ensure timely dispatch", "Dispatch backlog, SLA compliance"),
    ("A28", "Logistics Agent", "Logistics", "A03", "Optimise delivery performance", "Delivery rate, shipping cost"),
    ("A29", "RTO Prevention Agent", "Logistics", "A28", "Reduce failed deliveries", "RTO probability, COD confirmation"),
    ("A30", "Returns Agent", "Logistics", "A28", "Minimise return-related losses", "Return rate, recovery value"),
    ("A31", "Customer Service Agent", "Customer Service", "A02", "Resolve customer friction", "Response time, resolution rate"),
    ("A32", "Retention Agent", "Retention & CRM", "A02", "Generate repeat purchases", "Repeat rate, customer lifetime value"),
    ("A33", "CRM Agent", "Retention & CRM", "A32", "Monetise existing customer base", "Incremental CRM revenue"),
    ("A34", "Product Development Agent", "Product Development", "A03", "Develop profitable products", "Product margin, sell-through"),
    ("A35", "Product Launch Agent", "Product Development", "A34", "Accelerate commercial readiness", "Launch delay, readiness score"),
    ("A36", "Workforce Agent", "Human Resources", "A03", "Optimise organisational capacity", "Workload, productivity"),
    ("A37", "Task Allocation Agent", "Human Resources", "A36", "Assign work by business impact", "Completion rate, dependency delays"),
    ("A38", "Accounts Agent", "Finance & Accounts", "A04", "Maintain financial accuracy", "Reconciliation, reporting accuracy"),
    ("A39", "Payment Agent", "Finance & Accounts", "A04", "Optimise payment scheduling", "Payment deadlines, cash exposure"),
    ("A40", "Intelligence Agent", "Seleric Intelligence", "A01", "Improve system decision-making", "Prediction error, decision effectiveness"),
]
a = wb.create_sheet("Agents")
title(a, "Agent registry (L3)", "From brief A §3. Parent agents are proposed (brief A §2 hierarchy); change them in the yellow column.")
header(a, 3, ["ID", "Agent", "Department", "Parent agent (proposed)", "Primary objective", "Bottom-level metrics (brief)", "Phase", "Authority", "Accountable person (input)"], [7, 28, 22, 14, 38, 40, 26, 16, 26])
for i, (aid, nm, dep, par, obj, met) in enumerate(AG):
    rr = 4 + i
    phase = "Phase 1 (objective + metrics) — requirements written" if aid == "A06" else "Planned"
    for col, v in enumerate([aid, nm, dep, None, obj, met, phase, "Propose-only"], 1):
        c = a.cell(row=rr, column=col, value=v); c.font = font(); c.border = BOX; c.alignment = Alignment(wrap_text=True, vertical="top")
    put(a, rr, 4, par, inp=True); put(a, rr, 9, None, inp=True)
a.freeze_panes = "C4"

# ---------------- Department threshold sheets ----------------
COLS = ["Metric ID", "Agent", "Metric", "Definition / formula", "Unit", "Better when", "Frequency", "Data source", "Data available",
        "Baseline p10", "Baseline median", "Baseline p90", "Baseline basis", "Brief proposal", "G1 target (input)",
        "Good edge (score 0.40)", "Ugly edge (score 0.80)", "Excellent edge (score 0.20)", "Bad line (score 0.60)", "Median today is",
        "Threshold source", "Reviewer", "Reviewed on", "Notes"]
WID = [11, 7, 28, 44, 7, 9, 10, 30, 10, 12, 12, 12, 22, 24, 14, 14, 14, 14, 14, 12, 13, 14, 12, 50]
G = "Goals!"
# metric tuple: id, agent, name, definition, unit, dir(H/L), freq, source, avail, bkey, brief, good, ugly, src, note
# good/ugly: number, '=formula', 'MED'/'P10'/'P90' (history formula), or None
M = {
"Management": [
 ("MGT-01", "A01", "Net sales per day", "Σ net sales (SSOT), all channels", "INR", "H", "Daily", "serve.ssot_pnl_daily", "Yes", "net_sales_day", "₹3 L / day (G1); ₹16.67 L (G2)", f"={G}B5", "MED", "goal_math", "Ugly = today's median: staying at today's level fails G1."),
 ("MGT-02", "A01", "SSOT net profit per day", "Net sales − net COGS − ad spend (+ platform adj.); before fixed costs", "INR", "H", "Daily", "serve.ssot_pnl_daily", "Yes", "net_profit_day", "₹30 k / day (G1)", f"={G}B8", 0, "goal_math", "Ugly = loss. Excludes salaries/rent (Q-C2)."),
 ("MGT-03", "A03", "Net margin (SSOT, before fixed costs)", "SSOT net profit ÷ net sales", "%", "H", "Daily", "serve.ssot_pnl_daily", "Yes", "net_margin", "≥ 10 %", f"={G}B7", 0, "brief", "Ugly = loss-making day."),
 ("MGT-04", "A03", "Contribution margin before ads", "Contribution before ads ÷ net sales", "%", "H", "Daily", "serve.ssot_pnl_daily", "Yes", "contrib_margin", "", "MED", "P10", "history", ""),
 ("MGT-05", "A02", "Orders per day", "Orders placed, all channels (SSOT)", "count", "H", "Daily", "serve.ssot_pnl_daily", "Yes", "orders_day", "926 / day (G2)", f"={G}B20", "MED", "goal_math", "G1 orders from the Goals equation (website only)."),
 ("MGT-06", "A02", "Sales velocity vs plan", "Month-to-date net sales ÷ (G1 daily target × days elapsed)", "%", "H", "Daily", "serve.ssot_pnl_daily", "Yes", None, "", 1.0, None, "owner_set", "Needs month-to-date logic; Ugly edge for you to set."),
 ("MGT-07", "A02", "Forecast deviation", "|actual − forecast| ÷ forecast", "%", "L", "Daily", "— (no sales forecast stored)", "No", None, "", None, None, "", "No forecast is stored today."),
],
"Finance": [
 ("FIN-01", "A04", "Bank balance", "Closing bank balance", "INR", "H", "Daily", "— (bank / accounting not connected)", "No", None, "Never below ₹5 L", None, f"={G}B10", "brief", "Q-C2: finance data source."),
 ("FIN-02", "A04", "Payment commitments covered", "Cash available ÷ payments due in the next 30 days", "%", "H", "Daily", "—", "No", None, "100 % (salaries, mandatory payments)", 1.0, None, "brief", ""),
 ("FIN-03", "A03", "Ad spend ÷ net sales (all channels)", "Σ ad spend ÷ Σ net sales", "%", "L", "Daily", "serve.ssot_pnl_daily", "Yes", "ad_pct_sales", "≤ 25 % / 25–35 % / > 35 %", 0.25, 0.35, "brief", "Oct–Nov median 60 %: every normal day is Ugly under the brief."),
 ("FIN-04", "A38", "Reconciliation match", "Share of report numbers tying to SSOT", "%", "H", "Weekly", "go-live reconciliation pages (:8798)", "Partial", None, "", None, None, "", "Exists as pages, not as a metric."),
 ("FIN-05", "A39", "Overdue payment ratio", "Payments past due ÷ payments due", "%", "L", "Daily", "serve.purchase_requests.payment_due_date (vendors only)", "Partial", None, "Within approved limits", None, None, "", "Vendor bills only; no salaries or other payables."),
],
"Performance Marketing": [
 ("PM-01", "A05", "Blended CAC", "Shopify ad spend ÷ new customers", "INR", "L", "Daily", "ssot_cac (catalogue)", "Yes", "cac", "", "MED", "P90", "history", ""),
 ("PM-02", "A05", "Marginal ROAS", "Δ net sales ÷ Δ spend at the current spend level", "ratio", "H", "Weekly", "— (needs response curves, phase L6)", "No", None, "", None, None, "", ""),
 ("PM-03", "A06", "Meta ad spend per day", "Σ Meta spend", "INR", "H", "Hourly", "serve.meta_ads_daily/hourly", "Yes", "meta_spend_day", "Within A05 envelope", None, None, "owner_set", "Set from Goals!B36 (monthly budget ÷ 30) once decided."),
 ("PM-04", "A06", "Meta link CTR", "Link clicks ÷ impressions", "%2", "H", "Hourly", "serve.meta_ads_daily", "Yes", "meta_link_ctr", "≥ 2 % / 1–2 % / < 1 %", 0.02, 0.01, "brief", "Catalogue 'ctr' uses all clicks (Q-A1)."),
 ("PM-05", "A06", "Meta link CPC", "Spend ÷ link clicks", "INR.0", "L", "Hourly", "serve.meta_ads_daily", "Yes", "meta_link_cpc", "≤ ₹12 / ₹12–20 / > ₹20", 12, 20, "brief", "Brief marks no day Good (lowest ₹16.3)."),
 ("PM-06", "A06", "Meta CPM", "Spend ÷ impressions × 1,000", "INR", "L", "Hourly", "serve.meta_ads_daily", "Yes", "meta_cpm", "", "MED", "P90", "history", ""),
 ("PM-07", "A06", "Meta hook rate", "3-second video views ÷ impressions (video ads)", "%", "H", "Daily", "serve.meta_ads_daily", "Partial", "meta_hook", "", "MED", "P10", "history", "Baseline mixes image ads; re-run on video only."),
 ("PM-08", "A06", "Meta hold rate", "ThruPlays ÷ 3-second views (video ads)", "%", "H", "Daily", "serve.meta_ads_daily", "Partial", "meta_hold", "", "MED", "P10", "history", "As hook rate."),
 ("PM-09", "A06", "Meta CPA (our attribution)", "Meta spend ÷ Meta-attributed orders", "INR", "L", "Daily", "serve.ssot_ad_pnl_daily (channel meta)", "Yes", "meta_cpa", "≤ ₹400 / ₹400–550 / > ₹550", f"={G}B40", f"={G}B39", "goal_math", "Good = CPA needed for the Meta profit target; Ugly = break-even. Brief marks all 61 days Ugly."),
 ("PM-10", "A06", "Meta net ROAS", "Meta net sales ÷ Meta spend", "ratio", "H", "Daily", "ssot_campaign_net_roas", "Yes", "meta_roas", "", "MED", "P10", "history", "Observed only; decisions use profit, not ROAS."),
 ("PM-11", "A06", "Meta contribution per order", "Contribution before ads ÷ Meta orders (= break-even CPA)", "INR", "H", "Daily", "serve.ssot_ad_pnl_daily", "Yes", "meta_contrib_per_order", "", None, None, "", "Monthly value. Owned by A03/A15; A06 reads it."),
 ("PM-12", "A06", "Meta spend ÷ company net sales", "Meta spend ÷ Σ net sales", "%", "L", "Daily", "meta_ads_daily + ssot_pnl_daily", "Yes", None, "≤ 25 % / 25–35 % / > 35 %", 0.25, 0.35, "brief", "Oct–Nov p10/median/p90 = 26.3 / 36.6 / 52.4 %. Denominator open (Q-A3)."),
 ("PM-13", "A06", "Profitable campaign spend share", "Spend in campaigns with net profit > 0 ÷ Meta spend", "%", "H", "Daily", "serve.ssot_ad_pnl_daily", "Yes", "meta_profitable_spend_share", "≥ 80 % / 60–80 % / < 60 %", 0.80, 0.60, "brief", "Window open (Q-A8); Oct 4.9 %, Nov 36.7 % (campaign-month)."),
 ("PM-14", "A06", "Spend on out-of-stock products", "Spend on campaigns advertising a 0-stock product ÷ Meta spend", "%", "L", "Daily", "campaign_products × inventory_stock_current", "Partial", None, "0 % / 0–2 % / > 2 %", 0.0, 0.02, "brief", "Product ↔ stock key unverified (Q-A4)."),
 ("PM-15", "A06", "Creative fatigue risk", "0–1 from CTR decline and orders per ₹1k, last 3 vs prior 11 days", "score", "L", "Daily", "bot_eda.fatigue (not yet a catalogue metric)", "Partial", None, "≤ 0.25 / 0.25–0.60 / > 0.60", 0.25, 0.60, "brief", ""),
 ("PM-16", "A06", "Frequency", "Impressions ÷ reach, same window", "ratio", "L", "Daily", "Meta insights (window reach)", "Partial", None, "", None, None, "", "Daily reach is not summable; needs window-level reach."),
 ("PM-17", "A07", "Google CPC", "Google spend ÷ clicks", "INR.0", "L", "Daily", "serve.ssot_ad_pnl_daily (channel google)", "Yes", "google_cpc", "", "MED", "P90", "history", ""),
 ("PM-18", "A07", "Google CPA", "Google spend ÷ Google-attributed orders", "INR", "L", "Daily", "serve.ssot_ad_pnl_daily", "Yes", "google_cpa", "", "MED", "P90", "history", ""),
 ("PM-19", "A07", "Google net ROAS", "Google net sales ÷ Google spend", "ratio", "H", "Daily", "serve.ssot_ad_pnl_daily", "Yes", "google_roas", "", "MED", "P10", "history", ""),
 ("PM-20", "A08", "Marginal profit per rupee", "Δ profit ÷ Δ spend by campaign", "ratio", "H", "Weekly", "— (phase L6 response curves)", "No", None, "", None, None, "", ""),
],
"Creative": [
 ("CR-01", "A09", "Active creatives", "Creatives with spend in the last 7 days", "count", "H", "Daily", "serve.meta_ads_daily", "Yes", "active_meta_creatives", "", None, None, "", "77 in 2026-11-24..30."),
 ("CR-02", "A09", "Winning creative ratio", "Creatives beating account CPA ÷ active creatives", "%", "H", "Weekly", "meta_ads_daily + ssot_ad_pnl_daily", "Partial", None, "", None, None, "", "Definition of 'winning' to agree."),
 ("CR-03", "A10", "Creative output", "New creatives delivered per week", "count", "H", "Weekly", "— (ad-creative tool not connected)", "No", None, "", None, None, "", "Q-A5."),
 ("CR-04", "A10", "Creative turnaround", "Hours from brief to delivered creative", "hours", "L", "Weekly", "—", "No", None, "", None, None, "", ""),
 ("CR-05", "A11", "Average approval time", "Hours from submitted to approved", "hours", "L", "Daily", "—", "No", None, "≤ 4 h / 4–12 h / > 12 h", 4, 12, "brief", ""),
 ("CR-06", "A11", "Overdue approval ratio", "Approvals past SLA ÷ approvals pending", "%", "L", "Daily", "—", "No", None, "≤ 5 % / 5–20 % / > 20 %", 0.05, 0.20, "brief", ""),
 ("CR-07", "A11", "First-pass approval rate", "Approved without rework ÷ submitted", "%", "H", "Weekly", "—", "No", None, "≥ 90 % / 70–90 % / < 70 %", 0.90, 0.70, "brief", "Brief B department target: ≥ 90 %."),
 ("CR-08", "A11", "Creative supply coverage", "Days of fresh creatives ready at current refresh rate", "days", "H", "Daily", "—", "No", None, "≥ 7 / 3–7 / < 3 days", 7, 3, "brief", ""),
 ("CR-09", "A11", "Critical campaigns without replacements", "Count of top-spend campaigns with no approved replacement creative", "count", "L", "Daily", "—", "No", None, "0 / 1–2 / > 2", 0, 2, "brief", ""),
],
"Website": [
 ("WEB-01", "A12", "Sessions per day", "Sessions on the store (our tracker)", "count", "H", "Hourly", "serve.session_funnel", "Yes", "sessions_day", "37,037 / day (G2)", f"={G}B16", "MED", "goal_math", "G1 required sessions from the Goals equation."),
 ("WEB-02", "A12", "Conversion rate", "Purchasing sessions ÷ sessions", "%2", "H", "Daily", "serve.session_funnel", "Yes", "cvr", "≥ 2.5 % / 1.5–2.5 % / < 1.5 %", 0.025, 0.015, "brief", "Median 1.48 % sits on the Ugly line."),
 ("WEB-03", "A12", "Session-to-cart rate", "Sessions with add-to-cart ÷ sessions", "%", "H", "Daily", "serve.session_funnel", "Partial", "atc_rate", "≥ 8 % / 5–8 % / < 5 %", 0.08, 0.05, "brief", "Tracker caveats (audit 2026-10-24)."),
 ("WEB-04", "A12", "Cart-to-checkout rate", "Sessions reaching checkout ÷ sessions with add-to-cart", "%", "H", "Daily", "serve.session_funnel", "Partial", "cart_to_checkout", "≥ 55 % / 40–55 % / < 40 %", 0.55, 0.40, "brief", "Above 100 % on some days: checkout without a tracked add-to-cart (buy-now / 1-click). Fix tracking first."),
 ("WEB-05", "A12", "Checkout-to-purchase rate", "Purchasing sessions ÷ sessions reaching checkout", "%", "H", "Daily", "serve.session_funnel", "Yes", "checkout_to_purchase", "≥ 57 % / 40–57 % / < 40 %", 0.57, 0.40, "brief", ""),
 ("WEB-06", "A12", "Payment failure rate", "Failed or errored sale attempts ÷ completed + failed", "%", "L", "Daily", "serve.fct_payment", "Yes", "payment_failure", "≤ 2 % / 2–5 % / > 5 %", 0.02, 0.05, "brief", "Oct–Nov value (not daily percentiles)."),
 ("WEB-07", "A12", "Critical purchase blockers", "Open incidents that stop checkout", "count", "L", "Hourly", "—", "No", None, "0 / — / ≥ 1", 0, 1, "brief", ""),
 ("WEB-08", "A13", "PDP add-to-cart rate", "PDP add-to-cart page views ÷ PDP views", "%", "H", "Daily", "pdp_add_to_cart_rate (catalogue)", "Partial", None, "", None, None, "", "PDP events live since 2026-10-26; baseline not computed here."),
 ("WEB-09", "A14", "Uptime", "Minutes store reachable ÷ minutes", "%2", "H", "Hourly", "—", "No", None, "", None, None, "", ""),
 ("WEB-10", "A14", "Page load time (p75)", "75th percentile load time", "ratio", "L", "Daily", "—", "No", None, "", None, None, "", "Seconds."),
],
"Merchandising": [
 ("MER-01", "A15", "AOV (gross)", "Gross sales ÷ orders", "INR", "H", "Daily", "serve.ssot_pnl_daily", "Yes", "aov_gross", "≥ ₹2,000", 2000, "P10", "brief", "Ugly = worse 10 % of days (history)."),
 ("MER-02", "A15", "Units per order (attachment)", "Units ÷ orders", "ratio", "H", "Daily", "serve.ssot_pnl_daily", "Yes", "units_per_order", "", "MED", "P10", "history", ""),
 ("MER-03", "A16", "Realisation", "Net sales ÷ gross sales (after returns, cancels)", "%", "H", "Daily", "serve.ssot_pnl_daily", "Yes", "realisation", "90 % (brief A)", 0.90, "P10", "brief", ""),
 ("MER-04", "A17", "Discount rate", "Discounts ÷ gross sales", "%", "L", "Daily", "serve.ssot_pnl_daily", "Yes", "discount_rate", "", "MED", "P90", "history", "Check against catalogue ssot_discount_rate definition."),
 ("MER-05", "A16", "Price elasticity", "% change in units ÷ % change in price", "ratio", "H", "Monthly", "—", "No", None, "", None, None, "", ""),
],
"Inventory": [
 ("INV-01", "A19", "Demand-weighted availability", "Σ demand of in-stock SKUs ÷ Σ demand", "%", "H", "Daily", "inventory_stock_current + sales", "Partial", None, "≥ 98 % / 90–98 % / < 90 %", 0.98, 0.90, "brief", "Unweighted today: 67 % of SKUs that moved in 90 days have stock."),
 ("INV-02", "A19", "Out-of-stock SKU share", "SKUs with available ≤ 0 ÷ SKUs that moved in 90 days", "%", "L", "Daily", "serve.inventory_stock_current", "Yes", "oos_sku_share", "", None, None, "", "Snapshot 2026-12-02."),
 ("INV-03", "A19", "Aged inventory share", "Stock value older than 90 days ÷ stock value", "%", "L", "Weekly", "serve.inventory_stock_current", "Yes", "aged_stock_share", "≤ 10 % / 10–20 % / > 20 %", 0.10, 0.20, "brief", ""),
 ("INV-04", "A19", "Inventory accuracy", "Counted = system ÷ SKUs counted", "%", "H", "Monthly", "—", "No", None, "≥ 99 % / 95–99 % / < 95 %", 0.99, 0.95, "brief", ""),
 ("INV-05", "A19", "Forecast stockout probability", "P(stock-out within lead time)", "%", "L", "Daily", "— (needs forecast)", "No", None, "≤ 5 % / 5–20 % / > 20 %", 0.05, 0.20, "brief", ""),
 ("INV-06", "A18", "Forecast error (WAPE)", "Σ|actual − forecast| ÷ Σ actual", "%", "L", "Weekly", "—", "No", None, "", None, None, "", ""),
 ("INV-07", "A20", "Replenishment SLA", "POs received by need date ÷ POs", "%", "H", "Weekly", "serve.purchase_requests", "Partial", None, "≥ 95 % / 80–95 % / < 80 %", 0.95, 0.80, "brief", "Need dates not recorded."),
],
"Procurement": [
 ("PRC-01", "A21", "PO lead time", "Days from order to stock posted (median)", "days", "L", "Weekly", "serve.purchase_requests", "Yes", "po_lead_days", "", None, None, "", "Median 16 days, POs posted in the last 180 days (197)."),
 ("PRC-02", "A22", "On-time supplier delivery", "POs with actual ≤ planned lead days ÷ POs", "%", "H", "Weekly", "serve.purchase_requests", "Partial", None, "≥ 95 %", 0.95, None, "brief", "Planned lead days are mostly 0 (median 0), so on-time cannot be measured yet."),
 ("PRC-03", "A22", "Fill rate", "Received qty ÷ ordered qty (median PO)", "%", "H", "Weekly", "serve.purchase_requests", "Yes", "po_fill_rate", "", None, None, "", "Median PO 100 %."),
 ("PRC-04", "A21", "Landed cost per unit", "Purchase + freight + duties ÷ units", "INR", "L", "Monthly", "purchase_requests (freight) + lines", "Partial", None, "", None, None, "", ""),
],
"Quality Control": [
 ("QC-01", "A23", "Damage rate at QC", "Damaged qty ÷ inspected qty", "%2", "L", "Weekly", "serve.quality_checks", "Partial", "qc_damage_rate", "≤ 1 % defect rate (brief B)", 0.01, None, "brief", "810 checks since 2026-08-11 but only 1 damaged unit of 27,754: check that damage is being entered."),
 ("QC-02", "A23", "Rejection rate", "Rejected checks ÷ checks", "%", "L", "Weekly", "serve.quality_checks", "Partial", "qc_rejection_rate", "", None, None, "", "0 rejections recorded."),
],
"Warehouse": [
 ("WH-01", "A24", "On-time dispatch", "Orders dispatched within SLA ÷ orders", "%", "H", "Daily", "— (no dispatch timestamps in warehouse)", "No", None, "≥ 98 % / 90–98 % / < 90 %", 0.98, 0.90, "brief", ""),
 ("WH-02", "A24", "Order accuracy", "Orders without a wrong-item complaint ÷ orders", "%", "H", "Weekly", "—", "No", None, "≥ 99.5 % / 97–99.5 % / < 97 %", 0.995, 0.97, "brief", ""),
 ("WH-03", "A24", "Capacity utilisation", "Orders processed ÷ daily capacity", "%", "L", "Daily", "—", "No", None, "70–85 % good / 85–95 % / > 95 %", 0.85, 0.95, "brief", "Below 70 % is idle capacity; this sheet tracks the upper side."),
 ("WH-04", "A26", "Packaging cost per order", "Packaging cost ÷ orders", "INR.0", "L", "Daily", "serve.ssot_pnl_daily", "Yes", "packaging_per_order", "", "MED", "P90", "history", ""),
 ("WH-05", "A27", "Dispatch backlog", "Paid orders not dispatched after 24 h", "count", "L", "Hourly", "—", "No", None, "", None, None, "", ""),
],
"Logistics": [
 ("LOG-01", "A28", "Successful delivery rate", "Delivered ÷ shipped", "%", "H", "Daily", "— (courier status not in warehouse)", "Partial", None, "≥ 90 %", 0.90, None, "brief", ""),
 ("LOG-02", "A28", "Courier cost per order", "Courier cost ÷ orders", "INR.0", "L", "Daily", "serve.ssot_pnl_daily", "Partial", "courier_per_order", "", "MED", "P90", "history", "Courier bills post late (DTDC Oct bill not imported), so recent days read low."),
 ("LOG-03", "A29", "RTO rate", "RTO orders ÷ shipped orders", "%", "L", "Daily", "ssot rto_cost (total only)", "Partial", None, "", None, None, "", "No per-order RTO flag in serve.return_lifecycle."),
 ("LOG-04", "A29", "COD share", "COD orders ÷ orders", "%", "L", "Daily", "serve.commerce_orders", "Yes", "cod_share", "", None, None, "", "Oct–Nov value 2.4 %."),
 ("LOG-05", "A30", "Return rate", "Returned orders ÷ orders (mature window)", "%", "L", "Weekly", "serve.commerce_orders", "Yes", "return_rate", "", None, None, "", "Orders 2026-09-23..10-31: 20.6 %."),
 ("LOG-06", "A30", "Cancellation rate", "Cancelled orders ÷ orders", "%", "L", "Weekly", "serve.commerce_orders", "Yes", "cancel_rate", "", None, None, "", "2.2 %."),
],
"Customer Service": [
 ("CS-01", "A31", "First response time", "Median hours to first reply", "hours", "L", "Daily", "— (helpdesk not connected)", "No", None, "", None, None, "", ""),
 ("CS-02", "A31", "Resolution rate", "Tickets resolved ÷ tickets opened", "%", "H", "Weekly", "—", "No", None, "", None, None, "", ""),
 ("CS-03", "A31", "SLA compliance", "Tickets within SLA ÷ tickets", "%", "H", "Weekly", "—", "No", None, "≥ 95 % (brief B)", 0.95, None, "brief", ""),
],
"Retention & CRM": [
 ("RET-01", "A32", "Returning-customer order share", "1 − new-customer orders ÷ orders", "%", "H", "Daily", "serve.ssot_pnl_daily", "Yes", None, "≥ 25 % repeat customer rate (brief B)", 0.25, None, "brief", "Median 43.5 % (1 − 56.5 % new). Not the same as repeat customer rate; definition to agree."),
 ("RET-02", "A32", "90-day LTV contribution", "Contribution per new customer within 90 days", "INR", "H", "Monthly", "ssot ltv90 columns", "Partial", None, "", None, None, "", ""),
 ("RET-03", "A33", "CRM net sales", "Net sales attributed to WhatsApp / SMS / email", "INR", "H", "Daily", "serve.ssot_ad_pnl_daily (channel crm)", "Yes", None, "", None, None, "", ""),
],
"Product Development": [
 ("PD-01", "A34", "Product gross margin", "(Net sales − product cost) ÷ net sales", "%", "H", "Weekly", "serve.ssot_pnl_daily", "Yes", "product_margin", "≥ 65 % (brief B)", 0.65, "P10", "brief", "Median 65.9 %."),
 ("PD-02", "A34", "Sell-through (60 days)", "Units sold ÷ units received", "%", "H", "Monthly", "inventory movements", "Partial", None, "", None, None, "", ""),
 ("PD-03", "A35", "Launch delay", "Days late vs planned launch date", "days", "L", "Per launch", "—", "No", None, "", None, None, "", ""),
],
"Human Resources": [
 ("HR-01", "A36", "Critical-task SLA compliance", "Critical tasks done on time ÷ critical tasks", "%", "H", "Weekly", "— (HRMS has attendance, not tasks)", "No", None, "≥ 95 % (brief B)", 0.95, None, "brief", ""),
 ("HR-02", "A36", "Attendance rate", "Days present ÷ working days", "%", "H", "Weekly", "Horilla HRMS", "Partial", None, "", None, None, "", "Not in the warehouse."),
 ("HR-03", "A37", "Task completion rate", "Tasks completed ÷ tasks due", "%", "H", "Weekly", "—", "No", None, "", None, None, "", ""),
],
"Seleric Intelligence": [
 ("INT-01", "A40", "Prediction error", "|actual − predicted| ÷ |predicted| for scored actions", "%", "L", "Weekly", "— (outcome scoring not built)", "No", None, "", None, None, "", ""),
 ("INT-02", "A40", "Intervention success rate", "Actions meeting their predicted effect ÷ scored actions", "%", "H", "Weekly", "—", "No", None, "", None, None, "", ""),
 ("INT-03", "A40", "False alert rate", "Alerts closed as no action ÷ alerts", "%", "L", "Weekly", "bots runs + monitoring findings", "Partial", None, "", None, None, "", ""),
 ("INT-04", "A40", "Decision latency", "Hours from detection to approved action", "hours", "L", "Weekly", "live_monitor action requests", "Partial", None, "", None, None, "", ""),
],
}
SHEET_OF = {s: n for (n, s, *_r) in DEPTS}
dv_dir = '"Higher,Lower"'; dv_av = '"Yes,Partial,No"'; dv_src = '"brief,history,goal_math,owner_set"'; dv_freq = '"Hourly,Daily,Weekly,Monthly,Per launch"'
counts = {}
for (name, sheet, obj, tgt, cm, ags) in DEPTS:
    ws = wb.create_sheet(sheet)
    title(ws, f"{name} — base thresholds", f"Objective: {obj}. Target (brief, proposed): {tgt}. Agents: {ags}.")
    header(ws, 4, COLS, WID)
    ws.row_dimensions[4].height = 42
    rows = M[sheet]
    counts[sheet] = len(rows)
    for i, t in enumerate(rows):
        (mid, ag, nm, df, unit, dr, fq, srcd, av, bkey, brief, good, ugly, tsrc, note) = t
        r = 5 + i
        fmt = unit
        base = B.get(bkey) if bkey else None
        if mid == "PM-12": base = {"p10": 0.263, "p50": 0.366, "p90": 0.524, "kind": "daily"}
        if mid == "RET-01": base = {"p10": 1 - B["new_cust_share"]["p90"], "p50": 1 - B["new_cust_share"]["p50"], "p90": 1 - B["new_cust_share"]["p10"], "kind": "daily"}
        vals = [mid, ag, nm, df, unit.replace("INR.0", "INR").replace("%2", "%"), "Higher" if dr == "H" else "Lower", fq, srcd, av]
        for col, v in enumerate(vals, 1):
            c = ws.cell(row=r, column=col, value=v); c.font = font(); c.border = BOX; c.alignment = Alignment(wrap_text=True, vertical="top")
        for col, key in ((10, "p10"), (11, "p50"), (12, "p90")):
            v = base.get(key) if base else None
            c = put(ws, r, col, v, fmt, fill=DATA_FILL)
        basis = "" if not base else ("Daily, 2026-10-01..11-30 (61 d)" if base.get("kind") == "daily" else base.get("kind"))
        put(ws, r, 13, basis, fill=DATA_FILL)
        put(ws, r, 14, brief)
        tgt_val = f"={G}B5" if mid == "MGT-01" else (f"={G}B8" if mid == "MGT-02" else (f"={G}B16" if mid == "WEB-01" else (f"={G}B20" if mid == "MGT-05" else (f"={G}B17" if mid == "WEB-02" else (f"={G}B18" if mid == "MER-01" else None)))))
        c = put(ws, r, 15, tgt_val, fmt, inp=True)
        if tgt_val: c.font = font(GREEN)
        def edge(x):
            if x == "MED": return f"=K{r}"
            if x == "P10": return f"=J{r}"
            if x == "P90": return f"=L{r}"
            return x
        for col, x in ((16, good), (17, ugly)):
            c = put(ws, r, col, edge(x), fmt, inp=True)
            if isinstance(x, str) and x.startswith("=Goals"): c.font = font(GREEN)
        put(ws, r, 18, f'=IF(OR(P{r}="",Q{r}=""),"",P{r}+(P{r}-Q{r})/2)', fmt)
        put(ws, r, 19, f'=IF(OR(P{r}="",Q{r}=""),"",(P{r}+Q{r})/2)', fmt)
        put(ws, r, 20, f'=IF(OR(K{r}="",P{r}="",Q{r}=""),"—",IF(F{r}="Higher",IF(K{r}>=P{r},"Good",IF(K{r}>Q{r},"Bad","Ugly")),IF(K{r}<=P{r},"Good",IF(K{r}<Q{r},"Bad","Ugly"))))')
        put(ws, r, 21, tsrc or None, inp=True); put(ws, r, 22, None, inp=True); put(ws, r, 23, None, "yyyy-mm-dd", inp=True)
        c = put(ws, r, 24, note); c.alignment = Alignment(wrap_text=True, vertical="top")
    last = 4 + len(rows)
    for rng, f in ((f"F5:F{last}", dv_dir), (f"I5:I{last}", dv_av), (f"U5:U{last}", dv_src), (f"G5:G{last}", dv_freq)):
        dv = DataValidation(type="list", formula1=f, allow_blank=True); ws.add_data_validation(dv); dv.add(rng)
    ws.freeze_panes = "D5"
    ws.auto_filter.ref = f"A4:X{last}"
    ws.cell(row=last + 2, column=1, value="Yellow = edit · grey = data · green = linked to Goals · black = formula. Good edge = score 0.40, Ugly edge = 0.80; Excellent and the Bad line are computed.").font = font("595959", italic=True)

# ---------------- Composites ----------------
cs = wb.create_sheet("Composites")
title(cs, "Composite meters (L5) — inputs and weights", "Weights from the briefs are placeholders until checked against outcomes (01 core C-13). Each input is a 0–1 risk score; weights must sum to 1.")
header(cs, 3, ["Composite ID", "Composite", "Owner agent", "Input", "Weight (input)", "Input available?", "Source of weight", "Notes"], [13, 30, 11, 44, 13, 14, 22, 50])
CM = [
 ("CM-001", "Goal Deviation Index", "A01", [("Revenue shortfall", .40, "Yes"), ("Profit shortfall", .35, "Yes"), ("Growth trajectory deviation", .15, "Yes"), ("Cash constraint risk", .10, "No")], "brief B §7.1"),
 ("CM-005", "Creative Exhaustion Index", "A09 / A06", [("CTR deterioration", .30, "Yes"), ("CAC (CPA) increase", .25, "Yes"), ("Frequency pressure", .15, "Partial"), ("Conversion deterioration", .20, "Yes"), ("Replacement creative shortage", .10, "No")], "brief B §7.4"),
 ("CM-006", "Approval Friction Index", "A11", [("Approval backlog", .25, "No"), ("Time overdue", .20, "No"), ("Financial exposure", .30, "Partial"), ("Downstream dependencies blocked", .15, "No"), ("Task urgency", .10, "No")], "brief B §7.2 (brief A: backlog .25, delay .20, exposure .30, fatigue .15, shortage .10)"),
 ("CM-009", "Inventory Readiness Risk", "A19", [("Forecasted stockout risk", .35, "No"), ("Supplier replenishment risk", .25, "Partial"), ("Inventory ageing", .15, "Yes"), ("Demand volatility", .15, "Yes"), ("Working capital exposure", .10, "Partial")], "brief B §7.3"),
 ("CM-011", "Cash Flow Pressure Index", "A04", [("Upcoming payment obligations", .30, "Partial"), ("Available cash shortfall", .30, "No"), ("Collection uncertainty", .20, "No"), ("Unplanned expenditure", .10, "No"), ("Minimum reserve breach risk", .10, "No")], "brief B §7.5"),
 ("A06-CM1", "Acquisition Efficiency", "A06", [("Link CPC", .25, "Yes"), ("CPA", .35, "Yes"), ("Link CTR", .20, "Yes"), ("Session conversion rate", .20, "Yes")], "proposed (02 §6)"),
 ("A06-CM3", "Budget Leakage", "A06", [("Spend share in loss-making campaigns", .60, "Yes"), ("Spend on out-of-stock products", .40, "Partial")], "proposed (02 §6)"),
 ("EMP-CM", "Employee composite meter", "A36", [("Accuracy risk", .30, "No"), ("SLA deviation", .25, "No"), ("Capacity shortfall", .20, "No"), ("Quality risk", .15, "No"), ("Cost deviation", .10, "No")], "brief B §9"),
]
r = 4; firsts = []
for cid, nm, own, ins, src in CM:
    firsts.append((cid, nm, r, r + len(ins) - 1))
    for (inp, w, av) in ins:
        for col, v in enumerate([cid, nm, own, inp], 1):
            c = cs.cell(row=r, column=col, value=v); c.font = font(); c.border = BOX
        put(cs, r, 5, w, "0.00", inp=True); put(cs, r, 6, av); put(cs, r, 7, src)
        r += 1
r += 1
cs.cell(row=r, column=1, value="Weight check").font = font(bold=True); r += 1
header(cs, r, ["Composite ID", "Composite", "Weights sum", "Valid?"]); r += 1
for cid, nm, a0, a1 in firsts:
    put(cs, r, 1, cid); put(cs, r, 2, nm); put(cs, r, 3, f"=SUM(E{a0}:E{a1})", "0.00"); put(cs, r, 4, f'=IF(ABS(C{r}-1)<0.001,"OK","Must sum to 1")'); r += 1
r += 1
cs.cell(row=r, column=1, value="Library (brief B §6), inputs not yet defined").font = font(bold=True); r += 1
for cid, nm in [("CM-002", "Profitability Risk Index"), ("CM-003", "Revenue Momentum Index"), ("CM-004", "Demand Efficiency Index"), ("CM-007", "Advertising Continuity Risk"),
                ("CM-008", "Conversion Health Risk"), ("CM-010", "Revenue Leakage Index"), ("CM-012", "Procurement Reliability Risk"), ("CM-013", "Fulfilment Pressure Index"),
                ("CM-014", "Customer Friction Index"), ("CM-015", "Workforce Capacity Risk"), ("CM-016", "Interdepartmental Dependency Risk"), ("CM-017", "Decision Latency Index"),
                ("CM-018", "Product Viability Risk"), ("CM-019", "Opportunity Loss Index"), ("CM-020", "Business Execution Risk")]:
    put(cs, r, 1, cid); put(cs, r, 2, nm); put(cs, r, 4, None, inp=True); r += 1
cs.freeze_panes = "A4"

for ws in wb.worksheets:
    ws.sheet_view.zoomScale = 90
wb.save(OUT)
print("saved", OUT, {k: v for k, v in counts.items()}, "total metrics", sum(counts.values()))
