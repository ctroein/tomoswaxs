"""Bounded CT line integrals at acquired SWAXS positions and angles."""
import base64
from io import BytesIO
import json
import numpy as np
from scipy.ndimage import map_coordinates
from PIL import Image

from .registration import image_to_sample,sample_to_laboratory,transverse_positions,angles
from ..volume.source import ImportCancelled


def geometry_key(mapping):
    keys=('model','angle_sign','axis_x_um','axis_z_um','sample_to_stage_deg','sample_reflect_x')
    geometry={key:mapping[key] for key in keys}
    if mapping['model']=='manual':
        for axis in 'xy':
            geometry[axis+'_sign']=mapping[axis+'_sign']
            geometry[axis+'_offset']=round(mapping[f'reference_{axis}_um']-mapping[axis+'_sign']*mapping[axis+'_origin'],10)
    else:
        for axis in 'xy':geometry[axis+'_offset']=round(mapping[f'reference_{axis}_um']+mapping[f'beam_shift_{axis}_um'],10)
        geometry['motors']=mapping['motors']
    return json.dumps(geometry,sort_keys=True)


class Cancellation:
    def __init__(self,stale):self.stale=stale
    def is_set(self):return self.stale()


def project_ct(volume,scan,mapping,axis,cancel):
    """Integrate raw CT values × µm along fixed-lab beam rays, at preview resolution.

    Use a full-volume, independently budgeted preview, never the displayed crop,
    slab, camera or transfer function. Midpoint sampling integrates voxel cells.
    """
    to_sample=image_to_sample(mapping,axis)
    xs,ys=transverse_positions(scan,mapping);xs=xs.reshape(scan.index.shape)/1000;ys=ys.reshape(scan.index.shape)/1000
    turns=angles(scan,mapping)
    result=np.zeros(scan.index.shape,dtype=np.float32)
    for row in range(scan.index.shape[0]):
        if cancel.is_set():raise ImportCancelled('CT map changed.')
        inverse=np.linalg.inv(sample_to_laboratory(mapping,scan,float(turns[row]),[-xs[row,0],-ys[row,0],0.])@to_sample)
        # A row shares an angle but may have individually recorded Y positions.
        for start in range(0,scan.index.shape[1],64):
            if cancel.is_set():raise ImportCancelled('CT map changed.')
            end=min(start+64,scan.index.shape[1])
            delta=np.column_stack([xs[row,start:end]-xs[row,0],ys[row,start:end]-ys[row,0],np.zeros(end-start)])
            origins=inverse[:3,3]+delta@inverse[:3,:3].T
            directions=np.broadcast_to(inverse[:3,2],origins.shape)
            result[row,start:end]=integrate_rays(volume,origins,directions)
    return result


def projection_support(volume,scan,mapping,axis):
    """Geometric CT coverage of acquired rays, independent of intensity."""
    xs,ys=transverse_positions(scan,mapping)
    xs=xs.reshape(scan.index.shape)/1000;ys=ys.reshape(scan.index.shape)/1000
    low=volume.origin-volume.spacing/2
    high=low+np.array(volume.values.shape[::-1])*volume.spacing
    support=np.zeros(scan.index.shape,dtype=bool)
    for row,turn in enumerate(angles(scan,mapping)):
        inverse=np.linalg.inv(sample_to_laboratory(mapping,scan,float(turn),[-xs[row,0],-ys[row,0],0.])@image_to_sample(mapping,axis))
        delta=np.column_stack([xs[row]-xs[row,0],ys[row]-ys[row,0],np.zeros(len(xs[row]))])
        origins=inverse[:3,3]+delta@inverse[:3,:3].T
        direction=inverse[:3,2];parallel=np.abs(direction)<1e-12
        safe=np.where(parallel,1.,direction)
        a=(low-origins)/safe;b=(high-origins)/safe
        near=np.max(np.where(parallel,-np.inf,np.minimum(a,b)),axis=1)
        far=np.min(np.where(parallel,np.inf,np.maximum(a,b)),axis=1)
        support[row]=(far>near)&~np.any(parallel&((origins<low)|(origins>high)),axis=1)
    return support


