import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from baselines import q, pct, W  # reruns the main set too; cheap
B = json.load(open(os.path.join(os.path.dirname(__file__), "baselines.json")))
pnl = f"select report_date, sum(net_sales) ns, sum(orders) o, sum(ad_spend) ad, sum(new_customers) nc, sum(cost_courier) cc, sum(cost_packaging) cp, sum(cost_product) cprod from serve.ssot_pnl_daily final where brand_id=20 and report_date between {W} group by report_date"
B["cac"] = pct(pnl, "if(nc>0, ad/nc, nan)")
B["courier_per_order"] = pct(pnl, "cc/o")
B["packaging_per_order"] = pct(pnl, "cp/o")
B["product_margin"] = pct(pnl, "if(ns>0, (ns-cprod)/ns, nan)")
B["meta_profitable_spend_share"] = {"p50": 0.367, "kind": "Nov 2026, campaign-month window"}
B["meta_contrib_per_order"] = {"p50": 1286, "kind": "Nov 2026 (Oct ₹1,051)"}
B["active_meta_creatives"] = {"p50": 77, "kind": "creatives with spend 2026-11-24..30"}
json.dump(B, open(os.path.join(os.path.dirname(__file__), "baselines.json"), "w"), indent=1, default=str)
for k in ["cac", "courier_per_order", "packaging_per_order", "product_margin"]: print(k, B[k])
