"""Local-only filesystem adapter used to exercise the release protocol."""
import fcntl
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from seasonal_versioned_pack import INDEX, NAME


class LocalStageStore:
    """Not a host adapter. All state stays under the isolated staging root."""
    def __init__(self, path):
        self.root=Path(path)
        self.root.mkdir(parents=True,exist_ok=True)

    def location(self,name):
        if not NAME.fullmatch(name):
            raise ValueError('Not a seasonal object name')
        return self.root/name

    def read(self,name):
        try:return self.location(name).read_bytes()
        except FileNotFoundError:return None

    def durable_spool(self,raw):
        with NamedTemporaryFile(dir=self.root,prefix='.next-',delete=False) as f:
            path=Path(f.name)
            try:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            except BaseException:
                path.unlink(missing_ok=True)
                raise
            return path

    def write_immutable(self,name,raw):
        if name==INDEX:raise ValueError('Pointer requires compare_and_swap')
        tmp=self.durable_spool(raw)
        try:os.link(tmp,self.location(name))
        except FileExistsError:
            if self.read(name)!=raw:raise
        finally:tmp.unlink(missing_ok=True)

    def compare_and_swap(self,name,previous,new):
        if name!=INDEX:raise ValueError('Wrong pointer target')
        with (self.root/'.pair.lock').open('ab') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if self.read(name)!=previous:return False
            tmp=self.durable_spool(new)
            try:os.replace(tmp,self.location(name))
            finally:tmp.unlink(missing_ok=True)
            return True
