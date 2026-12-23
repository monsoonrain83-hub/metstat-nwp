"""Apply the narrow calendar change only to a known forecast bundle."""
from hashlib import sha256
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = root / 'ship' / 'ms_seasonal_source_clock_d99b20c25c1ea422.js'
raw = src.read_bytes()
assert sha256(raw).hexdigest() == 'd99b20c25c1ea422166aff56de429df435b099c0c87b596c77f80bc9e1efed81'
text = raw.decode('utf-8')

def change(before: str, after: str) -> None:
    """Replace a unique anchored region without touching neighboring site code."""
    global text
    assert text.count(before) == 1, before[:100]
    text = text.replace(before, after, 1)

a = text.index('function sfG2P(')
b = text.index('function sfB64(', a)
change(text[a:b], '''const SF_INPUT_METHOD="persian-calendar-overlap-v1";
const SF_OVERLAP_CACHE=new Map();
function sfOverlapPlan(g0, n, jy0){
  const key=[g0[0],g0[1],n,jy0].join(":");
  if(SF_OVERLAP_CACHE.has(key)) return SF_OVERLAP_CACHE.get(key);
  const day=86400000, start=t=>{
    const [y,m,d]=j2gArr(jy0+Math.floor(t/12),t%12+1,1);
    return Date.UTC(y,m-1,d);
  };
  const rows=[];
  for(let i=0, from=start(0);i<n;i++){
    const to=start(i+1), spans=[], first=new Date(from);
    for(let y=first.getUTCFullYear(), m=first.getUTCMonth(), edge=Date.UTC(y,m,1);edge<to;){
      const next=Date.UTC(y,m+1,1);
      spans.push({gi:(y-g0[0])*12+m+1-g0[1], days:(Math.min(next,to)-Math.max(edge,from))/day,
                  monthDays:(next-edge)/day});
      edge=next; if(++m===12){m=0;y++;}
    }
    rows.push({spans,days:(to-from)/day}); from=to;
  }
  if(SF_OVERLAP_CACHE.size>=24) SF_OVERLAP_CACHE.delete(SF_OVERLAP_CACHE.keys().next().value);
  SF_OVERLAP_CACHE.set(key,rows);
  return rows;
}
function sfG2P(arr,g0,NMX,mode="mean"){
  const out=new Float32Array(NMX).fill(NaN);
  for(const [i,{spans,days}] of sfOverlapPlan(g0,NMX,CLIM_META.jy0).entries()){
    if(mode==="atlas"&&spans.some(s=>s.gi<0||s.gi>=arr.length)) continue;
    let total=0, covered=0;
    for(const s of spans){
      const v=arr[s.gi];
      if(!Number.isFinite(v)||(mode==="total"&&v<0)) continue;
      total+=v*s.days/(mode==="total"?s.monthDays:1); covered+=s.days;
    }
    if(mode==="total"){
      if(covered===days) out[i]=total;
    } else if(covered>0&&(mode==="atlas"||covered>days/2)){
      out[i]=total/covered;
    }
  }
  return out;
}
''')
change('for(const [k,a] of Object.entries(CA.idx)){ const o=new Float32Array(SF.NMX).fill(NaN); o.set(a.subarray(0,Math.min(a.length,SF.NMX))); SF.idx[k]=o; }',
       'for(const [k,a] of Object.entries(M.idx.v)){ const o=new Float32Array(SF.NMX).fill(NaN); o.set(sfG2P(a,M.idx.g0,CA.db.NM,"atlas")); SF.idx[k]=o; }')
change('ser=(A,sc,i)=>{ const g=new Array(NG);','ser=(A,sc,i,mode)=>{ const g=new Array(NG);')
change('return sfG2P(g,E.g0,CA.db.NM); };','return sfG2P(g,E.g0,CA.db.NM,mode); };')
change('(_,i)=>ser(P,10,i)), tm:T2?[...Array(n)].map((_,i)=>ser(T2,100,i))','(_,i)=>ser(P,10,i,"total")), tm:T2?[...Array(n)].map((_,i)=>ser(T2,100,i,"mean"))')
change('return {ver:3,built:new Date().toISOString(),issued:SF.issued?', 'return {ver:3,input_method:SF_INPUT_METHOD,built:new Date().toISOString(),issued:SF.issued?')
change('if(R.ver!==3||R.par!==SF.o.par||R.tNow!==SF.tNow||buildAge', 'if(R.ver!==3||R.input_method!==SF_INPUT_METHOD||R.par!==SF.o.par||R.tNow!==SF.tNow||buildAge')
p=root/'science'/'candidate-review-only.js'
p.write_text(text,encoding='utf-8')
print(sha256(p.read_bytes()).hexdigest())
