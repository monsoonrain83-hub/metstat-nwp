"""Produce ablation reviews without moving the full candidate or production clock."""
from pathlib import Path

home=Path(__file__).resolve().parent
old=(home.parent/'ship'/'ms_seasonal_source_clock_d99b20c25c1ea422.js').read_text(encoding='utf-8')
full=(home/'candidate-review-only.js').read_text(encoding='utf-8')

def take(source: str,a: str,b: str) -> str:
    """Select an anchored JavaScript fragment for isolated A/B diagnostics."""
    start=source.index(a)
    return source[start:source.index(b,start)]

# Calendar-only: retain old rainfall aggregation for ERA5, but use the new
# calendar/mean intersection for climate indices, and mean temperature.
legacy=take(old,'function sfG2P(','function sfB64(').replace('function sfG2P(','function sfG2PLegacy(',1)
calendar=full.replace('function sfB64(',legacy+'function sfB64(',1).replace(
    'return sfG2P(g,E.g0,CA.db.NM,mode);',
    'return mode==="total"?sfG2PLegacy(g,E.g0,CA.db.NM):sfG2P(g,E.g0,CA.db.NM,mode);',1)
# Precipitation-only: use the old calendar/logic for every calculation except
# the exact-calendar partition and total-preserving ERA5 rainfall conversion.
block=take(full,'const SF_INPUT_METHOD=','function sfB64(')
precip=old.replace(take(old,'function sfG2P(','function sfB64('),block+legacy,1)
precip=precip.replace('function sfG2P(arr,g0,NMX,mode="mean"){','function sfG2P(arr,g0,NMX,mode="mean"){\n  if(mode!=="total") return sfG2PLegacy(arr,g0,NMX);',1)
precip=precip.replace('return sfG2P(g,E.g0,CA.db.NM);','return sfG2P(g,E.g0,CA.db.NM,sc===10?"total":"mean");',1)
for label,code in [('calendar-only',calendar),('precip-only',precip)]:
    (home/f'{label}.js').write_text(code,encoding='utf-8')
