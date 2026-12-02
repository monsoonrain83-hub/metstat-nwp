"""Verify actual CPC ensemble anomaly files; render locally, never upload."""
import hashlib
import json
import tempfile
from pathlib import Path
from datetime import datetime,timezone
import numpy as np
from netCDF4 import Dataset
import lr_maps as L

def main():
    folder=L.find_dir('ENSMEAN')
    assert folder and folder.rstrip('/').split('/')[-1].upper()=='ENSMEAN'
    import re
    dirs=sorted(x for x in L.links(folder) if re.fullmatch(r'\d{10}/',x))
    assert dirs
    sub=dirs[-1];ym=sub[:6];year=int(ym[:4]);month=int(ym[4:6])
    assert not L.too_old(sub[:10])
    files=L.links(folder+sub)
    rows=[]
    with tempfile.TemporaryDirectory() as td:
        for var in ('prate','tmp2m'):
            name=L.anomaly_file(files,var,ym,'nmme','ENSMEAN')
            raw=L.get(folder+sub+name,True)
            assert 0<len(raw)<=24*1048576
            p=Path(td)/name;p.write_bytes(raw)
            with Dataset(p) as ds:
                target=next(v for k,v in ds.variables.items() if k.lower() in ('target','lead'))
                coord=np.asarray(target[:],float).ravel().tolist()
                units=getattr(target,'units','')
                calendar=getattr(target,'calendar','standard')
            print(json.dumps({'target_units':units,'target_values':coord,'calendar':calendar,'file':name}),flush=True)
            data,lon,lat,offs,field_units=L.read_nc(p,var,year,month)
            assert len(offs)==data.shape[0] and offs==sorted(set(offs)) and all(0<=v<=12 for v in offs)
            assert np.isfinite(data).mean()>=.5
            rows.append({'variable':var,'file':name,'sha256':hashlib.sha256(raw).hexdigest(),'target_values':coord,'target_units':units,'calendar':calendar,'offsets':offs,'valid_months':['%04d%02d'%L.month_add(year,month,k) for k in offs],'field_units':field_units,'shape':list(data.shape)})
    class LocalSink:
        def __init__(self):self.files=[];self.calls=[]
        def call(self,action,js=None):self.calls.append((action,js));return {'ok':True}
        def put(self,m,r,f,data,meta):
            assert m=='nmme' and len(data)>0 and data[:4]==b'RIFF'
            self.files.append((r,f,meta['s']))
        def wait(self):pass
    sink=LocalSink()
    n=L.run_model(sink,'nmme',None,None)
    assert n==len(sink.files)>0
    for run,filename,offset in sink.files:
        assert run[:6]==ym and filename.endswith('%04d%02d0100.webp'%L.month_add(year,month,offset))
    print(json.dumps({'source':folder+sub,'run':sub[:10],'fields':rows,'rendered':n,'local_only':True},indent=2,allow_nan=False))
if __name__=='__main__':main()
