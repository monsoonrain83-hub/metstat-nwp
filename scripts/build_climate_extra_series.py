"""MetStat, compact official CPC climate series; only local output."""
import argparse, hashlib, json, math, re, sys, tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from lxml import html

ROOT=Path(__file__).resolve().parents[1]
CPC='https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso/roni/'
FTP='https://ftp.cpc.ncep.noaa.gov/wd52dg/data/indices/'
URLS={'roni.html':CPC,'probabilities.html':CPC+'probabilities/','eawr.tim':FTP+'eawr_index.tim','polar.tim':FTP+'poleur_index.tim'}
NAMES={'roni':('شاخص نسبی نینو (RONI v6)','Relative Oceanic Niño Index (RONI v6)','°C','1991–2020','roni.html'),
'eawr':('الگوی اطلس شرقی–غرب روسیه (EA/WR)','East Atlantic / West Russia (EA/WR)','','1981–2010','eawr.tim'),
'polar':('الگوی قطبی–اوراسیا','Polar / Eurasia','','1981–2010','polar.tim')}
SEASONS=('DJF','JFM','FMA','MAM','AMJ','MJJ','JJA','JAS','ASO','SON','OND','NDJ')
TEXT=lambda el:' '.join(el.text_content().split())
ROW=re.compile(r'^((?:19|20)\d\d)\s+(\d{1,2})\s+([-+]?\d+\.\d+)\s*$')
def monthkey(y,m):
    if y<1950 or not 1<=m<=12:raise ValueError('invalid period')
    return y*12+m-1
def period(i):
    return f'{i//12:04d}-{i%12+1:02d}'
def insert(doc,i,val):
    if i in doc:raise ValueError('duplicate period')
    if val is not None and (not math.isfinite(val) or abs(val)>15):raise ValueError('unphysical index')
    doc[i]=val
def dense(rows,now):
    if not rows or not any(v is not None for v in rows.values()):raise ValueError('missing series')
    if min(rows)!=monthkey(1950,1):raise ValueError('incorrect historical start')
    if max(rows)>monthkey(now.year,now.month):raise ValueError('future sample')
    last=max(k for k,v in rows.items() if v is not None)
    if last-min(rows)<12*50:raise ValueError('unexpected historical coverage')
    return {'kind':'monthly','t':[period(i) for i in range(min(rows),last+1)],'v':[rows.get(i) for i in range(min(rows),last+1)]}
def parse_roni(raw,now):
    doc=html.fromstring(raw)
    if not any('ERSSTv6' in TEXT(n) for n in doc.xpath('//h1|//h2|//h3')):raise ValueError('not RONI v6')
    table_list=doc.xpath('//*[@id="roni-v5-table2"]')
    if len(table_list)!=1:raise ValueError('unexpected RONI structure')
    rows={};validated_header=False
    for tr in table_list[0].xpath('.//tr'):
        cols=[TEXT(x) for x in tr.xpath('./th|./td')]
        if not cols:continue
        if cols[0].startswith('Year'):
            validated_header=tuple(c.split()[0] for c in cols[1:])==SEASONS
            if not validated_header:raise ValueError('unknown RONI column order')
        if not re.fullmatch(r'(?:19|20)\d\d',cols[0]):continue
        if not validated_header or not 2<=len(cols)<=13:raise ValueError('bad RONI year row')
        y=int(cols[0])
        for m,v in enumerate(cols[1:],1):
            if v and not re.fullmatch(r'[-+]?\d\.\d+',v):raise ValueError('bad RONI cell')
            insert(rows,monthkey(y,m),float(v) if v else None)
    return dense(rows,now)
def parse_tim(raw,k,now):
    s=raw.decode('ascii',errors='strict')
    header=s.splitlines()[0].lower()
    if (('western russia' if k=='eawr' else 'polar/ eurasia') not in header 
        or '1981-2010' not in s or '-99.90' not in s):raise ValueError('wrong CPC identity')
    rows={}
    for line in s.splitlines():
        match=ROW.fullmatch(line)
        if not match:continue
        y,m,v=match.groups();f=float(v);insert(rows,monthkey(int(y),int(m)),None if f==-99.9 else f)
    return dense(rows,now)
