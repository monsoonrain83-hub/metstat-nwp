"""Render the public five-month Iran forecast with the production map renderer."""
import sys
import hashlib
import base64
import struct
import json
import os
import urllib.request
from pathlib import Path
from datetime import datetime, timezone
from sfc_upload import put
from sfc_stage import read_inputs, require_offline
from playwright.sync_api import sync_playwright

SITE = os.getenv('SITE_URL', 'https://wtafkik.ir')
BASE = SITE + '/online/data/sfc/'
KINDS = ['c', 'mean', 'skill'] + [f'm{i}' for i in range(1, 11)]
RENDER_FRAME = """async ([ti,kind])=>{
    // Site's renderer reads SF.view. SF.views.auto holds the saved auto view.
    SF.view=SF.views.auto={mode:'auto',ti,kind}; SF.cards.clear();
    const box=document.getElementById('sfMapBox'); box.replaceChildren();
    await sfShowMap();
    const image=box.querySelector('.caImgWrap img');
    if(!image) throw new Error('No rendered seasonal map');
    return image.src;
}"""

def stage_rendered_tile(tiles, name, data, *, lang, par, month, kind):
    if name in tiles:
        raise ValueError(f'Duplicate rendered map: {lang} {par} month {month} {kind}')
    tiles[name] = data


def read(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'Cache-Control':'no-cache'}), timeout=120) as response:
        return response.read()


def publish(name, data):
    target = os.getenv('MX_HOST')
    if not target:
        out = Path('gallery_out')
        out.mkdir(exist_ok=True)
        (out / name).write_bytes(data)
        return
    status, receipt = put(target, os.environ['MX_KEY'], name, data)
    if receipt != 'accepted':
        raise RuntimeError(f'Map upload failed: {status} {receipt}')


def main():
    smoke = '--smoke' in sys.argv
    if smoke and os.getenv('MX_HOST'):
        raise ValueError('Smoke tests cannot publish to the host')
    kinds = ['c', 'mean', 'skill', 'm1', 'm10'] if smoke else KINDS
    stage_dir = os.getenv('SFC_STAGE_DIR')
    require_offline(stage_dir, os.getenv('MX_HOST'))
    if stage_dir:
        index_data, era_data = read_inputs(stage_dir)
    else:
        index_data = read(BASE + 'sfc_idx.json')
        era_data = read(BASE + 'era5_iran.json')
    inputs = json.loads(index_data)
    source_hash = hashlib.sha256(index_data + era_data).hexdigest()
    issued = inputs['issued']
    if not inputs.get('fc', {}).get('z') or inputs['fc'].get('mock'):
        raise ValueError('Missing SEAS forecast')
    catalog = {'version': 0 if smoke else 1, 'source_sha256': source_hash, 'built': datetime.now(timezone.utc).isoformat(), 'issued': issued, 'run': inputs['fc']['start'], 'products': {}}
    pack_dir = os.getenv('SFC_PACK_DIR')
    if stage_dir and not pack_dir:
        raise ValueError('Staging requires the explicitly pinned local forecast caches')
    packs = {}
    for p in ('prcp', 'tmean'):
        filename = f'sfc_result_{p}.json'
        raw = (Path(pack_dir) / filename).read_bytes() if pack_dir else read(BASE + filename)
        packs[p] = json.loads(raw)
    for par, pack in packs.items():
        if pack['issued'].replace('.000Z','Z') != issued.replace('.000Z','Z') or pack['par'] != par or len(pack['T']) != 5:
            raise ValueError('Incomplete or mismatched product ' + par)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('CHROME_BIN') or None)
        for lang in ('fa','en'):
            products = catalog['products'][lang] = {}
            page = browser.new_page(viewport={'width':1200,'height':900})
            page.set_default_timeout(900000)
            page.route('**/version.json*', lambda route: route.abort())
            page.route('**/online/data/sfc/sfc_idx.json*', lambda route: route.fulfill(body=index_data, content_type='application/json'))
            page.route('**/online/data/sfc/era5_iran.json*', lambda route: route.fulfill(body=era_data, content_type='application/json'))
            page.add_init_script("localStorage.setItem('mmap.lang',JSON.stringify('" + lang + "'))")
            page.goto(SITE + '/index.html',wait_until='domcontentloaded',timeout=120000)
            page.wait_for_function("typeof sfShowMap === 'function'")
            page.evaluate("""async () => {
              await sfLoad();
              const box=document.createElement('div');
              box.id='sfMapBox'; document.body.append(box);
              // Export the unchanged canvas without installing interactive resize handlers.
              // Each normal card retains its canvas through a window listener.
              window.caCard=(title,canvas,note,host)=>{
                const card=document.createElement('article'), wrap=document.createElement('div');
                wrap.className='caImgWrap';
                const image=new Image(); image.src=canvas.toDataURL('image/png');
                wrap.append(image);card.append(wrap);host.prepend(card);return card;
              };
            }""")
            for par, pack in packs.items():
                rows = products[par] = []
                page.evaluate("""p=>{SF.o.par=p.par; SF.o.reg=''; SF.upd=new Date(p.built);
                  SF.out.auto=p; SF.cards.clear();}""",pack)
                for idx in range(1 if smoke else 5):
                    row = page.evaluate('''i => {const t=SF.out.auto.T[i].t; return {t,label:sfMonLab(t),validUntil:new Date(sfGDate(t).getTime()+15*864e5).toISOString(),maps:{}}}''',idx)
                    tiles = {}
                    for kind in kinds:
                        print('Rendering',lang,par,idx+1,kind,flush=True)
                        png = page.evaluate(RENDER_FRAME, [idx, kind])
                        if not png.startswith('data:image/png;base64,iVBOR'):
                            raise ValueError('Invalid rendered PNG')
                        raw_png = base64.b64decode(png.split(',',1)[1], validate=True)
                        width, height = struct.unpack('>II',raw_png[16:24])
                        if min(width,height) < 1000:
                            raise ValueError('Unexpected map dimensions')
                        data = json.dumps({'png':png}).encode()
                        name = 'g_' + hashlib.sha256(data).hexdigest()[:32]
                        stage_rendered_tile(tiles, name, data, lang=lang, par=par, month=idx+1, kind=kind)
                        row['maps'][kind] = name
                    for name, data in tiles.items():
                        publish(name + '.json', data)
                    rows.append(row)
                    print(lang, par, idx + 1, 'rendered', flush=True)
            page.close()
        browser.close()
    check_idx, check_era = read_inputs(stage_dir) if stage_dir else (read(BASE + 'sfc_idx.json'), read(BASE + 'era5_iran.json'))
    if hashlib.sha256(check_idx + check_era).hexdigest() != source_hash:
        raise RuntimeError('Inputs changed during rendering')
    publish('gallery_preview.json' if smoke else 'gallery_latest.json',json.dumps(catalog,ensure_ascii=False).encode())


if __name__ == '__main__':
    main()
