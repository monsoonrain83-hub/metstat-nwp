"""Render the public five-month Iran forecast with the production map renderer."""
import sys
import hashlib
import json
import os
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from seasonal_upload import upload
from seasonal_gallery_pack import (GALLERY_KINDS, LANGUAGES, PARAMETERS,
                                   validate_pack, validate_gallery, validate_rendered_images)
from playwright.sync_api import sync_playwright
from seasonal_gallery_checkpoint import GalleryCheckpoint, checked_image, fingerprint, HEX

SITE = os.getenv('SITE_URL', 'https://wtafkik.ir')
BASE = SITE + '/online/data/sfc/'
KINDS = GALLERY_KINDS
RENDER_VIEW = Path(__file__).with_name('seasonal_gallery_view.js').read_text(encoding='utf-8')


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
    upload(target, os.environ['MX_KEY'], name, data)


def commit_gallery(staged, catalog, verify_inputs, write, *, smoke=False):
    """Only switch the public pointer after complete preflight and every map write."""
    if smoke:
        names = {n for pars in catalog['products'].values()
                 for rows in pars.values() for row in rows for n in row['maps'].values()}
    else:
        names = validate_gallery(catalog, now=datetime.now(timezone.utc))
    if {p.name for p in staged.glob('g_*.json')} != {f'{n}.json' for n in names}:
        raise ValueError('Staged seasonal map set disagrees with the catalog')
    for name in sorted(names):
        path = staged / f'{name}.json'
        if f'g_{hashlib.sha256(path.read_bytes()).hexdigest()[:32]}' != name:
            raise ValueError('Staged seasonal map does not match its content address')
    verify_inputs()
    for name in sorted(names):
        write(f'{name}.json', (staged / f'{name}.json').read_bytes())
    if not smoke:
        verify_inputs()
    pointer = 'gallery_preview.json' if smoke else 'gallery_latest.json'
    write(pointer, json.dumps(catalog, ensure_ascii=False).encode())

def capture(staged):

    smoke = '--smoke' in sys.argv
    checkpoint_dir = os.getenv('SFC_CHECKPOINT_DIR')
    profile = os.getenv('SFC_RENDER_PROFILE', '')
    if (smoke or checkpoint_dir) and (os.getenv('MX_HOST') or os.getenv('MX_KEY')):
        raise ValueError('Smoke and checkpoint runs must be staging-only')
    if checkpoint_dir and not HEX.fullmatch(profile):
        raise ValueError('Checkpoint requires a pinned asset profile')
    kinds = ['c', 'mean', 'skill', 'm1', 'm10'] if smoke else KINDS
    index_data = read(BASE + 'sfc_idx.json')
    era_data = read(BASE + 'era5_iran.json')
    inputs = json.loads(index_data)
    source_hash = hashlib.sha256(index_data + era_data).hexdigest()
    issued = inputs['issued']
    if not inputs.get('fc', {}).get('z') or inputs['fc'].get('mock'):
        raise ValueError('Missing SEAS forecast')
    catalog = {'version': 0 if smoke else 1, 'image_contract': 1, 'source_sha256': source_hash, 'built': datetime.now(timezone.utc).isoformat(), 'issued': issued, 'run': inputs['fc']['start'], 'products': {}}
    pack_dir = os.getenv('SFC_PACK_DIR')
    packs = {}
    pack_bytes = []
    for p in PARAMETERS:
        filename = f'sfc_result_{p}.json'
        raw = (Path(pack_dir) / filename).read_bytes() if pack_dir else read(BASE + filename)
        pack_bytes.append(raw)
        packs[p] = json.loads(raw)
        validate_pack(packs[p], p, issued)
    for par, pack in packs.items():
        if pack['issued'].replace('.000Z','Z') != issued.replace('.000Z','Z') or pack['par'] != par or len(pack['T']) != 5:
            raise ValueError('Incomplete or mismatched product ' + par)
    seen_images = set()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('CHROME_BIN') or None)
        checkpoint = GalleryCheckpoint(checkpoint_dir, fingerprint([
            b'sfc-gallery/checkpoint-v1;viewport=1200x900', profile.encode(), browser.version.encode(),
            index_data, era_data, *pack_bytes, RENDER_VIEW.encode(), Path(__file__).read_bytes()
        ])) if checkpoint_dir else None
        for lang in LANGUAGES:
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
              if (!document.getElementById('sfMapBox')) {
                const box=document.createElement('div');
                box.id='sfMapBox'; document.body.append(box);
              }
              // Export the unchanged canvas without installing interactive resize handlers.
              // Each normal card retains its canvas through a window listener.
              window.caCard=(title,canvas,note,host)=>{
                const card=document.createElement('article'), wrap=document.createElement('div');
                wrap.className='caImgWrap';
                const image=new Image(), png=canvas.toDataURL('image/png'); image.src=png;
                if (Array.isArray(window.__metstatGalleryProof)) window.__metstatGalleryProof.push({
                  ...SF.view, par:SF.o.par, lang:LANG, title:String(title), png
                });
                wrap.append(image);card.append(wrap);host.prepend(card);return card;
              };
            }""")
            for par, pack in packs.items():
                rows = products[par] = []
                page.evaluate("""p=>{SF.o.par=p.par; SF.o.reg=''; SF.upd=new Date(p.built);
                  SF.out.auto=p; SF.cards.clear();}""",pack)
                for idx in range(1 if smoke else 5):
                    row = page.evaluate('''i => {const t=SF.out.auto.T[i].t; return {t,label:sfMonLab(t),validUntil:new Date(sfGDate(t).getTime()+15*864e5).toISOString(),maps:{}}}''',idx)
                    for kind in kinds:
                        key = (lang,par,row['t'],kind)
                        png = checkpoint.load(*key) if checkpoint else None
                        if png is None:
                            print('Rendering',lang,par,idx+1,kind,flush=True)
                            png = page.evaluate(RENDER_VIEW, [idx,kind,row['t'],par,lang])
                            if checkpoint:
                                checkpoint.store(*key,png)
                        else:
                            print('Resumed',lang,par,idx+1,kind,flush=True)
                        image_digest = checked_image(png)
                        if image_digest in seen_images:
                            raise ValueError(f'Duplicate image across distinct views: {lang}/{par}/{idx}/{kind}')
                        seen_images.add(image_digest)
                        data = json.dumps({'png': png, 'lang': lang, 'par': par,
                                           't': row['t'], 'kind': kind}).encode()
                        name = 'g_' + hashlib.sha256(data).hexdigest()[:32]
                        (staged / (name + '.json')).write_bytes(data)
                        row['maps'][kind] = name
                    rows.append(row)
                    print(lang, par, idx + 1, 'rendered', flush=True)
                validate_rendered_images(rows, kinds, 1 if smoke else 5)
            page.close()
        browser.close()
    def verify_inputs():
        current = hashlib.sha256(read(BASE + 'sfc_idx.json') + read(BASE + 'era5_iran.json')).hexdigest()
        if current != source_hash:
            raise RuntimeError('Inputs changed; leaving the live gallery pointer unchanged')
    commit_gallery(staged, catalog, verify_inputs, publish, smoke=smoke)

def main():
    with TemporaryDirectory(prefix='sfc-gallery-') as spool:
        capture(Path(spool))


if __name__ == '__main__':
    main()
