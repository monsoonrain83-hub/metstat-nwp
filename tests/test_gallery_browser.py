"""Browser regression checks for the public forecast viewer, without model data."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6VAAAAABJRU5ErkJggg=='
KINDS = ['c','mean','skill'] + [f'm{i}' for i in range(1,11)]
PRODUCTS, IMAGES = {}, {}
for lang in ('fa','en'):
    PRODUCTS[lang] = {}
    for par in ('prcp','tmean'):
        rows = PRODUCTS[lang][par] = []
        for i in range(5):
            row = dict(label=f'Month {i}', t=1000+i,
                       validUntil=f'2099-{i+1:02d}-01T00:00:00Z', maps={})
            for kind in KINDS:
                name = f'g_{len(IMAGES)+1:032x}'
                IMAGES[name] = dict(lang=lang, par=par, t=row['t'], kind=kind)
                row['maps'][kind] = name
            rows.append(row)
CATALOG = dict(version=1, image_contract=1, issued='2026-11-19T00:00:00Z',
               built='2026-11-19T03:00:00Z', run=[2026,11], products=PRODUCTS)

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv('CHROME_BIN') or None)
    page = browser.new_page()
    requests = []
    fail = {'catalog': False, 'image': False, 'mismatch': False}
    def serve(route):
        url = route.request.url
        requests.append(url)
        if url.endswith('/test'):
            route.fulfill(body='<div id="host"></div>',content_type='text/html')
        elif url.endswith('gallery_latest.json'):
            route.fulfill(status=503 if fail['catalog'] else 200, json=CATALOG)
        elif '/g_' in url:
            data = {'png':PNG, **IMAGES[Path(url).stem]}
            if fail['mismatch']: data['kind']='m10'
            route.fulfill(status=503 if fail['image'] else 200, json=data)
        else:
            raise AssertionError('Unexpected request '+url)
    page.route('http://gallery.test/**', serve)
    page.goto('http://gallery.test/test')
    page.add_script_tag(content="let LANG='en'; const SF={o:{par:'prcp'}}; function sfSave(){}; let advancedCalls=0; function openSF(flag){if(flag===true)advancedCalls++;}")
    page.add_script_tag(path=str(ROOT/'host/assets/sfc_gallery.js'))
    # A generated browser PNG avoids decoder differences in fixture images.
    PNG = page.evaluate("()=>{const c=document.createElement('canvas');c.width=c.height=8;c.getContext('2d').fillRect(0,0,8,8);return c.toDataURL()}")
    page.evaluate("sfOpenPublished(document.getElementById('host'))")
    assert page.locator('img').is_visible()
    assert len([u for u in requests if '/g_' in u]) == 1
    page.locator('select').nth(1).select_option('1001')
    page.wait_for_function("document.querySelector('img').alt.startsWith('Month 1')")
    page.locator('select').nth(0).select_option('tmean')
    page.wait_for_function("document.querySelector('a').download.includes('tmean_1001')")
    assert page.locator('select').nth(1).input_value() == '1001'
    page.get_by_role('button',name='Custom scenarios, provinces and map tools',exact=True).click()
    assert page.evaluate('advancedCalls') == 1
    fail['catalog'] = True
    page.evaluate("sfOpenPublished(document.getElementById('host'))")
    assert not page.locator('img').is_visible()
    assert page.get_by_role('button',name='Retry',exact=True).is_visible()
    fail['catalog'] = False
    fail['image'] = True
    page.get_by_role('button',name='Retry',exact=True).click()
    page.wait_for_function("document.querySelector('[role=status]').textContent.includes('download failed')")
    fail['image'] = False
    page.get_by_role('button',name='Retry',exact=True).click()
    page.wait_for_function("!document.querySelector('img').hidden")
    fail['mismatch'] = True
    page.evaluate("sfOpenPublished(document.getElementById('host'))")
    assert not page.locator('img').is_visible()
    page.wait_for_function("document.querySelector('[role=status]').textContent.includes('download failed')", timeout=5000)
    fail['mismatch'] = False
    current = PRODUCTS['en']['prcp'][0]['maps']
    original = current['mean']
    current['mean'] = current['c']
    before = len(requests)
    page.evaluate("sfOpenPublished(document.getElementById('host'))")
    assert not page.locator('img').is_visible()
    page.wait_for_function("document.querySelector('[role=status]').textContent.includes('currently unavailable')", timeout=5000)
    assert not any('/g_' in u for u in requests[before:])
    current['mean'] = original
    for groups in PRODUCTS.values():
        for rows in groups.values():
            for i,row in enumerate(rows): row['validUntil']=f'2000-{i+1:02d}-01T00:00:00Z'
    page.evaluate("sfOpenPublished(document.getElementById('host'))")
    page.wait_for_function("document.querySelector('[role=status]').textContent.includes('expired')", timeout=5000)
    assert not page.locator('img').is_visible()
    browser.close()
print('PASS initial rendering, month/parameter selection, saved month, advanced entry, catalog failure, image retry, wrong-map metadata, duplicate catalog and expiry')
