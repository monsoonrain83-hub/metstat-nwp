"""Download a bounded NOAA STAR window for local QA. No forecast or upload actions."""
import argparse
from datetime import datetime,timezone,timedelta
from html.parser import HTMLParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError,URLError
from urllib.request import Request,build_opener,HTTPRedirectHandler

from check_star_sequence import decision
from star_observations import FILE,render,stamp

BASE='https://www.star.nesdis.noaa.gov/pub/smcd/emb/bobk/Enterprise_Global/'

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files=[]

    def handle_starttag(self,tag,attrs):
        link=dict(attrs).get('href')
        if tag=='a' and isinstance(link,str) and FILE.fullmatch(link):
            self.files.append(link)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,*args):
        return None

def pick_files(page,as_of,limit=8):
    links=Links()
    links.feed(page)
    by_time={}
    for name in links.files:
        t=stamp(name)
        if as_of-timedelta(hours=6)<=t<=as_of:
            # The creation timestamp is the final component of the name.
            prev=by_time.get(t)
            if prev is None or name.rsplit('_c',1)[1]>prev.rsplit('_c',1)[1]:
                by_time[t]=name
    return [by_time[t] for t in sorted(by_time)[-limit:]]

def transport(name,cap):
    if name!='?C=N;O=D' and not FILE.fullmatch(name):
        raise ValueError('not an approved NOAA STAR filename')
    req=Request(BASE+name,headers={'User-Agent':'MetStat-STAR-review','Cache-Control':'no-cache'})
    with build_opener(NoRedirect()).open(req,timeout=22) as response:
        buf=response.read(cap+1)
    if len(buf)>cap:
        raise ValueError('NOAA response exceeded the size cap')
    return buf

def stage(out,now,get=transport,limit=8):
    if not 1<=limit<=12:
        raise ValueError('limit must be between 1 and 12')
    page=get('?C=N;O=D',600000).decode('utf-8')
    selected=pick_files(page,now,limit)
    if not selected:
        raise ValueError('No NOAA observations in the last six hours')
    failures=[]
    with TemporaryDirectory() as tmp:
        paths=[]
        for name in selected:
            try:
                raw=get(name,9_000_000)
                if not raw.startswith(b'\x89HDF\r\n\x1a\n'):
                    raise ValueError('not a NetCDF-4 object')
                p=Path(tmp)/name
                p.write_bytes(raw)
                paths.append(p)
            except (HTTPError,URLError,TimeoutError,ValueError) as exc:
                failures.append(dict(observation=stamp(name).isoformat(),reason=type(exc).__name__))
        note=render(paths,out)
    note['rejected']+=failures
    note['forecast_gate']=decision(note['observations']+note['rejected'],now)
    (out/'qa_receipt.json').write_text(json.dumps(note,indent=2))
    return note

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--out',type=Path,required=True)
    cli.add_argument('--limit',type=int,default=8)
    args=cli.parse_args()
    print(json.dumps(stage(args.out,datetime.now(timezone.utc),limit=args.limit),indent=2))
