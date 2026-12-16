"""Isolated client change: stable pointer for repeated World publication."""
import argparse
import hashlib
from pathlib import Path

OLD='6adb07569526fed8e68086928b9aefc93b34fb829496f58754c18c625c178c3d'

def patch(raw: bytes) -> bytes:
    """Change only World pointer, expected families, cadence caps and immutability."""
    if hashlib.sha256(raw).hexdigest()!=OLD:
        raise ValueError('live baseline moved; rebase required')
    s=raw.decode('utf-8')
    before='''    try{value=await get("manifest-gfs00-ec18-plus78-v1.json");}
    catch(e){
      if(active||ctrl.signal.aborted)return false;
      value=await get("manifest-gfs18-v1.json");
    }'''
    after='''    try{value=await get("manifest-live-v1.json");
      if(!value.next.ecmwf||!value.next.gfs)throw Error("missing operational world model");
    }
    catch(e){
      if(active||ctrl.signal.aborted)return false;
      value=await get("manifest-gfs00-ec18-plus78-v1.json");
    }'''
    def once(a: str, b: str) -> None:
        nonlocal s
        if s.count(a)!=1:
            raise ValueError('ambiguous patch anchor')
        s=s.replace(a,b)
    once(before,after)
    once('return !extendsSeries(before,after) ||','return !extendsSeries(before,after,true) ||')
    once('s<0||s>360||s%6','s<0||s>(m==="gfs"?384:[6,18].includes(new Date(t).getUTCHours())?144:360)||s%6')
    return s.encode('utf-8')

def main() -> None:
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('live',type=Path)
    cli.add_argument('output',type=Path)
    args=cli.parse_args()
    b=patch(args.live.read_bytes())
    digest=hashlib.sha256(b).hexdigest()
    args.output.write_bytes(b)
    print(digest)
if __name__=='__main__': main()
