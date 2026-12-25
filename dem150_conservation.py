"""Offline reference: static correction preserves each regular source-cell/donor coefficient.

No production imports or I/O. Preconditions: one finite, nonnegative source field
(or co-located rain/snow pair), bilinear centre-sampled source grid; no clipping or
dynamic nodata/blend after interpolation. Projection preserves legacy corrected
volume on output footprint, not necessarily the raw native volume.
"""
import math,time
import numpy as np
from scipy.sparse import csr_matrix,kron,coo_matrix,diags
from scipy.sparse.linalg import lsmr

def edges(v):
    v=np.asarray(v,dtype=np.float64)
    return np.r_[v[0]-(v[1]-v[0])/2,(v[:-1]+v[1:])/2,v[-1]+(v[-1]-v[-2])/2]

def axis_overlaps(fine, coarse, latitude=False):
    f=np.asarray(fine,np.float64); flipped=f[0]>f[-1]
    if flipped:f=f[::-1]
    e=edges(f);c=edges(coarse)
    l=np.maximum(c[:-1,None],e[:-1]);h=np.minimum(c[1:,None],e[1:])
    a=(np.sin(np.deg2rad(h))-np.sin(np.deg2rad(l))) if latitude else np.deg2rad(h-l)
    a=np.where(h>l,a,0)
    return csr_matrix(a[:,::-1] if flipped else a)

def geometry(lon,lat,dx,dy,lo0,la0,source_shape):
    for v in (lon,lat):
        v=np.asarray(v)
        if v.ndim!=1 or len(v)<2 or not np.isfinite(v).all() or not np.allclose(np.diff(v),v[1]-v[0],rtol=1e-8,atol=1e-12) or v[1]==v[0]:raise ValueError('non-regular output geometry')
    if not (.05<=dx<=1. and .05<=dy<=1.) or not np.isfinite([lo0,la0]).all():raise ValueError('unsupported source spacing')
    x0,x1=math.floor((min(lon)-lo0)/dx)-1,math.ceil((max(lon)-lo0)/dx)+1
    y0,y1=math.floor((min(lat)-la0)/dy)-1,math.ceil((max(lat)-la0)/dy)+1
    if min(x0,y0)<0 or x1>=source_shape[1] or y1>=source_shape[0]:raise ValueError('source edge/wrap unsupported')
    xs=lo0+dx*np.arange(x0,x1+1);ys=la0+dy*np.arange(y0,y1+1)
    if len(xs)*len(ys)>60000 or len(xs)*len(lon)+len(ys)*len(lat)>3_000_000:raise ValueError('axis memory cap')
    return xs,ys,axis_overlaps(lon,xs),axis_overlaps(lat,ys,True)