def integrate_rays(volume,origins,directions):
    data=volume.values;spacing=np.asarray(volume.spacing);origin=np.asarray(volume.origin)
    shape=np.asarray(data.shape[::-1]);low=origin-spacing/2;high=origin+(shape-.5)*spacing
    parallel=np.abs(directions)<1e-12
    outside=np.any(parallel & ((origins<low)|(origins>high)),axis=1)
    safe=np.where(parallel,1.,directions)
    a=(low-origins)/safe;b=(high-origins)/safe
    near=np.max(np.where(parallel,-np.inf,np.minimum(a,b)),axis=1)
    far=np.min(np.where(parallel,np.inf,np.maximum(a,b)),axis=1)
    length=np.maximum(0,far-near);valid=(~outside)&(length>0)
    result=np.zeros(len(origins),dtype=np.float32)
    if not valid.any():return result
    counts=np.maximum(1,np.minimum(4096,np.ceil(length[valid]/spacing.min()).astype(int)))
    steps=length[valid]/counts;n=int(counts.max());indices=np.arange(n)
    t=near[valid,None]+(indices+.5)*steps[:,None]
    points=origins[valid,:,None]+directions[valid,:,None]*t[:,None,:]
    coords=(points-origin[None,:,None])/spacing[None,:,None]
    coords=np.clip(coords,0,shape[None,:,None]-1)
    samples=map_coordinates(data,coords.transpose(1,0,2)[::-1],order=1,mode='nearest',prefilter=False,output=np.float32)
    samples=np.where(indices[None,:]<counts[:,None],samples,0.)
    result[valid]=samples.sum(axis=1,dtype=np.float64)*steps*1000
    return result


def display_range(values):
    finite=np.asarray(values)[np.isfinite(values)]
    if not finite.size:return 0.,1.
    low,high=map(float,np.percentile(finite,[1,99]))
    if high<=low:low,high=float(finite.min()),float(finite.max())
    if high<=low:low=min(0.,low);high=max(low+1.,high)
    return low,high


def composite_image(swaxs,ct,x,y,swaxs_range,ct_range):
    """Lossless RGB display; original scalar arrays remain available for hover."""
    normal=lambda a,r:np.clip((a-r[0])/(r[1]-r[0]),0,1)
    green=normal(swaxs,swaxs_range);magenta=normal(ct,ct_range)
    valid=np.isfinite(swaxs)&np.isfinite(ct)
    rgb=np.nan_to_num(np.stack([magenta,green,magenta],axis=-1))
    rgb=np.asarray(np.rint(rgb*255),dtype=np.uint8)
    # Missing measurements are visibly distinct from measured zero (black).
    checker=np.where(np.indices(valid.shape).sum(axis=0)%2,72,48).astype(np.uint8)
    rgb[~valid]=checker[~valid,None]
    if y[-1]>y[0]:rgb=rgb[::-1]
    if x[-1]<x[0]:rgb=rgb[:,::-1]
    image=Image.fromarray(np.ascontiguousarray(rgb))
    # SVG image scaling interpolates very small scan grids. Expand cells with
    # nearest-neighbour sampling so exports retain the map's discrete bins.
    width=image.width*max(1,int(np.ceil(1024/image.width)))
    height=image.height*max(1,int(np.ceil(1024/image.height)))
    if image.size!=(width,height):image=image.resize((width,height),Image.Resampling.NEAREST)
    buffer=BytesIO();image.save(buffer,format='PNG')
    dx=abs(float(x[1]-x[0])) if len(x)>1 else 1.
    dy=abs(float(y[1]-y[0])) if len(y)>1 else 1.
    return dict(source='data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode(),
                xref='x',yref='y',x=float(min(x)-dx/2),y=float(max(y)+dy/2),
                sizex=float(max(x)-min(x)+dx),sizey=float(max(y)-min(y)+dy),
                sizing='stretch',layer='below',xanchor='left',yanchor='top')
