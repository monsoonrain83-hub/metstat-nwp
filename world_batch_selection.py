"""Select complete world model batches from verified inputs only.

The caller must verify both candidate and retained manifest/rasters, and must
copy the selected per-model bundle as a whole. This module neither publishes
nor downloads. Stale bundles retain their genuine init and valid timestamps.
"""
from datetime import datetime, timezone

MODELS = ("ecmwf", "gem", "gfs", "icon", "ukmo")
PRODUCTS = {"t2m", "z500", "mslp"}


def _utc(text, model):
    try:
        if not isinstance(text, str) or not text.endswith("Z"):
            raise ValueError
        stamp = datetime.fromisoformat(text[:-1] + "+00:00")
        if stamp.second or stamp.microsecond:
            raise ValueError
        return stamp.astimezone(timezone.utc)
    except ValueError:
        raise ValueError(f"{model}: invalid forecast timestamp") from None


def _inspect(model, record):
    if not isinstance(record, dict) or record.get("model") != model:
        raise ValueError(f"{model}: manifest belongs to another model")
    init = record.get("init_utc")
    valid = record.get("valid_utc")
    start, end = _utc(init, model), _utc(valid, model)
    lead = (end - start).total_seconds() / 3600
    if not 0 <= lead <= 384 or lead != int(lead):
        raise ValueError(f"{model}: invalid forecast lead")
    fields = record.get("fields")
    if not isinstance(fields, dict) or not fields or not set(fields) <= PRODUCTS:
        raise ValueError(f"{model}: invalid parameter set")
    for field in fields.values():
        if (not isinstance(field, dict) or field.get("logical_model") != model or
                field.get("init_utc") != init or field.get("valid_utc") != valid):
            raise ValueError(f"{model}: mixed cycle or model in one batch")
    return start, set(fields)


def select_world_batches(verified_fresh, verified_previous):
    """Return model -> origin, never accepting an older or narrower replacement."""
    if (set(verified_fresh) | set(verified_previous)) - set(MODELS):
        raise ValueError("unknown world model")
    selection = {}
    for model in MODELS:
        previous = _inspect(model, verified_previous[model]) if model in verified_previous else None
        fresh = _inspect(model, verified_fresh[model]) if model in verified_fresh else None
        if fresh is not None and (
            previous is None or (fresh[0] > previous[0] and previous[1] <= fresh[1])
        ):
            selection[model] = "fresh"
        elif previous is not None:
            selection[model] = "retained"
        else:
            raise ValueError(f"{model}: no verified model batch")
    return selection
