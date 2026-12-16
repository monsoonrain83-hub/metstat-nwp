"""Build the isolated World dispatcher adapter from the exact active host source."""
import argparse,hashlib
from pathlib import Path

def prepared(source: bytes, expected: str) -> bytes:
    if hashlib.sha256(source).hexdigest()!=expected:
        raise ValueError('uploader baseline mismatch')
    s=source.decode('utf8')
    action="$a=$_GET['a']??'';"
    auth="if (!is_string($KEY)||$KEY===''||$KEY==='CHANGE-ME'||!is_string($given)||!hash_equals($KEY,$given)) jout(['error'=>'forbidden'],403);"
    if 'world_writer.php' in s or s.count(action)!=1 or s.count(auth)!=1 or s.index(auth)<s.index(action):
        raise ValueError('uploader action/auth anchor moved')
    if 'HTTP_X_UPLOAD_KEY' not in s or '$worldRoute' not in s:
        raise ValueError('wrong live uploader variant')
    block="""
if (!$worldRoute && in_array($a, ['world_put', 'world_commit', 'world_revert'], true)) {
    if (isset($_GET['key']) || isset($_POST['key']) || !isset($_SERVER['HTTP_X_UPLOAD_KEY']))
        jout(['error'=>'World requires header authentication'],403);
    require_once $DIR.'/world_writer.php';
    ww_dispatch($a, $DATA, $C);
}
"""
    return s.replace(auth,auth+block,1).encode('utf8')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path);p.add_argument('output',type=Path);p.add_argument('--sha256',required=True)
    a=p.parse_args()
    a.output.write_bytes(prepared(a.input.read_bytes(),a.sha256))
