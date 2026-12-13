"use strict";
const assert=require("node:assert/strict"), fs=require("node:fs"), path=require("node:path"), vm=require("node:vm"), zlib=require("node:zlib");
const {webcrypto}=require("node:crypto"),{test}=require("node:test");
const root=path.dirname(__dirname), files=path.join(root,"production-inputs"), fresh=path.join(root,"science","versioned-local");
const b=fs.readFileSync(path.join(__dirname,"paired-candidate-review-only.js"),"utf8");
const atlas=fs.readFileSync(path.join(files,"atlas_pack.js"),"utf8");
const pointer="sfc_persian_overlap_v1.json", index=JSON.parse(fs.readFileSync(path.join(fresh,pointer)));
const versioned=Object.fromEntries([pointer,...Object.values(index.packs).map(x=>x.name)]
  .map(n=>[n,fs.readFileSync(path.join(fresh,n))]));
const snapshot=Object.fromEntries(["mjo.json","sfc_idx.json","era5_iran.json","sfc_result_prcp.json","sfc_result_tmean.json"]
  .map(n=>[n,fs.readFileSync(path.join(files,n))]));
class ProbeDate extends Date {
  constructor(...args){super(...(args.length?args:[ProbeDate.now()]));}
  static now(){return Date.parse("2026-12-13T05:47:00Z");}
}
const cut=(a,z)=>{const i=b.indexOf(a),j=b.indexOf(z,i);assert.ok(i>=0&&j>i,a);return b.slice(i,j);};
function create(m){
 const calls=[], e=Object.fromEntries(["sfPar","sfReg","sfGoC","sfStatus","sfResultClock","sfIssuedClock"]
   .map(k=>[k,{disabled:false,textContent:""}]));
 const ctx=vm.createContext({console,window:{},location:{search:"",hash:""},crypto:webcrypto,
    setTimeout,clearTimeout,TextDecoder,Uint8Array,AbortController,atob,Date:ProbeDate,
    $:id=>e[id]??null,store:{get:(_,f)=>f,set(){}},lzLoad:async()=>{},
    dsInflate:async x=>Uint8Array.from(zlib.inflateSync(x)),
    LANG:"fa",SFT:(a,z)=>a,sfRenderIdxTable(){},sfRenderViewer(){},
    fetch:async url=>{
     const n=url.split("/").at(-1).split("?")[0];
     calls.push(n); let v=m[n];return new Response(v??null,{status:v?200:404});
    },
 });
 vm.runInContext(atlas+"\n"+b.match(/^const CA=\{db:null[^\n]+/m)[0]+"\n"+
  b.match(/^const FA = .+$/m)[0]+"\n"+b.match(/^const CA_MN=.+$/m)[0]+"\n"+
  cut("function caUnwrap(","// مقدار یک دوره")+cut("const caF=","// ---------- نمودارها")+
  cut("const SF_MAIN=","/* ---------- حالت سفارشی")+cut("function sfAnRows(","/* ---------- نمایشگر"),ctx);
 return {eval:js=>vm.runInContext(js,ctx), calls,e};
}
test("canonical app selects one verified pair and keeps it across toggles",async()=>{
  const h=create({...snapshot,...versioned});const p=h.eval("sfRunAuto()");
  assert.equal(h.e.sfPar.disabled,true);
  await p;assert.equal(h.e.sfPar.disabled,false);assert.equal(h.eval("SF.usePairedMethod"),true);
  assert.equal(h.eval("SF.out.auto.releaseMode"),"paired");assert.equal(h.eval("SF.out.auto.T.length"),5);
  assert.match(h.e.sfResultClock.textContent,/پیش‌محاسبهٔ سرور/);
  const used=h.calls.length;h.eval("SF.o.par='tmean';SF.out={};");
  await h.eval("sfRunAuto()");
  assert.equal(h.calls.length,used);assert.equal(h.eval("SF.out.auto.releaseMode"),"paired");
  assert.equal(h.eval("SF.out.auto.T[0].pts.length"),143);
});
test("canonical app keeps real legacy pair and labels it, without using corrected math",async()=>{
  const h=create({...snapshot,...versioned,[index.packs.tmean.name]:undefined});
  await h.eval("sfRunAuto()");
  assert.equal(h.eval("SF.usePairedMethod"),false);
  assert.equal(h.eval("SF.out.auto.releaseMode"),"legacy");
  assert.match(h.e.sfResultClock.textContent,/نسخهٔ قبلی سرور/);assert.equal(h.eval("SF.models.size"),0);
});
test("canonical app neither substitutes a different issue nor silently starts training",async()=>{
  const h=create({...snapshot,...versioned,[index.packs.tmean.name]:undefined,"sfc_result_tmean.json":undefined});
  h.eval("sfTrain=()=>{throw new Error('must not start training');}");
  await h.eval("sfRunAuto()");
  assert.equal(h.eval("SF.out.auto"),undefined);assert.match(h.e.sfStatus.textContent,/هر دو فایل/);
  assert.equal(h.eval("SF.models.size"),0);assert.equal(h.e.sfPar.disabled,false);
});
test("legacy daily publisher's noPre signal keeps existing method and does not request versioned files",async()=>{
  const h=create({...snapshot,...versioned});
  await h.eval("SF.noPre=true;sfLoad();");
  assert.equal(h.eval("SF.usePairedMethod"),false);
  assert.equal(h.calls.includes(pointer),false);
});
test("separate reviewed builder may opt into corrected methods without activating a write",async()=>{
  const h=create({...snapshot,...versioned});
  await h.eval("SF.noPre=true;SF.reviewCalendar=true;sfLoad();");
  assert.equal(h.eval("SF.usePairedMethod"),true);assert.equal(h.calls.includes(pointer),false);
});
