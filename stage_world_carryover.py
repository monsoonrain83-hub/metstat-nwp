"""Run offline on bundles, never inside the production Git tree.

Fresh and retained directories are separate, package-shaped data approved for
this stage. This module neither triggers Actions nor writes the site.
"""
from pathlib import Path
import json
from io import BytesIO
from PIL import Image
from tempfile import TemporaryDirectory
from pack_global_products import EXPECTED_UNITS, MODEL_LICENSE, verify_manifest_field
from world_batch_selection import MODELS, select_world_batches

VALID_BOUNDS = [-180., -90., 180., 90.]
PROJECTION = "EPSG:4326 equirectangular"

def validated(base, catalog):
    result = {}
    if not isinstance(catalog, dict) or (set(catalog) - set(MODELS)):
        raise ValueError("unknown model in world catalog")
    for model, man in catalog.items():
        if (not isinstance(man, dict) or man.get("model") != model or man.get("schema") != 2
                or man.get("full_globe") is not True or man.get("mock") is not False
                or man.get("bbox_wgs84") != VALID_BOUNDS or man.get("projection") != PROJECTION
                or man.get("source_license") != MODEL_LICENSE[model]):
            raise ValueError(f"{model}: invalid full-globe model metadata")
        fields=man.get("fields")
        if not isinstance(fields, dict) or not fields or not set(fields) <= set(EXPECTED_UNITS):
            raise ValueError(f"{model}: invalid fields")
        assets={}
        for param, field in fields.items():
            blob,_ = verify_manifest_field(model, param, field, man, base / model, packed=True)
            dims = (field['width'], field['height'])
            if dims[0] * dims[1] > 20_000_000:
                raise ValueError(f'{model}/{param}: raster too large for a bounded rehearsal')
            try:
                with Image.open(BytesIO(blob), formats=['WEBP']) as image:
                    if image.size != dims:
                        raise ValueError(f'{model}/{param}: raster dimensions differ from metadata')
                    if getattr(image, 'is_animated', False):
                        raise ValueError(f'{model}/{param}: expected one static forecast image')
                    image.load()
            except OSError as exc:
                raise ValueError(f'{model}/{param}: raster cannot be decoded') from exc
            assets[param] = blob
        result[model]=(man,assets)
    return result

def stage(fresh, fresh_meta, previous, previous_meta, destination):
    if destination.exists():
        raise FileExistsError("choose an unused local staging directory")
    sources = {"fresh": validated(fresh, fresh_meta), "retained": validated(previous, previous_meta)}
    plans = select_world_batches(*({k:v[0] for k,v in sources[origin].items()} for origin in ("fresh","retained")))
    selected = {m: sources[origin][m] for m,origin in plans.items()}
    published = {"schema":1,
        "source":"real model fields through Open-Meteo data_spatial / respective NWP center",
        "license":"Mixed model-specific licences; see models.source_license","world_bounds":VALID_BOUNDS,
        "image_base":"world/","models":{m:v[0] for m,v in selected.items()},
        "retained_models":[m for m,origin in plans.items() if origin=="retained"],
        "complete":True,"mock":False}
    # Write only to a newly created staging bundle after all five models verify.
    # This tests a staging operation; enabling it in GitHub needs separate review.
    with TemporaryDirectory(dir=destination.parent, prefix="world-verified-") as tmp:
        build=Path(tmp)/"ready"; build.mkdir()
        for m,(meta,assets) in selected.items():
            d=build/m; d.mkdir()
            for param,b in assets.items():
                (d/(param+".webp")).write_bytes(b)
            (d/"manifest.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf8")
        (build/"catalog.json").write_text(json.dumps(published,ensure_ascii=False,indent=2),encoding="utf8")
        build.rename(destination)
    return published
