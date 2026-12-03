"""Brand-20 baselines for the threshold workbook. Daily p10/p50/p90 over W, or one value for snapshot/mature-window metrics."""
import json, os, subprocess
W = "'2026-10-01' and '2026-11-30'"
M = "'2026-09-23' and '2026-10-31'"   # mature orders: returns mostly in, after the 09-14..22 outage
def q(sql):
    out = subprocess.run(["clickhouse-client", "--host", "127.0.0.1", "--port", "29000", "--user", os.environ["CLICKHOUSE_USER"],
                          "--password", os.environ["CLICKHOUSE_PASSWORD"], "-q", sql + " FORMAT JSONEachRow"], capture_output=True, text=True, check=True).stdout
    return [json.loads(l) for l in out.splitlines()]
def pct(series_sql, expr):
    r = q(f"select quantiles(0.1,0.5,0.9)({expr}) v, count() n from ({series_sql})")[0]
    return {"p10": r["v"][0], "p50": r["v"][1], "p90": r["v"][2], "n": r["n"], "kind": "daily"}
def one(sql, label):
    r = q(sql)[0]; return {"p50": r["v"], "kind": label}
pnl = f"select report_date, sum(net_sales) ns, sum(net_profit) np, sum(orders) o, sum(ad_spend) ad, sum(contribution_before_ads) cb, sum(gross_sales) gs, sum(discounts) disc, sum(new_customers) nc, sum(units) u from serve.ssot_pnl_daily final where brand_id=20 and report_date between {W} group by report_date"
sf = f"select session_date, count() s, sum(converted) cv, sum(stage_add_to_cart) atc, sum(stage_reached_checkout) chk, sum(stage_purchased) pur from serve.session_funnel final where brand_id=20 and session_date between {W} group by session_date"
def ch(c): return f"select report_date, sum(ad_spend) s, sum(clicks) c, sum(orders) o, sum(net_sales) ns, sum(impressions) i from serve.ssot_ad_pnl_daily final where brand_id=20 and channel='{c}' and report_date between {W} group by report_date"
meta = f"select report_date, sum(meta_spend) s, sum(meta_impressions) i, sum(meta_link_clicks) lc, sum(meta_video_3s_views) v3, sum(meta_thruplays) tp from serve.meta_ads_daily final where brand_id=20 and report_date between {W} group by report_date"
B = {
 "net_sales_day": pct(pnl, "ns"), "net_profit_day": pct(pnl, "np"), "net_margin": pct(pnl, "if(ns>0, np/ns, nan)"),
 "orders_day": pct(pnl, "o"), "ad_spend_day": pct(pnl, "ad"), "ad_pct_sales": pct(pnl, "if(ns>0, ad/ns, nan)"),
 "contrib_margin": pct(pnl, "if(ns>0, cb/ns, nan)"), "aov_gross": pct(pnl, "gs/o"), "realisation": pct(pnl, "if(gs>0, ns/gs, nan)"),
 "discount_rate": pct(pnl, "if(gs>0, disc/gs, nan)"), "new_cust_share": pct(pnl, "nc/o"), "units_per_order": pct(pnl, "u/o"),
 "sessions_day": pct(sf, "s"), "cvr": pct(sf, "cv/s"), "atc_rate": pct(sf, "atc/s"), "cart_to_checkout": pct(sf, "chk/atc"), "checkout_to_purchase": pct(sf, "pur/chk"),
 "meta_link_ctr": pct(meta, "lc/i"), "meta_link_cpc": pct(meta, "s/lc"), "meta_cpm": pct(meta, "1000*s/i"), "meta_spend_day": pct(meta, "s"),
 "meta_hook": pct(meta, "v3/i"), "meta_hold": pct(meta, "if(v3>0, tp/v3, nan)"),
 "meta_cpa": pct(ch("meta"), "if(o>0, s/o, nan)"), "meta_roas": pct(ch("meta"), "ns/s"),
 "google_cpc": pct(ch("google"), "if(c>0, s/c, nan)"), "google_cpa": pct(ch("google"), "if(o>0, s/o, nan)"), "google_roas": pct(ch("google"), "if(s>0, ns/s, nan)"),
 "return_rate": one(f"select countIf(pnl_refund_class='RETURN')/count() v from serve.commerce_orders final where brand_id=20 and order_date between {M} and is_test=0", "orders 2026-09-23..10-31"),
 "cancel_rate": one(f"select countIf(pnl_refund_class='CANCELLATION')/count() v from serve.commerce_orders final where brand_id=20 and order_date between {M} and is_test=0", "orders 2026-09-23..10-31"),
 "cod_share": one(f"select avg(is_cod) v from serve.commerce_orders final where brand_id=20 and order_date between {W} and is_test=0", "orders Oct-Nov"),
 "rto_rate": one(f"select uniqExactIf(order_id, rto_cost_refund>0)/(select count() from serve.commerce_orders final where brand_id=20 and order_date between {M} and is_test=0) v from serve.return_lifecycle final where brand_id=20 and order_date between {M}", "orders 2026-09-23..10-31"),
 "payment_failure": one(f"select countIf(transaction_status in ('error','failure'))/countIf(transaction_status in ('success','error','failure')) v from serve.fct_payment where brand_id=20 and transaction_kind='sale' and toDate(transaction_date) between {W}", "sale attempts Oct-Nov"),
 "oos_sku_share": one("select countIf(available_qty<=0)/count() v from serve.inventory_stock_current final where brand_id=20 and days_since_last_movement<=90", "snapshot, SKUs moved in 90 d"),
 "aged_stock_share": one("select sumIf(fifo_value, oldest_stock_age_days>90)/sum(fifo_value) v from serve.inventory_stock_current final where brand_id=20", "snapshot, stock value >90 d old"),
 "po_lead_days": one("select quantile(0.5)(actual_lead_days) v from serve.purchase_requests final where brand_id=20 and inventory_posted_date >= today()-180 and actual_lead_days>=0", "POs posted last 180 d"),
 "po_on_time": one("select avgIf(actual_lead_days<=planned_lead_days, planned_lead_days>0) v from serve.purchase_requests final where brand_id=20 and inventory_posted_date >= today()-180 and actual_lead_days>=0", "POs posted last 180 d"),
 "po_fill_rate": one("select quantile(0.5)(fill_rate) v from serve.purchase_requests final where brand_id=20 and inventory_posted_date >= today()-180", "POs posted last 180 d"),
 "qc_damage_rate": one("select sum(damage_qty)/sum(actual_qty) v from serve.quality_checks final where brand_id=20 and inspection_date >= today()-180", "QC last 180 d"),
 "qc_rejection_rate": one("select avg(is_rejected) v from serve.quality_checks final where brand_id=20 and inspection_date >= today()-180", "QC last 180 d"),
}
json.dump(B, open(os.path.join(os.path.dirname(__file__), "baselines.json"), "w"), indent=1, default=str)
for k, v in B.items(): print(k, {a: (round(b, 4) if isinstance(b, float) else b) for a, b in v.items()})
