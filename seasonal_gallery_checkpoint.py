"""Content-verified, staging-only checkpoints for long seasonal renders."""
import base64
import hashlib
import json
import os
import re
import struct
import tempfile
import zlib
from pathlib import Path

HEX = re.compile(r'[0-9a-f]{64}')
PREFIX = 'data:image/png;base64,'
MAX_PNG = 16 * 1024 * 1024
SIGNATURE = b'\x89PNG\r\n\x1a\n'

def fingerprint(parts):
    """Length-framed hash so moving bytes between inputs changes the identity."""
    h = hashlib.sha256()
    for part in parts:
        h.update(len(part).to_bytes(8, 'big'))
        h.update(part)
    return h.hexdigest()

def checked_image(png, *, min_size=1000):
    if not isinstance(png, str) or not png.startswith(PREFIX) or len(png) > 2 * MAX_PNG:
        raise ValueError('Invalid PNG data URL or size')
    content = base64.b64decode(png[len(PREFIX):], validate=True)
    if not content.startswith(SIGNATURE) or len(content) > MAX_PNG:
        raise ValueError('Invalid PNG signature or size')
    cur, width, height, saw_idat, saw_end = 8, 0, 0, False, False
    while cur + 12 <= len(content):
        n, kind = struct.unpack_from('>I4s', content, cur)
        end = cur + 8 + n
        if end + 4 > len(content):
            raise ValueError('PNG chunk is incomplete')
        if zlib.crc32(memoryview(content)[cur+4:end]) != struct.unpack_from('>I', content, end)[0]:
            raise ValueError('PNG chunk CRC is incorrect')
        if cur == 8:
            if kind != b'IHDR' or n != 13:
                raise ValueError('Invalid PNG dimensions chunk')
            width, height = struct.unpack_from('>II', content, cur+8)
        if kind == b'IDAT':
            saw_idat = True
        if kind == b'IEND':
            saw_end = n == 0 and end + 4 == len(content)
            break
        cur = end + 4
    if not saw_idat or not saw_end or not all(min_size <= z <= 8000 for z in (width,height)):
        raise ValueError('PNG is incomplete or has unexpected dimensions')
    return hashlib.sha256(content).hexdigest()

class GalleryCheckpoint:
    def __init__(self, directory, identity):
        if not isinstance(identity,str) or not HEX.fullmatch(identity):
            raise ValueError('Checkpoint requires a SHA-256 render identity')
        self.root = Path(directory) / identity
        self.identity = identity
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, lang, par, t, kind):
        if (lang not in ('fa','en') or par not in ('prcp','tmean') or
            type(t) is not int or not 0 <= t <= 10000 or
            not isinstance(kind,str) or not re.fullmatch(r'c|mean|skill|m(?:[1-9]|10)', kind)):
            raise ValueError('Invalid checkpoint product')
        return self.root / f'{lang}-{par}-{t}-{kind}.json'

    def load(self, lang, par, t, kind):
        path=self.path(lang,par,t,kind)
        try:
            if path.stat().st_size > 2 * MAX_PNG:
                return None
            record=json.loads(path.read_bytes())
            if (record['identity'] != self.identity or
                record['slot'] != [lang,par,t,kind] or
                checked_image(record['png']) != record['sha256']):
                return None
            return record['png']
        except (OSError,ValueError,TypeError,KeyError):
            return None

    def store(self, lang, par, t, kind, png):
        path=self.path(lang,par,t,kind)
        data={'identity':self.identity,'slot':[lang,par,t,kind], 'sha256':checked_image(png), 'png':png}
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=self.root, prefix='writing-', encoding='utf8', delete=False) as f:
                tmp=Path(f.name);json.dump(data,f,separators=(',',':'));f.flush();os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
