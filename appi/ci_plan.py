"""Pure IFS-only scheduler gate. No live network or writes in this module."""
from datetime import datetime,timezone
from manifest import parse
from catalog_bridge import validated_entry
import re
REQUIRED_MODELS=('ecmwf','ecmwf9')
PIDS=('appiaq24','appipm24','appidust24','appiper72')
REGIONS=('iran','me','eu')
def select(catalog,model=None):
 if model is not None and model not in REQUIRED_MODELS:raise ValueError('unsupported exact model scope')
 requested=REQUIRED_MODELS if model is None else (model,)
 models=catalog.get('models',{})
 runs=[models.get(m,{}).get('run')for m in requested]
 if not runs[0] or any(r!=runs[0] for r in runs):return {'status':'wait_for_aligned_IFS_runs'}
 run=runs[0]
 try:init=datetime.strptime(run,'%Y%m%d%H').replace(tzinfo=timezone.utc)
 except (ValueError,TypeError):return {'status':'invalid_IFS_run'}
 if init.hour not in (0,6,12,18):return {'status':'invalid_IFS_cycle'}
 # Check completeness of the exact current APPI package, not only count.
 expect={(m,r,p,d)for m in requested for r in REGIONS for p in PIDS for d in ([72]if p=='appiper72' else [24,48,72])}
 have=set()
 for x in catalog.get('items',[]):
  if x.get('run')!=run or not isinstance(x.get('appi'),dict):continue
  try:m,p,r,rid,v,s=validated_entry(x['appi'])
  except (ValueError,KeyError,TypeError):continue
  expected_path=f'{m}/{rid}/{r}/{p}_{v}.'+('webp' if r=='me' else 'png')
  if (x.get('m'),x.get('p'),x.get('r'),x.get('run'),x.get('v'),x.get('s'))!=(m,p,r,rid,v,s) or not re.fullmatch('[a-f0-9]{64}',x['appi'].get('file_sha256','')) or x.get('f') not in ('data/appi/'+expected_path,'data/nwp/'+expected_path):continue
  have.add((m,r,p,s))
 if expect<=have:return {'status':'already_complete','run':run,'maps':len(expect)}
 cam=init.replace(hour=(init.hour//12)*12)
 return {'status':'build','run':run,'ifs_cycle':init.isoformat(),'cams_cycle':cam.isoformat(),'expected_maps':len(expect),**({'model':model} if model else {})}
