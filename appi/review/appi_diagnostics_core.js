/* Native APPI diagnostic reader: the existing raster/legend remains independent.
 * Uses only exact same-origin, hash-addressed APPI assets from current row metadata.
 * No fallback to historical diagnostics and no ordinary weather endpoint calls. */
const APPIDIAG_CAP=8000000, APPIDIAG_FIELD_CAP=2000000, APPIDIAG_TOTAL_CAP=16000000;
const APPIDIAG_CACHE_CAP=20000000,APPIDIAG_CACHE_ENTRIES=3,APPIDIAG_MAX_PENDING=2;
const appiDiagCache=new Map();let appiDiagPending=0,appiDiagInspector=null;
function appiDiagBudget(){return [...appiDiagCache.values()].reduce((n,e)=>n+e.decoded,0)}
function appiDiagTrim(exempt,need=0,slots=0){
  while(appiDiagCache.size+slots>APPIDIAG_CACHE_ENTRIES||appiDiagBudget()+need>APPIDIAG_CACHE_CAP){
    const victim=[...appiDiagCache.entries()].find(([,e])=>e!==exempt&&!e.pending);
    if(!victim)throw new Error('diagnostic cache busy');appiDiagCache.delete(victim[0]);
  }
}
function appiDiagCheckSignal(signal){if(signal?.aborted)throw new Error('diagnostic cancelled')}
function appiDiagUrl(d){
  if(!d||typeof d.url!=='string'||!/^data\/appi\/diagnostics\/diagnostics-[a-z0-9-]+-[a-f0-9]{12}\.json$/.test(d.url)||
    typeof d.sha256!=='string'||!/^[a-f0-9]{64}$/.test(d.sha256)||!d.url.endsWith(d.sha256.slice(0,12)+'.json')||
    !Number.isInteger(d.bytes)||d.bytes<1||d.bytes>APPIDIAG_CAP)throw new Error('diagnostic descriptor');
  return '/online/'+d.url;
}
async function appiDiagExactBytes(stream,expected,errorLabel,signal){
  if(!stream||!Number.isSafeInteger(expected)||expected<1)throw new Error(errorLabel);
  const reader=stream.getReader(), out=new Uint8Array(expected);let n=0;
  try{
    while(true){appiDiagCheckSignal(signal);const {done,value}=await reader.read();if(done)break;
      if(!(value instanceof Uint8Array)||value.byteLength>expected-n)throw new Error(errorLabel+' overflow');
      out.set(value,n);n+=value.byteLength;
    }
    if(n!==expected)throw new Error(errorLabel+' size');return out;
  }catch(e){await reader.cancel().catch(()=>{});throw e}
}
async function appiDiagLoad(d,fetcher=fetch,signal){
  appiDiagCheckSignal(signal);
  const url=appiDiagUrl(d), key=url+'#'+d.sha256+'#'+d.bytes;
  // An obsolete inspector may have cancelled a pending table. Let its
  // termination settle once before accepting a replacement, without an
  // unbounded queue or retrying an external failed response.
  const cancelled=[...appiDiagCache.values()].filter(e=>e.pending&&e.controller.signal.aborted);
  if(cancelled.length)await Promise.allSettled(cancelled.map(e=>e.promise));
  appiDiagCheckSignal(signal);
  if(appiDiagCache.has(key)){const e=appiDiagCache.get(key);appiDiagCache.delete(key);appiDiagCache.set(key,e);const t=await e.promise;appiDiagCheckSignal(signal);if(e.bytes!==d.bytes)throw new Error('cached diagnostic size mismatch');for(const k of ['source','cycle','valid_start','valid_end','resolution'])if(t[k]!==d[k])throw new Error('cached diagnostic provenance mismatch');return t;}
  if(appiDiagPending>=APPIDIAG_MAX_PENDING)throw new Error('diagnostic requests busy');
  appiDiagTrim(null,0,1);
  const ac=new AbortController(),entry={controller:ac,bytes:d.bytes,decoded:0,pending:true,promise:null};
  const abort=()=>ac.abort();signal?.addEventListener('abort',abort,{once:true});
  appiDiagCache.set(key,entry);appiDiagPending++;
  const request=(async()=>{
    const timer=setTimeout(()=>ac.abort(),20000);
    let bytes;
    try{
      const r=await fetcher(url,{cache:'force-cache',credentials:'same-origin',redirect:'error',signal:ac.signal});
      if(!r.ok)throw new Error('diagnostics unavailable');
      bytes=await appiDiagExactBytes(r.body,d.bytes,'diagnostic response',ac.signal);
    }finally{clearTimeout(timer)}
    appiDiagCheckSignal(ac.signal);if(!globalThis.crypto?.subtle)throw new Error('diagnostic integrity unavailable');
    const sha=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),x=>x.toString(16).padStart(2,'0')).join('');
    if(sha!==d.sha256)throw new Error('diagnostic SHA mismatch');
    const t=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
    if(!t||typeof t!=='object'||Array.isArray(t))throw new Error('diagnostic shape');
    for(const k of ['source','cycle','valid_start','valid_end','resolution'])if(t[k]!==d[k])throw new Error('diagnostic provenance mismatch');
    if(![.1,.25,.4].includes(d.resolution))throw new Error('diagnostic resolution');
    for(const axis of [t.lat,t.lon]){
      if(!Array.isArray(axis)||axis.length<2||axis.length>1000||!axis.every(Number.isFinite)||axis.some((x,i)=>i&&Math.abs(x-axis[i-1]-d.resolution)>1e-7))throw new Error('diagnostic grid');
    }
    if(t.lat[0]<-90||t.lat[t.lat.length-1]>90||t.lon[0]<-180||t.lon[t.lon.length-1]>180)throw new Error('diagnostic bounds');
    if(!t.fields||typeof t.fields!=='object'||Array.isArray(t.fields)||Object.keys(t.fields).length<1||Object.keys(t.fields).length>32)throw new Error('diagnostic fields');
    let total=0;const prepared=[];
    for(const q of Object.values(t.fields)){
      const s=q?.shape;
      if(!Array.isArray(s)||![2,3].includes(s.length)||!s.every(Number.isInteger)||s[s.length-2]!==t.lat.length||s[s.length-1]!==t.lon.length||(s.length===3&&s[0]!==3))throw new Error('diagnostic field shape');
      if(![2,4].includes(q.bytes_per_value)||!Number.isFinite(q.scale)||q.scale<=0||q.sentinel!==(q.bytes_per_value===2?-32768:-2147483648)||typeof q.base64!=='string')throw new Error('diagnostic coding');
      const expected=s.reduce((x,y)=>x*y,1)*q.bytes_per_value;
      if(!Number.isSafeInteger(expected)||expected<1||expected>APPIDIAG_FIELD_CAP||(total+=expected)>APPIDIAG_TOTAL_CAP)throw new Error('diagnostic decoded size');
      if(q.codec!==undefined&&q.codec!=='gzip')throw new Error('diagnostic codec');
      prepared.push([q,expected]);
    }
    // Reserve decoded cache bytes before inflating any field. LRU eviction
    // affects completed tables only; pending reservations remain accounted.
    appiDiagTrim(entry,total);entry.decoded=total;
    for(const [q,expected] of prepared){
      appiDiagCheckSignal(ac.signal);
      const encoded=Uint8Array.from(atob(q.base64),v=>v.charCodeAt(0));
      let raw=encoded;
      if(q.codec==='gzip'){
        if(encoded.byteLength>=expected||typeof DecompressionStream!=='function')throw new Error('diagnostic gzip unsupported');
        raw=await appiDiagExactBytes(new Blob([encoded]).stream().pipeThrough(new DecompressionStream('gzip')),expected,'diagnostic gzip',ac.signal);
      }
      if(raw.byteLength!==expected)throw new Error('diagnostic decoded shape');
      q.view=new DataView(raw.buffer);delete q.base64;
    }
    appiDiagCheckSignal(ac.signal);return t;
  })();
  entry.promise=request;
  try{return await request}catch(e){if(appiDiagCache.get(key)===entry)appiDiagCache.delete(key);throw e}
  finally{entry.pending=false;appiDiagPending--;signal?.removeEventListener('abort',abort)}
}
function appiDiagNearest(t,lat,lon){
  if(!t||!Number.isFinite(lat)||!Number.isFinite(lon))return null;
  const a=t.lat,b=t.lon,dy=a[1]-a[0],dx=b[1]-b[0],i=Math.floor((lat-a[0])/dy+.5+1e-9),j=Math.floor((lon-b[0])/dx+.5+1e-9);
  if(!Number.isInteger(i)||!Number.isInteger(j)||i<0||i>=a.length||j<0||j>=b.length)return null;
  return {i,j,lat:a[i],lon:b[j],resolution:t.resolution};
}
function appiDiagValue(t,field,point,day=0){
  const q=t?.fields?.[field];if(!q||!point||!Number.isInteger(day))return null;
  const s=q.shape,days=s.length===3?s[0]:1;if(day<0||day>=days)return null;
  const cols=s[s.length-1],rows=s[s.length-2],i=point.i,j=point.j;
  if(!Number.isInteger(i)||!Number.isInteger(j)||i<0||i>=rows||j<0||j>=cols)return null;
  const off=((s.length===3?day*rows*cols:0)+i*cols+j)*q.bytes_per_value;
  if(off<0||off+q.bytes_per_value>q.view.byteLength)return null;
  const n=q.bytes_per_value===2?q.view.getInt16(off,true):q.view.getInt32(off,true);
  return n===q.sentinel?null:n/q.scale;
}
function appiDiagWindow(meta,d,source,res){
  if(!d||d.source!==source||d.resolution!==res)throw new Error('diagnostic native source');
  const init=utcHour(meta.ifs_cycle),cycle=utcHour(source==='CAMS'?meta.cams_cycle:meta.ifs_cycle);
  if(!Number.isFinite(init)||!Number.isFinite(cycle)||utcHour(d.cycle)!==cycle||utcHour(d.valid_start)!==init||utcHour(d.valid_end)!==init+72*3600000)throw new Error('diagnostic source/window mismatch');
  const start=utcHour(meta.valid_start),end=utcHour(meta.valid_end),day=(start-init)/(24*3600000);
  if(!Number.isInteger(day)||day<0||day>2||end!==start+meta.duration_h*3600000||end>init+72*3600000)throw new Error('diagnostic frame mismatch');
  return day;
}
function appiDiagSummary(t,point,day){
  return {point,values:Object.fromEntries(Object.keys(t.fields).map(k=>[k,appiDiagValue(t,k,point,t.fields[k].shape.length===2?0:day)]))};
}
async function appiDiagnostic(row,lon,lat,fetcher=fetch,signal){
  appiDiagCheckSignal(signal);
  const meta=familyAppiMeta(row);if(!meta||!cell(row,lon,lat)||!meta.diagnostic_assets)throw new Error('diagnostic unavailable for this row');
  const d=meta.diagnostic_assets,day=appiDiagWindow(meta,d.cams,'CAMS',.4);
  const c=await appiDiagLoad(d.cams,fetcher,signal),cp=appiDiagNearest(c,lat,lon);
  const composition=appiDiagSummary(c,cp,day);
  if(meta.duration_h===72)return {composition,weather:null,population:null,day:null,windowHours:72};
  const high=meta.model==='ecmwf9'&&lat>=24.45&&lat<=40.05&&lon>=42.95&&lon<=64.05;
  let weather=null,population=null;
  try{
    const wd=high?d.iran:d.wide;appiDiagWindow(meta,wd,'IFS',high?.1:.25);
    const w=await appiDiagLoad(wd,fetcher,signal),wp=appiDiagNearest(w,lat,lon);weather=appiDiagSummary(w,wp,day);
  }catch(_){appiDiagCheckSignal(signal)}
  if(lat>=24.45&&lat<=40.05&&lon>=42.95&&lon<=64.05){
    try{const pd=d.population;if(pd?.source!=='WorldPop'||pd.resolution!==.1||pd.valid_start!==null||pd.valid_end!==null)throw new Error('static exposure source');
      const p=await appiDiagLoad(pd,fetcher,signal);population=appiDiagValue(p,'population',appiDiagNearest(p,lat,lon),0);
    }catch(_){appiDiagCheckSignal(signal)}
  }
  appiDiagCheckSignal(signal);return {composition,weather,population,day,windowHours:24};
}
function appiDiagInspect(row,lon,lat,box,lang,current){
  const english=lang==='en',tr=(fa,en)=>english?en:fa,meta=familyAppiMeta(row);
  if(!meta||!meta.diagnostic_assets)return;
  const identity=Object.values(meta.diagnostic_assets).map(d=>d.url+'#'+d.sha256+'#'+d.bytes).sort().join('|');
  if(!appiDiagInspector||appiDiagInspector.identity!==identity){appiDiagInspector?.controller.abort();appiDiagInspector={identity,controller:new AbortController()};}
  const signal=appiDiagInspector.controller.signal;
  const panel=document.createElement('span');panel.dataset.msAppiDiagnostic='1';panel.style.cssText='display:block;font-size:11px;line-height:1.5;white-space:normal;max-width:min(260px,70vw);';
  panel.textContent=tr('در حال خواندن دادهٔ شبکهٔ اصلی…','Loading native-grid diagnostics…');box.append(panel);
  const active=()=>!signal.aborted&&panel.isConnected&&box.contains(panel)&&current();
  const num=v=>Number.isFinite(v)?new Intl.NumberFormat(english?'en':'fa-IR',{maximumFractionDigits:2}).format(v):'—';
  void appiDiagnostic(row,lon,lat,fetch,signal).then(d=>{
    if(!active())return;const lines=[],c=d.composition.values;
    if(d.windowHours===72){
      lines.push(tr('CAMS 0.4° · ماندگاری ناسالم طی ۷۲ ساعت: ','CAMS 0.4° · Consecutive PM reference days, 72h: ')+num(c.pm_streak)+tr(' روز',' days'));
    }else{
      lines.push('CAMS 0.4° · PM₂.₅ '+num(c.pm25)+' · PM₁₀ '+num(c.pm10)+' µg/m³');
      lines.push(tr('گردوخاک: ','Dust: ')+num(c.dust)+' µg/m³ · '+tr('نسبت WHO: ','WHO ratio: ')+num(c.who_ratio));
      if(d.weather?.point){const v=d.weather.values;
        lines.push('IFS '+d.weather.point.resolution+'° · '+tr('باد ۱۰ متر: ','10m wind: ')+num(v.wind10)+' m/s · '+tr('بارش: ','Rain: ')+num(v.rain)+' mm');
        lines.push(tr('پایداری: ','Stable: ')+num(v.stable_hours)+'/'+num(v.stable_known)+tr(' ساعت معلوم · وارونگی: ',' known h · Inversion: ')+num(v.inversion_hours)+'/'+num(v.inversion_known)+tr(' ساعت معلوم',' known h'));
      }else lines.push(tr('دادهٔ هواشناسی شبکهٔ اصلی موجود نیست','Native weather diagnostics unavailable'));
    }
    panel.replaceChildren();for(const text of lines){const line=document.createElement('span');line.style.display='block';line.textContent=text;panel.append(line);}
  }).catch(()=>{if(active())panel.textContent=tr('جزئیات شبکهٔ اصلی در دسترس نیست؛ طبقهٔ رنگی بدون تغییر است.','Native diagnostics unavailable; map class unchanged.');});
}
