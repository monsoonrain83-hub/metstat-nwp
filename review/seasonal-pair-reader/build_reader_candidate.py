"""Wire the verified pair into the pinned seasonal candidate, review-only."""
from hashlib import sha256
from pathlib import Path

here=Path(__file__).resolve().parent
old=(here.parent/'ship'/'ms_seasonal_source_clock_d99b20c25c1ea422.js').read_text(encoding='utf-8')
source=(here.parent/'science'/'candidate-review-only.js').read_text(encoding='utf-8')
assert sha256(old.encode()).hexdigest()=='d99b20c25c1ea422166aff56de429df435b099c0c87b596c77f80bc9e1efed81'
assert sha256(source.encode()).hexdigest()=='5003801d926fc889212d46d05ce853b91b07942db67cabd49185e262177fda07'

def sub(a: str,b: str) -> None:
    """Replace exactly one known excerpt in the in-memory seasonal module."""
    global source
    assert source.count(a)==1,a[:100]
    source=source.replace(a,b,1)

def span(s: str,a: str,b: str) -> str:
    """Locate an anchored excerpt without modifying surrounding code."""
    p=s.index(a)
    return s[p:s.index(b,p)]

lib=(here/'seasonal_pair_reader.js').read_text(encoding='utf-8').split('if(typeof module!==',1)[0]
sub('const SF_INPUT_METHOD="persian-calendar-overlap-v1";',lib+'''
const SF_INPUT_METHOD=MetStatSeasonalPair.METHOD;
const sfSelectRelease=MetStatSeasonalPair.live();
''')
legacy=span(old,'function sfG2P(','function sfB64(').replace('function sfG2P(','function sfG2PLegacy(',1)
sub('function sfG2P(arr,g0,NMX,mode="mean"){',legacy+'''
function sfG2P(arr,g0,NMX,mode="mean"){
  if(!SF.usePairedMethod) return sfG2PLegacy(arr,g0,NMX);
''')
sub('  for(const [k,a] of Object.entries(M.idx.v)){ const o=new Float32Array(SF.NMX).fill(NaN); o.set(sfG2P(a,M.idx.g0,CA.db.NM,"atlas")); SF.idx[k]=o; }','''
  // The legacy daily renderer sets noPre before sfLoad and must keep its old method.
  if(!SF.noPre&&!SF_ADMIN()) SF.release=await sfSelectRelease({issue:SF.issued?.getTime(),tNow:SF.tNow});
  SF.usePairedMethod=SF.reviewCalendar===true||SF.release?.mode==="paired";
  const base=SF.usePairedMethod?M.idx.v:CA.idx;
  for(const [k,a] of Object.entries(base)){
    const o=new Float32Array(SF.NMX).fill(NaN);
    o.set(SF.usePairedMethod?sfG2P(a,M.idx.g0,CA.db.NM,"atlas"):a.subarray(0,SF.NMX));
    SF.idx[k]=o;
  }
''')
sub('{ver:3,input_method:SF_INPUT_METHOD,built:', '{ver:3,...(SF.usePairedMethod?{input_method:SF_INPUT_METHOD}:{}),built:')
sub(span(source,'async function sfTryPre(){','/* ---------- اجرای خودکار'),'''async function sfTryPre(){
  if(SF_ADMIN()||SF.o.reg||SF.noPre||!SF.release||SF.release.expires<Date.now()) return false;
  const R=SF.release.packs[SF.o.par]; if(!R) return false;
  const now=Date.now(), keepT=t=>sfGDate(t).getTime()+15*864e5>now;
  const T=R.T.filter(row=>keepT(row.t)).map(row=>({...row,M:null,pts:row.pts.map(p=>({...p,y:null}))}));
  if(T.length<3) return false;
  SF.out.auto={T,keys:R.keys,F:R.F,off:T[0].t-SF.tNow,pre:true,built:R.built,releaseMode:SF.release.mode};
  SF.upd=new Date(R.built);return true;
}
function sfBusyControls(locked){
  for(const id of ["sfPar","sfSrc","sfS5","sfReg","sfGo","sfGoC"]){const el=$(id);if(el)el.disabled=locked;}
}
''')
sub('async function sfRunAuto(){ if(SF.busy) return; SF.busy=true; SF.cards.clear();','async function sfRunAuto(){ if(SF.busy) return; SF.busy=true; sfBusyControls(true); SF.cards.clear();')
sub('sfRenderViewer("auto"); sfStatus(""); SF.busy=false; return; }','sfRenderViewer("auto"); sfStatus(""); return; }\n    if(!SF.noPre&&!SF_ADMIN()&&!SF.o.reg){ sfStatus(SFT("⚠ هر دو فایل پیش‌بینی از یک نوبت هنوز در دسترس نیستند.","⚠ A complete precipitation and temperature issue is not yet available.")); return; }')
sub('  }catch(e){ console.error(e); SF.busy=false; sfStatus("⚠ "+(e&&e.message||e)); } SF.busy=false; }',
    '  }catch(e){ console.error(e); sfStatus("⚠ "+(e&&e.message||e)); } finally { SF.busy=false;sfBusyControls(false); } }')
sub('sfRunAuto(); }; } } };\nconst sfTick=','if((!SF.release||SF.release.expires<Date.now())&&!SF.noPre&&!SF.o.reg){ SF.release=null;SF.ready=false;SF.idx={};SF.Z={};SF.zs={};SF.s5=null; } sfRunAuto(); }; } } };\nconst sfTick=')
sub('async function sfRunCustom(){ if(SF.busy) return; SF.busy=true;',
    'async function sfRunCustom(){ if(SF.busy) return; SF.busy=true;sfBusyControls(true);')
sub('}catch(e){ console.error(e); sfStatus("⚠ "+e.message); } SF.busy=false; }',
    '}catch(e){ console.error(e); sfStatus("⚠ "+e.message); } finally {SF.busy=false;sfBusyControls(false);} }')
sub('m.innerHTML=sfHTML(); sfWire();', 'm.innerHTML=sfHTML(); sfWire(); if(SF.busy)sfBusyControls(true);')
sub('o.pre?SFT("پیش‌محاسبهٔ سرور","Precomputed on server"):SFT("محاسبه در این مرورگر","Computed in this browser")',
    'o.pre?(o.releaseMode==="legacy"?SFT("نسخهٔ قبلی سرور","Previous server release"):SFT("پیش‌محاسبهٔ سرور","Precomputed on server")):SFT("محاسبه در این مرورگر","Computed in this browser")')
p=here/'paired-candidate-review-only.js'
p.write_text(source,encoding='utf-8')
print(sha256(p.read_bytes()).hexdigest())
