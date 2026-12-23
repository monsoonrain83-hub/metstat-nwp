"""Host-only operating helpers for the official NOAA observations, kept outside webroot."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import fcntl,os,re,tempfile,zipfile
import numpy as np

FILE_KEY=re.compile(r"BLEND/RainRate-Blend-INST/\d{4}/\d\d/\d\d/\d\d/RRQPE-INST-GLB-5_v1r1_blend_s\d{15}_e\d{15}_c\d{15}\.nc\Z")
CROP=(2500,2750)
MAX_DOWNLOAD=12_000_000
MAX_ARCHIVE=32_000_000

class OversizeNoaaFile(ValueError):
    pass

def private_directory(p):
    p=Path(p)
    if p.is_symlink():
        raise ValueError("state directory must not be a symlink")
    if 'public_html' in p.resolve().parts or 'www' in p.resolve().parts:
        raise ValueError("state cannot be inside a webroot")
    p.mkdir(mode=0o700,parents=True,exist_ok=True)
    s=p.stat()
    if not p.is_dir() or s.st_uid!=os.getuid() or s.st_mode&0o077:
        raise ValueError("own private directory with mode 0700 is required")
    return p

@contextmanager
def single_writer(directory):
    p=private_directory(directory)
    fd=os.open(p/'rrqpe.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)

class Crops:
    """Only previously decoded observations are cached; each creation key is immutable."""
    def __init__(self,directory,max_entries=30,max_bytes=160_000_000):
        self.path=private_directory(directory)
        if max_entries<1 or max_bytes<1: raise ValueError("positive cache limit required")
        self.max_entries=max_entries
        self.max_bytes=max_bytes
        self.hits=self.downloads=self.bytes=0
    def _path(self,key):
        if not FILE_KEY.fullmatch(key):raise ValueError("not an official instantaneous GLB-5 key")
        return self.path/(sha256(key.encode()).hexdigest()+'.npz')
    def _reuse(self,p,coverage):
        if p.is_symlink() or not p.is_file() or p.stat().st_size>MAX_ARCHIVE: return None
        try:
            with zipfile.ZipFile(p) as z:
                info=z.infolist()
                if len(info)!=1 or info[0].filename!='values.npy' or info[0].file_size>CROP[0]*CROP[1]*4+1024: return None
            with np.load(p,allow_pickle=False) as data:
                a=data['values']
            if a.shape==CROP and a.dtype==np.dtype('float32') and coverage(a):
                os.utime(p,None);return a
        except (OSError,ValueError,KeyError,EOFError,zipfile.BadZipFile): pass
        return None
    def get(self,key,fetch,decode,coverage):
        p=self._path(key)
        a=self._reuse(p,coverage)
        if a is not None:
            self.hits+=1
            return a
        self.downloads+=1
        with tempfile.TemporaryDirectory(dir=self.path,prefix='work-') as tmp:
            path=Path(tmp)/key.rsplit('/',1)[-1]
            raw=fetch(key)
            if isinstance(raw,bytes) and len(raw)>MAX_DOWNLOAD: raise OversizeNoaaFile('NOAA file exceeds byte cap')
            if not isinstance(raw,bytes) or not raw.startswith(b'\x89HDF\r\n\x1a\n'):
                raise ValueError("bad or oversized NOAA file")
            self.bytes+=len(raw)
            path.write_bytes(raw)
            a=decode(path)
            if a.shape!=CROP or a.dtype!=np.dtype('float32') or not coverage(a):
                raise ValueError("official frame has incomplete regional coverage")
            saved=Path(tmp)/'verified.npz'
            np.savez_compressed(saved,values=a)
            if saved.stat().st_size<=min(MAX_ARCHIVE,self.max_bytes):
                os.chmod(saved,0o600)
                os.replace(saved,p)
            self.trim()
        return a
    def trim(self):
        paths=[p for p in self.path.iterdir() if re.fullmatch(r'[0-9a-f]{64}\.npz',p.name) and p.is_file() and not p.is_symlink()]
        ordered=sorted(((p.stat().st_mtime_ns,p.stat().st_size,p) for p in paths),reverse=True)
        total=0
        for i,(_,size,p) in enumerate(ordered):
            total+=size
            if i>=self.max_entries or total>self.max_bytes:p.unlink()
