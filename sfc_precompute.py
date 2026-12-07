#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MetStat r97 — ساخت روزانهٔ «پیش‌بینی ماهانه و فصلی» روی سرور (یک‌بار در روز، برای همهٔ کاربران).
سایت زندهٔ شما را در Chromium بی‌سر باز می‌کند، همان کد صفحه (67_seasonal_fc.js) پیش‌بینی ۵ ماه را می‌سازد،
نتیجه (بدون نقشهٔ تصویری؛ فقط اعداد) به صورت online/data/sfc/sfc_result_prcp.json و sfc_result_tmean.json روی هاست می‌رود؛
صفحه اگر فایل امروز/دیروز را ببیند، بی‌درنگ نقشه‌ها را نشان می‌دهد و خودش محاسبه نمی‌کند.
اجرا:  python sfc_precompute.py --site https://wtafkik.ir --host $MX_HOST --key $MX_KEY   |   --out dir  (فقط ذخیره، بدون آپلود)"""
import argparse, json, os, sys
from playwright.sync_api import sync_playwright

from sfc_upload import put
from sfc_stage import read_inputs, require_offline

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--site", default="https://wtafkik.ir"); ap.add_argument("--host", default=os.environ.get("MX_HOST", "")); ap.add_argument("--key", default=os.environ.get("MX_KEY", "")); ap.add_argument("--out", default="sfc_pre"); ap.add_argument("--pars", default="prcp,tmean")
    ap.add_argument("--stage-dir", help="Pinned local seasonal index and ERA5; never uploads")
    a = ap.parse_args()
    require_offline(a.stage_dir, a.host)
    staged = read_inputs(a.stage_dir) if a.stage_dir else None
    if staged and a.pars.split(",") != ["prcp", "tmean"]:
        raise ValueError("Staging requires both precipitation and temperature")
    os.makedirs(a.out, exist_ok=True); ok = 0
    JS = """async (par)=>{ try{ SF.o.par=par; SF.o.reg=""; SF.noPre=true; SF.out={}; SF.views={}; await sfLoad(); await sfRunAuto();
        const R=window.sfPack(); return R?JSON.stringify(R):"ERR:"+(document.getElementById('sfStatus')?document.getElementById('sfStatus').textContent:"nopack"); }catch(e){ return "ERR:"+e.message; } }"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        for par in a.pars.split(","):
            pg = b.new_page(viewport={"width": 1200, "height": 900}); pg.set_default_timeout(900000)
            pg.route("**/version.json*", lambda r: r.abort())   # جلوگیری از بارگذاری مجدد خودکار صفحه (علت خطای Execution context was destroyed)
            if staged:
                pg.route("**/data/sfc/sfc_idx.json*", lambda r: r.fulfill(body=staged[0], content_type="application/json"))
                pg.route("**/data/sfc/era5_iran.json*", lambda r: r.fulfill(body=staged[1], content_type="application/json"))
            pg.goto(a.site.rstrip("/") + "/index.html", wait_until="load"); pg.wait_for_timeout(3000)
            pack = "ERR:no-run"
            for t in range(3):      # اگر صفحه وسط کار دوباره بارگذاری شد، صبر و تکرار
                try:
                    pg.wait_for_function("typeof sfRunAuto==='function' && typeof SF!=='undefined' && typeof sfPack==='function'")
                    pack = pg.evaluate(JS, par); break
                except Exception as e:
                    pack = "ERR:" + str(e)[:150]; print("  retry", t + 1, pack[:90]); pg.wait_for_timeout(5000)
            pg.close()
            if pack.startswith("ERR") or len(pack) < 1000: print("✗", par, pack[:200]); continue
            fn = f"sfc_result_{par}.json"
            with open(os.path.join(a.out, fn), "w", encoding="utf8") as f:
                f.write(pack)
            print("✓", fn, len(pack) // 1024, "KB")
            if a.host and a.key:
                st, tx = put(a.host, a.key, fn, pack.encode("utf8"), timeout=240); print("  upload", st, tx)
                if tx != "accepted": raise SystemExit(1)
                ok += 1
            else: ok += 1
        b.close()
    sys.exit(0 if (ok == len(a.pars.split(",")) if staged else bool(ok)) else 1)
main()
