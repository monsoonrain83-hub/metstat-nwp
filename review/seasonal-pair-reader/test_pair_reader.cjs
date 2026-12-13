"use strict";
const assert=require("node:assert/strict"), fs=require("node:fs"), path=require("node:path");
const {createHash}=require("node:crypto"),{test}=require("node:test");
const {create,POINTER}=require("./seasonal_pair_reader.js");
const root=path.dirname(__dirname), data=path.join(root,"science","versioned-local"), legacy=path.join(root,"production-inputs");
const pointer=JSON.parse(fs.readFileSync(path.join(data,POINTER),"utf-8"));
const issue=Date.parse(pointer.issued), tuple={issue,tNow:pointer.t_now};
const hash=b=>createHash("sha256").update(b).digest("hex");
const time=Date.parse("2026-12-13T05:47:00Z");
const mapping=Object.fromEntries([POINTER,...Object.values(pointer.packs).map(x=>x.name)].map(n=>[n,fs.readFileSync(path.join(data,n))]));
for(const n of ["sfc_result_prcp.json","sfc_result_tmean.json"])mapping[n]=fs.readFileSync(path.join(legacy,n));
function env(updated={}, millis=time){
  let m={...mapping,...updated},now=millis;
  const names=[];
  const client=create({now:()=>now,hash:async b=>hash(b),read:async(name,cap)=>{
    names.push(name);const v=m[name];if(!(v instanceof Uint8Array)||v.length>cap)throw new Error("404/size");
    return new Uint8Array(v);
  }});
  return {client,names,m,add(ms){now+=ms;}};
}
const json=x=>Buffer.from(JSON.stringify(x));
const temps=pointer.packs.tmean.name;
const rain=pointer.packs.prcp.name;
function tailEdit(raw){const next=Buffer.from(raw);next[next.length-3]=32;return next;}
function variant(par,modify){
  const p=JSON.parse(mapping[pointer.packs[par].name]);modify(p);
  const b=json(p),digest=hash(b), desc={name:"sfcov1_"+par+"_"+digest.slice(0,20)+".json",bytes:b.length,sha256:digest};
  const manifest=structuredClone(pointer);manifest.packs[par]=desc;
  return {[POINTER]:json(manifest),[desc.name]:b};
}
test("actual corrected precipitation and temperature verified together",async()=>{
  const e=env();const pair=await e.client(tuple);
  assert.equal(pair.mode,"paired");assert.equal(pair.packs.prcp.T.length,5);assert.equal(pair.packs.tmean.T.length,5);
  assert.equal(pair.packs.prcp.input_method,"persian-calendar-overlap-v1");
  assert.deepEqual(e.names,[POINTER,rain,temps]);
});
test("actual complete legacy pair when the new pointer isn't present",async()=>{
  const e=env({[POINTER]:undefined});const pair=await e.client(tuple);
  assert.equal(pair.mode,"legacy");assert.equal(pair.version,null);
  assert.equal(pair.packs.prcp.input_method,undefined);assert.equal(pair.packs.tmean.input_method,undefined);
});
for(const [label, edits] of [
 ["missing temperature", {[temps]:undefined}],
 ["corrupt same-size temperature", {[temps]:tailEdit(mapping[temps])}],
 ["wrong horizon",variant("prcp",x=>{x.T[4].t++;})],
 ["wrong forecast issue",variant("tmean",x=>{x.issued="2026-12-07T00:00:00Z";})],
 ["wrong legacy method in new lane",variant("tmean",x=>{delete x.input_method;})],
 ["nonfinite point despite its matching digest",variant("tmean",x=>{x.T[0].pts[0].mean=null;})],
 ["incorrect ensemble mean despite the matching digest",variant("prcp",x=>{x.T[1].pts[10].mean+=12;})],
 ["wrong dynamic label in index", {[POINTER]:json({...pointer,months:[1052,1053,1054,1055,1056]})}],
 ["unsafe name in index", {[POINTER]:json({...pointer,packs:{...pointer.packs,tmean:{...pointer.packs.tmean,name:"../elsewhere.json"}}})}],
 ["new file built in the future",variant("tmean",x=>{x.built="2026-12-13T06:07:00Z";})],
]){
  test("no mix on "+label,async()=>{
    const e=env(edits);const pair=await e.client(tuple);
    assert.equal(pair.mode,"legacy");
    assert.equal(pair.packs.prcp.input_method,undefined);assert.equal(pair.packs.tmean.input_method,undefined);
    assert.ok(!e.names.includes("../elsewhere.json"));
  });
}
test("a broken new pair does not evict verified in-memory pair",async()=>{
  const e=env();const a=await e.client(tuple);e.add(121e3);e.m[temps]=undefined;
  const b=await e.client(tuple);assert.equal(a,b);assert.equal(b.mode,"paired");
  assert.ok(!e.names.includes("sfc_result_prcp.json"));
});
test("different calendar generation of legacy temperature rejects fallback",async()=>{
  const t=JSON.parse(mapping["sfc_result_tmean.json"]);t.issued="2026-12-07T00:00:00Z";
  const e=env({[POINTER]:undefined,"sfc_result_tmean.json":json(t)});
  assert.equal(await e.client(tuple),null);
});
test("missing two sources does not provide any subset",async()=>{
  const e=env({[temps]:undefined,"sfc_result_prcp.json":undefined});
  assert.equal(await e.client(tuple),null);
});
test("both expected components use identical request for concurrent callers",async()=>{
  const e=env();const [a,b]=await Promise.all([e.client(tuple),e.client(tuple)]);
  assert.equal(a,b);assert.equal(a.mode,"paired");assert.equal(e.names.length,3);
});
test("does not serve an expired pair even when previous objects remain",async()=>{
 const e=env();assert.equal((await e.client(tuple)).mode,"paired");e.add(41*3600000);
 assert.equal(await e.client(tuple),null);
});
