const fs=require('node:fs'), vm=require('node:vm'), path=require('node:path'), zlib=require('node:zlib'), assert=require('node:assert/strict'), crypto=require('node:crypto');
const home=path.dirname(__dirname), input=path.join(home,'production-inputs'), ext=path.resolve(process.argv[2]), label=process.argv[3];
if(!['baseline','corrected','calendar-only','precip-only'].includes(label)) throw new Error('Expected isolated release label');
const bundle=fs.readFileSync(ext,'utf8');
const atlas=fs.readFileSync(path.join(input,'atlas_pack.js'),'utf8');
const source={};
for(const f of ['mjo.json','sfc_idx.json','era5_iran.json']){
 const bytes=fs.readFileSync(path.join(input,f));
 source[f]={data:JSON.parse(bytes),sha256:crypto.createHash('sha256').update(bytes).digest('hex')};
}
const pick=(a,b)=>{let i=bundle.indexOf(a),j=bundle.indexOf(b,i);assert.ok(i>=0&&j>i,a);return bundle.slice(i,j);};
const geo={};const glue={
 console,window:geo,location:{search:'',hash:''},setTimeout,TextDecoder,
 LANG:'fa',SFT:(a,b)=>a,
 $:()=>null,store:{get:(_,fallback)=>fallback,set:()=>{}},lzLoad:async()=>{},
 dsInflate:async b=>Uint8Array.from(zlib.inflateSync(b)),atob,
 sfRenderIdxTable(){},sfRenderViewer(){},
 fetch:async url=>{
  const name=url.split('/').at(-1).split('?')[0];
  assert.ok(Object.hasOwn(source,name),'Unexpected input '+url);
  return {ok:true,json:async()=>structuredClone(source[name].data)};
 },
};
const ctx=vm.createContext(glue);
vm.runInContext(atlas+ '\n'+bundle.match(/^const FA = .+$/m)[0]+'\n'+bundle.match(/^const CA_MN=.+$/m)[0]+'\n'+bundle.match(/^const CA=\{db:null[^\n]+/m)[0]+'\n'+
 pick('function caUnwrap(','// مقدار یک دوره')+
 pick('const caF=','// ---------- نمودارها')+
 pick('const SF_MAIN=','/* ---------- حالت سفارشی')+
 pick('function sfAnRows(','/* ---------- نمایشگر') ,ctx,{filename:label});
const flag=vm.runInContext('typeof SF_INPUT_METHOD==="string"?SF_INPUT_METHOD:null',ctx);
assert.equal(flag,label==='baseline'?null:'persian-calendar-overlap-v1');
const calls=[];
if(flag){
 const checks=vm.runInContext(`(() => {
   const i=new Intl.DateTimeFormat('en-US-u-ca-persian-nu-latn',{timeZone:'UTC',year:'numeric',month:'numeric',day:'numeric'});
   let n=0;
   for(let y=1329;y<=1405;y++) for(let m=1;m<=12;m++){
    const d=j2gArr(y,m,1), dt=new Date(Date.UTC(d[0],d[1]-1,d[2]));
    const p=Object.fromEntries(i.formatToParts(dt).map(x=>[x.type,x.value]));
    if(+p.year!==y||+p.month!==m||+p.day!==1) throw Error('Calendar mismatch:'+y+'/'+m);
    n++;
   }
   return n;
 })()`,ctx);
 calls.push({calendarFirstDays:checks});
}
(async()=>{
 await vm.runInContext('sfLoad()',ctx);
 const state=vm.runInContext('({n:SF.era?.n,nm:CA.db.NM,jy0:CLIM_META.jy0,st:CLIM_META.st.length,idx:Object.keys(SF.idx),issued:SF.issued?.toISOString(),mock:SF.J?.fc?.mock === true})',ctx);
 assert.equal(state.issued,'2026-12-08T05:11:24.000Z');
 assert.ok(!state.mock&&state.n>500&&state.st>100);
 console.log(JSON.stringify({label,state}));
 // Validate physical conservation and missingness before any fit.
 if(flag){
  const a=vm.runInContext(`(() => {
    const g0=SF.era.g0, v=Array.from({length:921},(_,k)=>{
       const y=g0[0]+Math.floor(k/12),m=k%12+g0[1];
       return 2*new Date(Date.UTC(y,m,0)).getUTCDate();});
    const out=sfG2P(v,g0,CA.db.NM,'total'), plan=sfOverlapPlan(g0,CA.db.NM,CLIM_META.jy0);
    let n=0;
    for(let t=0;t<out.length;t++)if(Number.isFinite(out[t])){
      if(Math.abs(out[t]-2*plan[t].days)>0.0001) throw Error('Failed conservation'); n++;
    }
    const erase=v.slice();erase[600]=null; const miss=sfG2P(erase,g0,CA.db.NM,'total');
    for(let t=0;t<out.length;t++)if(plan[t].spans.some(x=>x.gi===600)&&Number.isFinite(miss[t]))throw Error('Missing total was invented');
    return n;
  })()`,ctx);
  calls.push({massBalanceMonths:a});
 }
 for(const par of (['precip-only','calendar-only'].includes(label)?['prcp']:['prcp','tmean'])){
   const t=Date.now();
   vm.runInContext(`SF.o.par=${JSON.stringify(par)}; SF.noPre=true; SF.o.reg=""; SF.out={}; SF.views={};`,ctx);
   await vm.runInContext('sfRunAuto()',ctx);
   const pack=vm.runInContext('sfPack()',ctx);
   assert.equal(pack?.par,par);assert.equal(pack?.T.length,5);
   assert.deepEqual(Array.from(pack.T,x=>x.t),[1053,1054,1055,1056,1057]);
   if(label==='corrected') assert.equal(pack.input_method,flag);
   const file=path.join(__dirname,label+'.'+par+'.json');
   fs.writeFileSync(file,JSON.stringify(pack),{encoding:'utf8',mode:0o600});
   console.log(JSON.stringify({label,par,counts:Array.from(pack.T,x=>x.pts.length),seconds:(Date.now()-t)/1000}));
 }
 fs.writeFileSync(path.join(__dirname,label+'.evidence.json'),JSON.stringify({
   source:{...Object.fromEntries(Object.entries(source).map(([f,v])=>[f,v.sha256])),
           'atlas_pack.js':crypto.createHash('sha256').update(atlas).digest('hex')},
   state,calls,mode:'offline actual inputs; no write to host'
 },null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
