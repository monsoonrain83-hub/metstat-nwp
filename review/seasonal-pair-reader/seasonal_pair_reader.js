/* Reviewable, read-only client for one matched release of precipitation and temperature. */
const MetStatSeasonalPair = (() => {
  "use strict";
  const METHOD="persian-calendar-overlap-v1", POINTER="sfc_persian_overlap_v1.json";
  const PARS=["prcp","tmean"], MAX_PACK=10*1024*1024, MAX_POINTER=12000;
  const MAX_AGE=40*3600000, FUTURE_ALLOWANCE=300000, RETRY_MS=120000, MS_PER_HOUR=3600000;
  const strictTime=x=>typeof x==="string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(x)?Date.parse(x):NaN;
  const required=(condition,why)=>{if(!condition)throw new Error(why);};
  const object=x=>x&&typeof x==="object"&&!Array.isArray(x);
  const safeJson=(bytes,limit)=>{
    required(bytes instanceof Uint8Array&&bytes.length>0&&bytes.length<=limit,"forecast response size");
    return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes));
  };
  const windowOk=(issue,built,now)=>Number.isFinite(issue)&&Number.isFinite(built)&&
      built>=issue&&now-built<=MAX_AGE&&built-now<=FUTURE_ALLOWANCE;
  const same=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((x,i)=>x===b[i]);
  const validMonths=(t,months)=>Number.isSafeInteger(t)&&t>=0&&t<=10000&&Array.isArray(months)&&months.length===5&&
     [t,t+1].includes(months[0])&&months.every((m,i)=>m===months[0]+i);

  function validatePack(x,par,now,mode){
    required(object(x)&&x.ver===3&&x.par===par&&
      (mode==="paired"?x.input_method===METHOD:!Object.hasOwn(x,"input_method")),"forecast method or parameter");
    const issue=strictTime(x.issued), built=strictTime(x.built);
    required(windowOk(issue,built,now),"forecast timestamps");
    required(Array.isArray(x.T)&&x.T.length===5&&Array.isArray(x.keys)&&x.keys.length>=2&&
       x.keys.every(k=>typeof k==="string"&&Object.hasOwn(x.F||{},k)),"forecast months or indices");
    const months=x.T.map(row=>row?.t);
    required(validMonths(x.tNow,months),"forecast months");
    for(const row of x.T){
      required(Array.isArray(row.pts)&&row.pts.length>=5&&Array.isArray(row.keys)&&
         same(row.keys,x.keys)&&Array.isArray(row.zc)&&row.zc.length===x.keys.length&&
         row.zc.every(Number.isFinite)&&Array.isArray(row.ms)&&row.ms.length===10&&
         row.ms.every(m=>Array.isArray(m?.v)&&m.v.length===x.keys.length&&m.v.every(Number.isFinite))&&
         Array.isArray(row.anRows)&&Array.isArray(row.noiseY),"forecast missing map metadata");
      const seen=new Set();
      for(const p of row.pts){
        required(object(p)&&Array.isArray(p.mem)&&p.mem.length===10&&
          [p.lat,p.lon,p.c,p.mean,p.mu,p.skill,...p.mem].every(Number.isFinite)&&
          Math.abs(p.lat)<=90&&Math.abs(p.lon)<=180&&Math.abs(p.skill)<=1.001&&
          Math.abs(p.mem.reduce((a,b)=>a+b,0)/10-p.mean)<=0.101&&
          (par!=="prcp"||p.mu+Math.min(p.c,p.mean,...p.mem)>=-0.101),"forecast invalid map point");
        const key=JSON.stringify([p.lat,p.lon,p.name,p.src]);
        required(!seen.has(key),"forecast duplicate point");seen.add(key);
      }
    }
    return {x,issue,built,months};
  }

  function takeTogether(pair,mode,expected,fromIndex){
    const [a,b]=pair;
    required(a.issue===b.issue&&a.issue===expected.issue&&a.x.tNow===b.x.tNow&&a.x.tNow===expected.tNow&&
      same(a.months,b.months),"forecasts not from the same issue");
    if(fromIndex)required(same(a.months,fromIndex.months),"forecast horizon differs from index");
    const e=Math.min(a.built,b.built)+MAX_AGE,f=Math.max(a.built,b.built);
    if(mode==="legacy") required(f-Math.min(a.built,b.built)<=MS_PER_HOUR,"legacy pair builds are too far apart");
    return {mode, packs:{prcp:a.x,tmean:b.x}, expires:e, issue:a.issue, tNow:a.x.tNow, newest:f,
            version:fromIndex?.fingerprint??null};
  }

  function create({read,hash,now=Date.now}){
    let pair=null, retryAt=0, inFlight=null;
    async function paired(expected,clock){
      const m=safeJson(await read(POINTER,MAX_POINTER),MAX_POINTER);
      required(object(m)&&m.version===1&&m.input_method===METHOD&&strictTime(m.issued)===expected.issue&&
        m.t_now===expected.tNow&&validMonths(m.t_now,m.months)&&object(m.packs)&&
        Object.keys(m.packs).length===2,"invalid paired forecast index");
      const assets=PARS.map(par=>{
        const f=m.packs[par];
        required(object(f)&&typeof f.sha256==="string"&&/^[a-f0-9]{64}$/.test(f.sha256)&&
           f.name==="sfcov1_"+par+"_"+f.sha256.slice(0,20)+".json"&&
           Number.isSafeInteger(f.bytes)&&f.bytes>0&&f.bytes<=MAX_PACK,"invalid forecast asset descriptor");
        return f;
      });
      const results=await Promise.all(assets.map(async(f,i)=>{
        const bytes=await read(f.name,f.bytes);
        required(bytes instanceof Uint8Array&&bytes.length===f.bytes&&await hash(bytes)===f.sha256,"forecast digest mismatch");
        return validatePack(safeJson(bytes,f.bytes),PARS[i],clock,"paired");
      }));
      return takeTogether(results,"paired",expected,{months:m.months,fingerprint:assets.map(x=>x.sha256).join(":")});
    }
    async function legacy(expected,clock){
      const both=await Promise.all(PARS.map(async par=>
        validatePack(safeJson(await read("sfc_result_"+par+".json",MAX_PACK),MAX_PACK),par,clock,"legacy")));
      return takeTogether(both,"legacy",expected);
    }
    return async function select(expected){
      if(!Number.isFinite(expected?.issue)||!Number.isSafeInteger(expected.tNow))return null;
      const clock=now();
      const matches=x=>x?.issue===expected.issue&&x.tNow===expected.tNow&&x.expires>=clock;
      if(matches(pair)&&retryAt>clock)return pair;
      if(inFlight){
        await inFlight;
        return matches(pair)?pair:null;
      }
      inFlight=(async()=>{
        let next;
        try{ next=await paired(expected,clock); }
        catch(error){
          // A broken incoming index never displaces a still-fresh, validated pair.
          if(matches(pair)&&pair.mode==="paired")return;
          try{ next=await legacy(expected,clock); }
          catch(error){ if(!matches(pair))pair=null;return; }
        }
        if(matches(pair)&&pair.mode==="paired"&&next.mode==="paired"&&next.newest<pair.newest)return;
        pair=next;
      })();
      try{await inFlight;} finally { inFlight=null; retryAt=now()+RETRY_MS; }
      return matches(pair)?pair:null;
    };
  }
  function live(){
    async function read(name,cap){
      const ac=new AbortController(), timer=setTimeout(()=>ac.abort(),12000);
      try{
        const response=await fetch("/online/data/sfc/"+name,{cache:"no-store",redirect:"error",signal:ac.signal});
        required(response.ok&&response.body,"forecast response missing");
        const len=response.headers.get("content-length");
        if(len!==null&&/^\d+$/.test(len)) required(Number(len)<=cap,"forecast size advertised");
        const stream=response.body.getReader(), chunks=[];let n=0;
        try{
          for(;;){
            const item=await stream.read();if(item.done)break;
            n+=item.value.length;required(n<=cap,"forecast size delivered");chunks.push(item.value);
          }
        } finally {if(n>cap) await stream.cancel(); stream.releaseLock();}
        const all=new Uint8Array(n);let at=0;
        for(const chunk of chunks){all.set(chunk,at);at+=chunk.length;}
        return all;
      } finally {clearTimeout(timer);}
    }
    async function hash(bytes){
      const v=new Uint8Array(await crypto.subtle.digest("SHA-256",bytes));
      return Array.from(v,i=>i.toString(16).padStart(2,"0")).join("");
    }
    return create({read,hash});
  }
  return Object.freeze({create,live,POINTER,METHOD});
})();
if(typeof module!=="undefined"&&module.exports)module.exports=MetStatSeasonalPair;
