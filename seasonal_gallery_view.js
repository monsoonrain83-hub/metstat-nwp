async ([ti, kind, t, par, lang]) => {
  const box = document.getElementById("sfMapBox");
  const target = SF.out.auto?.T?.[ti];
  if (!box || !target || target.t !== t || SF.o.par !== par ||
      LANG !== lang || !/^(c|mean|skill|m(?:[1-9]|10))$/.test(kind) ||
      SF.mapBusy || SF.mapPend) throw new Error("wrong seasonal render input");
  const view = {mode:"auto", ti, kind};
  SF.view = SF.views.auto = view;
  SF.cards.clear();
  box.replaceChildren();
  window.__metstatGalleryProof = [];
  await sfShowMap();
  const captures = window.__metstatGalleryProof;
  const proof = captures[0];
  if (SF.mapBusy || SF.mapPend || captures.length !== 1 ||
      proof?.mode !== "auto" || proof.ti !== ti || proof.kind !== kind ||
      proof.par !== par || proof.lang !== lang ||
      !proof.title.includes(sfMonLab(t))) throw new Error("seasonal renderer did not emit the requested fresh map");
  const image = box.querySelector(".caImgWrap img");
  if (!image || image.src !== proof.png) throw new Error("rendered map and proof do not match");
  return proof.png;
}
