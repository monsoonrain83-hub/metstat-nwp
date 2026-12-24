import {diagnosticsIndex} from './diagnostics-index.mjs';
const cache=new Map();
const exactUtc=(x)=>{const t=Date.parse(x);if(!Number.isFinite(t))throw new Error('invalid time');return t};
async function shaHex(bytes){if(!globalThis.crypto?.subtle)throw new Error('integrity verification unavailable');return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),x=>x.toString(16).padStart(2,'0')).join('');}
export async function loadTable(desc,fetcher=fetch){
 if(!desc||!/^((?:\.\/)|(?:\/online\/data\/appi\/diagnostics\/))diagnostics-[a-z0-9-]+\.json$/.test(desc.url)||!/^([a-f0-9]{64})$/.test(desc.sha256))throw new Error('invalid table descriptor');
 const key=desc.url+'#'+desc.sha256;if(cache.has(key))return cache.get(key);
 const req=fetcher(desc.url).then(async r=>{
  if(!r.ok)throw new Error('diagnostics unavailable');
  const buffer=await r.arrayBuffer();
  if(buffer.byteLength!==desc.bytes||buffer.byteLength>8_000_000||await shaHex(buffer)!==desc.sha256)throw new Error('table integrity mismatch');
  const t=JSON.parse(new TextDecoder().decode(buffer));
  for(const k of ['source','cycle','valid_start','valid_end','resolution'])if(t[k]!==desc[k])throw new Error('table provenance mismatch');
  for(const axis of [t.lat,t.lon]){
   if(!Array.isArray(axis)||axis.length<2||!axis.every(Number.isFinite))throw new Error('grid axis');
   if(axis.some((x,i)=>i>0&&Math.abs(x-axis[i-1]-desc.resolution)>1e-7))throw new Error('invalid grid increment');
  }
  for(const q of Object.values(t.fields)){
   const s=q.shape;
   if(!Array.isArray(s)||![2,3].includes(s.length)||!s.every(Number.isInteger)||s[s.length-2]!==t.lat.length||s[s.length-1]!==t.lon.length||(s.length===3&&s[0]!==3))throw new Error('field shape');
   if(![2,4].includes(q.bytes_per_value)||!Number.isFinite(q.scale)||q.scale<=0||q.sentinel!==(q.bytes_per_value===2?-32768:-2147483648))throw new Error('field coding');
   const expected=s.reduce((x,y)=>x*y,1)*q.bytes_per_value;
   if(!Number.isSafeInteger(expected)||expected<1||expected>2_000_000)throw new Error('unsafe field size');
   if(q.codec!==undefined&&q.codec!=='gzip')throw new Error('unknown field codec');
   const encoded=Uint8Array.from(atob(q.base64),c=>c.charCodeAt(0));
   let b=encoded;
   if(q.codec==='gzip'){
    if(encoded.byteLength>=expected||typeof DecompressionStream!=='function')throw new Error('compressed field unsupported');
    const stream=new Blob([encoded]).stream().pipeThrough(new DecompressionStream('gzip'));
    const reader=stream.getReader();b=new Uint8Array(expected);let used=0;
    try{
     while(true){const {done,value}=await reader.read();if(done)break;
      if(value.byteLength>expected-used)throw new Error('compressed field overflow');
      b.set(value,used);used+=value.byteLength;
     }
     if(used!==expected)throw new Error('compressed field dimension');
    }catch(e){await reader.cancel().catch(()=>{});throw e}
   }
   if(b.byteLength!==expected)throw new Error('payload dimension');
   q.view=new DataView(b.buffer);delete q.base64;
  }
  return t;
 }).catch(e=>{cache.delete(key);throw e});cache.set(key,req);return req;
}
export function nearest(table,lat,lon){
 if(!table||!Number.isFinite(lat)||!Number.isFinite(lon))return null;
 const y=table.lat,x=table.lon;const dy=y[1]-y[0],dx=x[1]-x[0];
 const i=Math.floor((lat-y[0])/dy+.5+1e-9),j=Math.floor((lon-x[0])/dx+.5+1e-9);
 if(!Number.isInteger(i)||!Number.isInteger(j)||i<0||i>=y.length||j<0||j>=x.length)return null;
 return {i,j,lat:y[i],lon:x[j],dy,dx}
}
export function value(table,field,point,day=0){
 const q=table?.fields?.[field];if(!q||!point||!Number.isInteger(day))return null;
 const shape=q.shape,days=shape.length===3?shape[0]:1;
 if(day<0||day>=days)return null;
 const cols=shape[shape.length-1],rows=shape[shape.length-2];
 if(!Number.isInteger(point.i)||!Number.isInteger(point.j)||point.i<0||point.i>=rows||point.j<0||point.j>=cols)return null;
 const n=(shape.length===3?day*rows*cols:0)+point.i*cols+point.j;const off=n*q.bytes_per_value;
 if(off<0||off+q.bytes_per_value>q.view.byteLength)return null;
 const v=q.bytes_per_value===2?q.view.getInt16(off,true):q.view.getInt32(off,true);
 return v===q.sentinel?null:v/q.scale
}
function verifyWindow(meta,desc,source,day){
 const cycle=source==='CAMS'?meta.cams_cycle:meta.ifs_cycle;
 if(exactUtc(cycle)!==exactUtc(desc.cycle))throw new Error('diagnostics cycle mismatch');
 const start=exactUtc(desc.valid_start)+day*86400000,end=start+86400000;
 if(start<exactUtc(meta.valid_start)||end>exactUtc(meta.valid_end)||end>exactUtc(desc.valid_end))throw new Error('diagnostics frame mismatch');
}
export async function diagnose(lat,lon,day,meta,fetcher=fetch){
 if(!meta||!Number.isInteger(day)||day<0||day>2||!Number.isFinite(lat)||!Number.isFinite(lon))throw new Error('invalid frame');
 const ix=meta.diagnostic_assets?Object.fromEntries(Object.entries(meta.diagnostic_assets).map(([k,q])=>[k,{...q,url:typeof q.url==='string'&&q.url.startsWith('data/appi/diagnostics/')?'/online/'+q.url:q.url}])):diagnosticsIndex;
 let cd=ix.cams;verifyWindow(meta,cd,'CAMS',day);
 const c=await loadTable(cd,fetcher),cp=nearest(c,lat,lon);
 const composition={native:cp,values:Object.fromEntries(Object.keys(c.fields).map(k=>[k,value(c,k,cp,c.fields[k].shape.length===2?0:day)]))};
 const inIran=lat>=24.45&&lat<=40.05&&lon>=42.95&&lon<=64.05;
 const highRes=meta.model==='ecmwf9'&&inIran,wd=highRes?ix.iran:ix.wide;
 verifyWindow(meta,wd,'IFS',day);
 const weatherTable=await loadTable(wd,fetcher),wp=nearest(weatherTable,lat,lon);
 const weather={native:wp,values:Object.fromEntries(Object.keys(weatherTable.fields).map(k=>[k,value(weatherTable,k,wp,day)]))};
 let population=null;
 if(inIran){const q=await loadTable(ix.population,fetcher),p=nearest(q,lat,lon);population=value(q,'population',p,0)}
 return {composition,weather,population,day,valid_start:new Date(exactUtc(cd.valid_start)+day*86400000).toISOString()}
}
