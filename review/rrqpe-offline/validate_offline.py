"""Build synthetic data and run the actual NOAA parser, cache and renderer offline."""
import json,sys,tempfile
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
import numpy as np
from netCDF4 import Dataset
from PIL import Image
from rrqpe_ingest import main

def fixture(path,sample,number):
    with Dataset(path,'w',format='NETCDF4') as ds:
        ds.title='RRQPE_INST_GLB'
        ds.time_coverage_start=sample.strftime('%Y-%m-%dT%H:%M:%SZ')
        ds.createDimension('lat',6501); ds.createDimension('lon',18000)
        dims=('lat','lon')
        opts={'zlib':True,'complevel':1,'chunksizes':(250,250)}
        rain=ds.createVariable('RRQPE','i2',dims,fill_value=-32768,**opts)
        rain.units='mm/h'; rain.scale_factor=np.float32(.1)
        rain.set_auto_maskandscale(False)
        flags=ds.createVariable('DQF','u1',dims,fill_value=3,**opts)
        source=np.zeros((2500,2750),dtype=np.int16)
        source[1000:1500,950:1600]=number*40
        rain[500:3000,10250:13000]=source
        flags[500:3000,10250:13000]=0

def deny_network(event,args):
    if event.startswith('socket.'):
        raise RuntimeError('offline fixture attempted network access')

def run():
    sys.addaudithook(deny_network)
    stamp=lambda t:t.strftime('%Y%m%d%H%M%S')+'0'
    t0=datetime(2026,12,13,17,30,tzinfo=timezone.utc)
    delta=timedelta(minutes=10)
    refs=[t0,t0+delta,t0+delta*2]
    with tempfile.TemporaryDirectory(prefix='rrqpe-synthetic-') as td:
        folder=Path(td); file_of={}; key_of={}
        for idx,t in enumerate(refs,1):
            b=f'RRQPE-INST-GLB-5_v1r1_blend_s{stamp(t)}_e{stamp(t+delta)}_c{stamp(t+delta*2)}.nc'
            key=f'BLEND/RainRate-Blend-INST/{t:%Y/%m/%d/%H}/'+b
            f=folder/b
            fixture(f,t,idx)
            file_of[key]=f; key_of[t]=key
        reports=[]
        for i,window in enumerate((refs[:2],refs[1:]),1):
            out=folder/f'staged{i}'; state={}
            with patch('rrqpe_ingest.newest_keys',return_value=[(key_of[t],t) for t in window]),patch('rrqpe_ingest.fetch_official',side_effect=lambda key:file_of[key].read_bytes()):
                main(['--out',str(out),'--frames','2','--steps','0','--cache-dir',str(folder/'crop-cache')],state)
            frames=json.loads((out/'manifest.json').read_text())['frames']
            assert [x['t'] for x in frames]==[t.isoformat() for t in window]
            assert len(frames)==2 and all(x['fc']==0 for x in frames)
            for frame in frames:
                with Image.open(out/frame['file']) as im:
                    im.load()
                    assert (im.format,im.size,im.mode)==('PNG',(1100,1308),'RGBA')
                    assert im.getchannel('A').getextrema()==(0,225),'rain should be visible and transparent outside'
            assert state['publish_accepted'] is None and state['public_verified'] is None
            assert state['noaa_latest']==state['staged_latest']==window[-1].isoformat()
            reports.append(state)
        assert [(s['downloads'],s['cache_hits']) for s in reports]==[(2,0),(1,1)]
        overlap=refs[1].strftime('rr_%Y%m%d%H%M.png')
        hashes=[sha256((folder/f'staged{i}'/overlap).read_bytes()).hexdigest() for i in (1,2)]
        assert hashes[0]==hashes[1]
        print(json.dumps({'offline':True,'fixture':'synthetic','reports':reports,'overlap_image_hash':hashes[0]},sort_keys=True))
if __name__=='__main__':run()
