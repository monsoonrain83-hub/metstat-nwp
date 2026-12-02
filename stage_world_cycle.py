"""Bounded AIFS multi-lead staging, explicitly invoked; never uploads.

A run rollover or changed interval evidence fails the aggregate. Individual
archives remain inspectable, but no cycle manifest is produced on failure.
"""
import argparse
import json
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZIP_STORED
from world_cycle_audit import audit, require


def stage_cycle(out, boundary, leads, acquire=None, render=None):
    require(1<=len(leads)<=8 and sorted(set(leads))==leads and all(type(h) is int and 0<h<=384 and h%6==0 for h in leads), 'choose 1..8 unique increasing six-hour leads')
    if acquire is None:
        from world_accumulation_stage import acquire
    if render is None:
        from render_global_stage import render_accumulations as render
    out.mkdir(parents=True,exist_ok=False)
    paths=[]
    identity=None
    for h in leads:
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            root=Path(tmp)
            stage=root/'stage'; rendered=root/'rendered'
            meta=acquire('aifs',stage,boundary,lead=h)
            current=(meta['model'],meta['domain'],meta['init_utc'],meta['source_metadata_sha256'])
            if identity is None:
                identity=current
            require(current==identity,'source cycle changed; no aggregate emitted')
            render(stage,rendered)
            path=out/f'f{h:03d}.zip'
            with ZipFile(path,'x',compression=ZIP_STORED) as z:
                for directory in (stage,rendered):
                    for file in sorted(directory.iterdir()):
                        require(file.is_file() and not file.is_symlink(),'unexpected staging entry')
                        z.write(file,file.relative_to(root))
            paths.append(path)
            audit(paths)
    result=audit(paths)
    require(result['leads']==leads,'incomplete cycle')
    (out/'cycle-audit.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--boundary',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--leads',nargs='+',type=int,default=[6,12,18,24])
    a=p.parse_args()
    print(json.dumps(stage_cycle(a.out,a.boundary,a.leads),indent=2,allow_nan=False))