def parse_prob(raw,now):
    doc=html.fromstring(raw)
    issued=[TEXT(n).removeprefix('Issued ') for n in doc.xpath('//h1|//h2|//h3|//h4') if TEXT(n).startswith('Issued ')]
    if len(issued)!=1:raise ValueError('missing official issue month')
    month=datetime.strptime(issued[0],'%B %Y')
    if monthkey(month.year,month.month)>monthkey(now.year,now.month):raise ValueError('future forecast issue')
    found=[]
    for table in doc.xpath('//table'):
        rr=[[TEXT(c) for c in r.xpath('./th|./td')] for r in table.xpath('.//tr')]
        if rr and rr[0]==['Season','La Niña','Neutral','El Niño']:found.append(rr[1:])
    if len(found)!=1 or len(found[0])!=9:raise ValueError('expected nine official forecast rows')
    out=[]
    for season,*numbers in found[0]:
        season=season.split()[0]
        if season not in SEASONS or len(numbers)!=3 or not all(re.fullmatch(r'\d{1,3}',x) for x in numbers):raise ValueError('invalid probability row')
        a,b,c=map(int,numbers)
        if any(x>100 for x in [a,b,c]) or abs(a+b+c-100)>1:raise ValueError('invalid probability total')
        out.append(dict(season=season,nina=a,neutral=b,nino=c))
    start=SEASONS.index(out[0]['season'])
    if [x['season'] for x in out]!=[SEASONS[(start+i)%12] for i in range(9)]:raise ValueError('incorrect season order')
    return {'issued':month.strftime('%Y-%m'),'rows':out,'source':URLS['probabilities.html'],'rounded':True}
def make(raw:Mapping[str,bytes],now):
    series={'roni':parse_roni(raw['roni.html'],now)}
    for k in ('eawr','polar'):series[k]=parse_tim(raw[k+'.tim'],k,now)
    items={}
    for k,d in series.items():
        fa,en,unit,base,file=NAMES[k]
        valid=[v for v in d['v'] if v is not None]
        items[k]={'fa':fa,'en':en,'src':URLS[file],'kind':'bar','grp':'ENSO' if k=='roni' else 'NOAA CPC','last':d['t'][-1],'unit':unit,'ser':1,'val':valid[-1],'prev':d['v'][-2],
          'per':{'y3':'۳ سال اخیر','y10':'۱۰ سال اخیر','y30':'۳۰ سال اخیر','all':'کل دوره'},'climatology':base,
          'revisable_periods':2 if k=='roni' else None}
    return {'schema':1,'generated':now.isoformat(),'items':items,'series':series,'probabilities':parse_prob(raw['probabilities.html'],now),
            'sha256':{f:hashlib.sha256(raw[f]).hexdigest() for f in URLS}}
def fetch(u):
    with urlopen(Request(u,headers={'User-Agent':'MetStat climate public-source reader'}),timeout=20) as r:
        if r.status!=200 or urlsplit(r.geturl()).hostname!=urlsplit(u).hostname:raise ValueError('unexpected CPC response')
        out=r.read(262145)
        if len(out)>262144:raise ValueError('source too large')
        return out
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--input',type=Path);ap.add_argument('--out',type=Path,required=True);x=ap.parse_args()
    bins={f:(x.input/f).read_bytes() if x.input else fetch(u) for f,u in URLS.items()}
    data=make(bins,datetime.now(UTC));body=json.dumps(data,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
    if len(body)>100_000:raise SystemExit('refusing oversized index sidecar')
    x.out.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(dir=x.out.parent,delete=False) as f:f.write(body);tmp=Path(f.name)
    tmp.replace(x.out)
    print({k:(v['last'],v['val'],len(data['series'][k]['t'])) for k,v in data['items'].items()},data['probabilities']['issued'],len(body))
