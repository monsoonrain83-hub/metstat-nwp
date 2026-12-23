// Exact candidate helper. Not loaded on the public site by this test.
function caForecastPngLink(img,title,overlay){
  // Existing canvas already produced this exact PNG; don't re-encode on click
  // or synthesize an asynchronous click after the user's activation is gone.
  const a=document.createElement("a"), name="metstat_"+String(title).replace(/[^\w؀-ۿ]+/g,"_").slice(0,60)+".png";
  a.className=overlay?"mcSave":"btn";
  a.textContent=overlay?"⬇ PNG":CA_T("ذخیره","Save");
  a.title=CA_T("ذخیره PNG","Save PNG");
  a.setAttribute("aria-label",overlay?a.title:CA_T("ذخیرهٔ نقشه PNG","Save map as PNG"));
  const sync=()=>{
    const src=img.getAttribute("src")||"";
    const ready=img.complete&&img.naturalWidth>0&&src.startsWith("data:image/png;base64,iVBORw0KGgo");
    if(ready){ a.setAttribute("href",src); a.setAttribute("download",name); }
    else { a.removeAttribute("href"); a.removeAttribute("download"); }
    a.setAttribute("aria-disabled",String(!ready)); return ready;
  };
  img.addEventListener("load",sync); img.addEventListener("error",sync);
  a.addEventListener("click",e=>{ if(!sync()) e.preventDefault(); });
  sync();
  return a;
}
