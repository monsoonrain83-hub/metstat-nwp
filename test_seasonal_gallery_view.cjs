const assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs");
const src=fs.readFileSync(__dirname+"/seasonal_gallery_view.js","utf8");
function fixture(breakMode){
 const box={replaceChildren(){this.image=null},querySelector(){return this.image}};
 const context={LANG:"en",sfMonLab:t=>"Month "+t,document:{getElementById:()=>box},window:{},SF:{
   out:{auto:{T:[{t:42},{t:43}]}},views:{},view:{mode:"auto",ti:0,kind:"c"},o:{par:"prcp"},
   cards:new Map([["old",true]]),mapBusy:breakMode==="busy",mapPend:false}};
 context.sfShowMap=async ()=>{
  if(breakMode==="missing")return;
  const v=context.SF.view, proof={...v,par:context.SF.o.par,lang:context.LANG,title:"Month "+context.SF.out.auto.T[v.ti].t,png:`data:image/png;${v.ti}/${v.kind}`};
  if(breakMode==="wrongtitle")proof.title="Wrong";
  context.window.__metstatGalleryProof.push(proof);box.image={src:proof.png};
 };
 return {context, render:vm.runInNewContext(src,context)};
}
(async()=>{
 let f=fixture(); assert.equal(await f.render([1,"m10",43,"prcp","en"]),"data:image/png;1/m10");
 assert.equal(f.context.SF.view, f.context.SF.views.auto);
 assert.equal(f.context.SF.cards.size,0);
 for(const err of ["missing","wrongtitle","busy"])await assert.rejects(fixture(err).render([1,"c",43,"prcp","en"]));
 await assert.rejects(fixture().render([1,"c",42,"prcp","en"]));
 await assert.rejects(fixture().render([1,"c",43,"tmean","en"]));
 console.log("Seasonal render tests passed");
})().catch(e=>{console.error(e);process.exitCode=1});
