"""Bounded full-sample context for the depth diagram, separate from 3D detail."""
import asyncio
import logging
import math
import threading

import numpy as np

from .volumes import ImportCancelled


OVERVIEW_MIB=16
MAX_POINTS=32_768
WIDTH,HEIGHT=130,20


def overview_level(source):
    options=source.level_options(OVERVIEW_MIB)
    # Prefer L4 where available, without assuming its physical scale or size.
    return next((o['level'] for o in options[4:]+options[:4] if o['fits']),'auto')


def object_cloud(volume,threshold,cancel):
    if cancel.is_set():raise ImportCancelled('Overview superseded.')
    mask=np.isfinite(volume.values) & (volume.values>threshold)
    factor=max(1,math.ceil((np.count_nonzero(mask)/MAX_POINTS)**(1/3)))
    while True:
        shape=np.array(mask.shape)
        padded=np.pad(mask,tuple((0,int(-n%factor)) for n in shape))
        z,y,x=np.array(padded.shape)//factor
        occupied=padded.reshape(z,factor,y,factor,x,factor).any(axis=(1,3,5))
        if np.count_nonzero(occupied)<=MAX_POINTS:break
        factor*=2
        if cancel.is_set():raise ImportCancelled('Overview superseded.')
    starts=np.argwhere(occupied)[:,::-1]*factor
    widths=np.minimum(factor,np.array(mask.shape[::-1])-starts)
    points=volume.origin+(starts+(widths-1)/2)*volume.spacing
    return points,np.asarray(volume.spacing)*factor/2


def spread(mask,radius,axis):
    radius=min(mask.shape[axis],max(0,int(radius)))
    if not radius:return mask
    pads=[(0,0)]*2;pads[axis]=(radius,radius)
    summed=np.cumsum(np.pad(mask,pads),axis=axis,dtype=np.int32)
    shape=list(summed.shape);shape[axis]=1
    summed=np.concatenate([np.zeros(shape,dtype=np.int32),summed],axis=axis)
    indices=np.arange(mask.shape[axis])
    return np.take(summed,indices+2*radius+1,axis=axis)>np.take(summed,indices,axis=axis)


class DiagramData:
    def __init__(self,app):
        self.app=app;self._task=None;self._cancel=None;self._epoch=0
        self._desired=None;self._pending=None;self._volume=None;self._source=None
        self.cloud=None;self.level=None;self._projection_key=None;self._projection=''

    def close(self,**_):
        self._epoch+=1
        if self._cancel:self._cancel.set()
        self._desired=self._pending=None
        self._volume=self._source=None
        self.cloud=None;self.level=None;self._projection_key=None;self._projection=''

    def request(self,**_):
        app=self.app
        if not app.state.has_volume or app.state.volume_loading:return
        try:loop=asyncio.get_running_loop()
        except RuntimeError:return
        source=app.render_source
        try:low,high=float(app.state.contrast_low),float(app.state.contrast_high)
        except (TypeError,ValueError):return
        if not math.isfinite(low) or not math.isfinite(high) or high<=low:return
        threshold=low+(high-low)*9000/65535
        key=(self._epoch,id(source),app.state.sample_context,threshold)
        if key==self._desired:return
        self._desired=key
        if self._cancel:self._cancel.set()
        self._pending=(key,source,threshold,(low,high))
        if self._task is None or self._task.done():self._task=loop.create_task(self.load())

    async def load(self):
        while self._pending is not None:
            key,source,threshold,contrast=self._pending;self._pending=None
            cancel=self._cancel=threading.Event()
            try:
                volume=self._volume if self._source is source else None
                if volume is None:
                    volume=await asyncio.to_thread(source.preview,OVERVIEW_MIB,cancel,None,overview_level(source),contrast=contrast)
                if key[:3]!=(self._epoch,id(self.app.render_source),self.app.state.sample_context):continue
                # A completed read can serve a newer contrast request too.
                self._volume,self._source=volume,source
                if cancel.is_set() or key!=self._desired:continue
                cloud=await asyncio.to_thread(object_cloud,volume,threshold,cancel)
                if cancel.is_set() or key!=self._desired:continue
                self.cloud,self.level=cloud,volume.level
                self._projection_key=None
                self.app.state.depth_diagram_error=''
                from .depth_diagram import depth_diagram
                self.app.state.depth_diagram_svg=depth_diagram(self.app)
                self.app.state.flush()
            except ImportCancelled:pass
            except asyncio.CancelledError:
                cancel.set();raise
            except Exception as error:
                if key!=self._desired:continue
                logging.getLogger(__name__).exception('Could not load depth-diagram overview')
                self.app.state.depth_diagram_error=f'Object overview unavailable: {error}'
                self.app.state.flush()

    def silhouette(self,bounds,basis,pose,radius):
        if self.cloud is None:return ''
        local_basis=np.round(pose[:3,:3].T@basis,12)
        key=(bounds.tobytes(),local_basis.tobytes(),radius)
        if key==self._projection_key:return self._projection
        points,support=self.cloud
        keep=np.all((points+support>=bounds[:,0]) & (points-support<=bounds[:,1]),axis=1)
        projected=(points[keep]-bounds.mean(axis=1))@local_basis
        half=support@np.abs(local_basis)
        mask=np.zeros((HEIGHT,WIDTH),dtype=bool)
        if len(projected):
            keep=np.all(np.abs(projected)<=radius+half,axis=1)
            indices=np.floor((projected[keep]/(2*radius)+.5)*[WIDTH,HEIGHT]).astype(int)
            indices=np.clip(indices,[0,0],[WIDTH-1,HEIGHT-1])
            mask[HEIGHT-1-indices[:,1],indices[:,0]]=True
            mask=spread(spread(mask,math.ceil(half[0]/(2*radius)*WIDTH),1),math.ceil(half[1]/(2*radius)*HEIGHT),0)
        paths=[]
        for row,values in enumerate(mask):
            edges=np.diff(np.r_[False,values,False].astype(np.int8))
            for start,end in zip(np.flatnonzero(edges==1),np.flatnonzero(edges==-1)):
                width=(end-start)*2
                paths.append(f'M{10+start*2} {8+row*2}h{width}v2h-{width}z')
        self._projection_key=key
        self._projection=(f'<path class="depth-object" d="{"".join(paths)}"><title>Approximate object silhouette (L{self.level})</title></path>' if paths else '')
        return self._projection