def project(legacy,initial,mask,lon,lat,*,dx,dy,lo0,la0,source_shape,maxiter=600,max_overlap=1_000_000,max_coeff=4_000_000,eps=1e-4):
    t=time.perf_counter()
    if not isinstance(maxiter,int) or not 1<=maxiter<=600 or not math.isfinite(eps) or not 0<eps<=1e-4:raise ValueError("solver budget/tolerance")
    if not 1<=max_overlap<=1_000_000 or not 1<=max_coeff<=4_000_000:raise ValueError("memory cap cannot be elevated")
    if len(source_shape)!=2 or any(not isinstance(i,int) or i<2 for i in source_shape) or math.prod(source_shape)>20_000_000:raise ValueError("source shape budget")
    f0=np.asarray(legacy)
    f1=np.asarray(initial)
    if f0.dtype!=np.float32 or f1.dtype!=np.float32 or mask.dtype!=np.bool_:raise ValueError('exact float32/mask required')
    if f0.shape!=f1.shape or f0.shape!=mask.shape or f0.shape!=(len(lat),len(lon)) or f0.size>700000 or mask.sum()==0:raise ValueError('shape/support')
    if not np.isfinite(f0).all() or not np.isfinite(f1).all() or f0.min()<=0 or f1.min()<=0 or not np.array_equal(f0[~mask],f1[~mask]):raise ValueError('initial finite positive and outside invariant')
    xs,ys,wx,wy=geometry(lon,lat,dx,dy,lo0,la0,source_shape)
    if wx.nnz*wy.nnz>max_overlap or 4*wx.nnz*wy.nnz>max_coeff:raise ValueError('conservative sparse construction cap')
    support=mask.ravel()
    W=kron(wy,wx,format='csr')[:,support].tocoo()
    X,Y=np.meshgrid(lon,lat)
    fx=(X.ravel()[support]-lo0)/dx;fy=(Y.ravel()[support]-la0)/dy
    ix=np.floor(fx).astype(np.int64);iy=np.floor(fy).astype(np.int64);u=fx-ix;v=fy-iy
    if ix.min()<0 or ix.max()+1>=source_shape[1] or iy.min()<0 or iy.max()+1>=source_shape[0]:raise ValueError('interpolation donor outside')
    n=source_shape[0]*source_shape[1]
    rowkeys=[];cols=[];vals=[]
    for a,b,w in [(0,0,(1-u)*(1-v)),(1,0,u*(1-v)),(0,1,(1-u)*v),(1,1,u*v)]:
        donor=(iy+b)*source_shape[1]+ix+a
        values=W.data*w[W.col];good=values>0
        rowkeys.append(W.row[good].astype(np.int64)*n+donor[W.col[good]])
        cols.append(W.col[good]);vals.append(values[good])
    key=np.concatenate(rowkeys);unique,row=np.unique(key,return_inverse=True)
    B=coo_matrix((np.concatenate(vals),(row,np.concatenate(cols))),shape=(len(unique),int(support.sum()))).tocsr()
    del key,row,rowkeys,cols,vals,W,X,Y
    rs=np.asarray(B.sum(1)).ravel()
    if not np.isfinite(rs).all() or rs.min()<=0:raise ValueError('empty constraint')
    B=diags(1./rs)@B
    delta=f1.ravel()[support].astype(np.float64)-f0.ravel()[support]
    fit=lsmr(B.T,delta,atol=1e-11,btol=1e-11,maxiter=maxiter)
    corrected=delta-B.T@fit[0]
    if not np.isfinite(corrected).all():raise ValueError('nonfinite solver output')
    base=f0.ravel()[support].astype(np.float64)
    # Uniform scalar shrink preserves linear constraints. Stay within the mathematical
    # positive factor envelope [.5/2,2/.5], not per-pixel clamp.
    low,high=.25,4.0
    if min(f0.min(),f1.min())<low or max(f0.max(),f1.max())>high:raise ValueError("legacy or initial factor outside formula envelope")
    alpha=1.
    if (corrected>0).any():alpha=min(alpha,float(np.min((high-base[corrected>0])/corrected[corrected>0])))
    if (corrected<0).any():alpha=min(alpha,float(np.min((low-base[corrected<0])/corrected[corrected<0])))
    if alpha<0 or not math.isfinite(alpha):raise ValueError('invalid shrink')
    # Global clamp of the scalar only; zero shrink means no benefit, fail closed.
    alpha=max(0.,min(1.,alpha))
    if alpha==0:raise ValueError('zero retained factor adjustment under bound')
    out=np.array(f0,copy=True,order="C");out.ravel()[support]=(base+alpha*corrected).astype(np.float32)
    final=out.ravel()[support].astype(np.float64)-base
    residual=float(np.max(np.abs(B@final)))
    if residual>eps or not np.isfinite(residual) or not np.isfinite(out).all() or out.min()<low or out.max()>high or not np.array_equal(out[~mask],f0[~mask]):raise ValueError(f'fail-closed residual/positivity/outside: {residual:g}')
    return out,{'rows':B.shape[0],'nnz':B.nnz,'solver_status':int(fit[1]),'iterations':int(fit[2]),'float32_residual_max':residual,
                'factor_range':[float(out.min()),float(out.max())],'allowed_range':[low,high],'alpha':alpha,
                'retained_fraction':float(np.mean(abs(final))/max(np.mean(abs(delta)),1e-30)),
                'applied':bool(np.any(final!=0)), 'elapsed_sec':time.perf_counter()-t},(xs,ys,wx,wy)
