"""Verify the live PHP palette encoding before building a reviewed release.
Only local fixture files and PHP CLI are used. This code does not publish.
"""
import hashlib
import json
import subprocess

PROFILES = (-1, 17)
PROBES = ('pr_h24', 'temp')
PHP = r'''
$src=json_decode(stream_get_contents(STDIN),true,32,JSON_THROW_ON_ERROR);
$out=[];
foreach($src as $name=>$scale) {
    $out[$name]=json_encode($scale,JSON_UNESCAPED_SLASHES|JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
}
echo json_encode($out,JSON_THROW_ON_ERROR);
'''

def object_parts(text):
    """Raw JSON values at one object level, without matching nested names."""
    decoder = json.JSONDecoder()
    skip = lambda i: next((j for j in range(i, len(text)) if not text[j].isspace()), len(text))
    i = skip(0)
    if i >= len(text) or text[i] != '{':
        raise ValueError('expected a JSON object')
    i = skip(i + 1)
    values = {}
    if i < len(text) and text[i] == '}':
        if skip(i + 1) != len(text):
            raise ValueError('extra bytes after object')
        return values
    while True:
        name, i = decoder.raw_decode(text, i)
        i = skip(i)
        if not isinstance(name, str) or name in values or i >= len(text) or text[i] != ':':
            raise ValueError('invalid or duplicate object key')
        i = skip(i + 1)
        _value, end = decoder.raw_decode(text, i)
        values[name] = text[i:end]
        i = skip(end)
        if i >= len(text):
            raise ValueError('truncated object')
        if text[i] == '}':
            if skip(i + 1) != len(text):
                raise ValueError('extra bytes after object')
            return values
        if text[i] != ',':
            raise ValueError('missing object separator')
        i = skip(i + 1)

def encode_scales(scales, precision, php='php'):
    if precision not in PROFILES:
        raise ValueError('unsupported reviewed uploader profile')
    payload = json.dumps(scales, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    proc = subprocess.run(
        [php, '-n', '-d', f'serialize_precision={precision}', '-r', PHP],
        input=payload, capture_output=True, check=True, timeout=8,
    )
    return json.loads(proc.stdout)

def reviewed_digests(catalog_bytes, rendered_scales, php='php'):
    """Returns confirmed PHP profile and digests; never infer from CSS or switch colors."""
    if len(catalog_bytes) > 35_000_000:
        raise ValueError('public catalog exceeds reviewed bound')
    parts = object_parts(object_parts(catalog_bytes.decode('utf-8'))['scales'])
    use = set(PROBES) | set(rendered_scales)
    picked = {key: json.loads(parts[key]) for key in sorted(use)}
    for key, expected in rendered_scales.items():
        if picked[key] != expected:
            raise ValueError(f'rendered scale disagrees with public catalog: {key}')
    outcomes = {n: encode_scales(picked, n, php=php) for n in PROFILES}
    matched = [n for n,out in outcomes.items() if all(out[k] == parts[k] for k in PROBES)]
    if len(matched) != 1:
        raise ValueError('production palette profile missing, ambiguous, or unrecognized')
    precision = matched[0]
    out = outcomes[precision]
    if not all(out[k] == parts[k] for k in rendered_scales):
        raise ValueError('a selected palette does not match the confirmed profile')
    return precision, {k: hashlib.sha256(out[k].encode()).hexdigest() for k in rendered_scales}
