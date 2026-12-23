"""Build a validated world-data package from one Actions batch and a pinned prior bundle.

This module does not use GitHub or any network, start a publisher, or modify
either input. The chosen fields always come from a single run per model.
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pack_global_products import package
from stage_world_carryover import stage, validated
from world_batch_selection import MODELS, select_world_batches


class NoFreshCycle(ValueError):
    """No bundle can replace the committed model data safely."""

def rehearse(downloaded, previous, output, run_number, *, require_all=False, attempt=None):
    if output.exists():
        raise FileExistsError('output must be a new local directory')
    batch = str(run_number) if attempt is None else f'{run_number}-{attempt}'
    permitted = {f'world-{model}-{batch}': model for model in MODELS}
    dirs = list(downloaded.iterdir())
    if not dirs:
        if require_all:
            raise ValueError('no artifacts downloaded from a successful matrix')
        raise NoFreshCycle('no successful matrix artifacts in this batch')
    if any(not p.is_dir() or p.is_symlink() or p.name not in permitted for p in dirs):
        raise ValueError('unexpected artifact in matrix batch')
    if require_all and {p.name for p in dirs} != set(permitted):
        raise ValueError('one or more successful matrix artifacts are missing')
    for p in dirs:
        info = json.loads((p/'manifest.json').read_text(encoding='utf8'))
        if not isinstance(info, dict) or info.get('model') != permitted[p.name]:
            raise ValueError(f'{p.name}: artifact and manifest models do not match')
    with TemporaryDirectory(dir=output.parent, prefix='world-rehearsal-') as td:
        normalized = Path(td)/'fresh'
        fc = package(downloaded, normalized, require_all=False)
        pc = json.loads((previous/'catalog.json').read_text(encoding='utf8'))
        if (pc.get('schema') != 1 or pc.get('mock') is not False or pc.get('complete') is not True
                or set(pc.get('models', {})) != set(MODELS)):
            raise ValueError('previous catalog is not a complete committed world bundle')
        # Verify both sets before choosing; no success can mask a corrupt fallback.
        fresh = {m: pair[0] for m, pair in validated(normalized, fc['models']).items()}
        retained = {m: pair[0] for m, pair in validated(previous, pc['models']).items()}
        plan = select_world_batches(fresh, retained)
        if not any(origin == 'fresh' for origin in plan.values()):
            raise NoFreshCycle('nothing newer with at least the same parameter coverage')
        return stage(normalized, fresh, previous, retained, output)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--artifacts',required=True,type=Path)
    ap.add_argument('--previous',required=True,type=Path)
    ap.add_argument('--output',required=True,type=Path)
    ap.add_argument('--run-number',required=True,type=int)
    ap.add_argument('--attempt',type=int,required=True)
    ap.add_argument('--require-all',action='store_true',
                    help='Every matrix job succeeded, so all five artifacts must be present')
    a = ap.parse_args()
    try:
        out = rehearse(a.artifacts,a.previous,a.output,a.run_number,require_all=a.require_all,attempt=a.attempt)
    except NoFreshCycle as e:
        print(f'World data unchanged: {e}')
        return 3
    print(json.dumps({'package_verified':True,'retained':out['retained_models'],
                      'published':False},ensure_ascii=False))
    return 0

if __name__=='__main__':
    raise SystemExit(main())
