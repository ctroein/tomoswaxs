"""Bounded CT projection fields, independent of registration translations."""
from collections import OrderedDict
from itertools import count
import threading

import numpy as np
from scipy.ndimage import gaussian_filter

from .projection import integrate_rays
from .registration import angles, fine_displacement, sample_to_stage, transverse_positions
from ..orientation import sample_rotation
from ..volume.source import ImportCancelled


class ProjectionCache:
    def __init__(self,volume_limit=256*1024**2,profile_limit=32*1024**2):
        self.volume_limit=volume_limit;self.profile_limit=profile_limit
        self._volumes=OrderedDict();self._profiles=OrderedDict();self._serial=count();self._epoch=0
        self._lock=threading.RLock()

    def clear(self):
        with self._lock:
            self._epoch+=1;self._volumes.clear();self._profiles.clear()

    def volume(self,source,budget,cancel,sigma_um=0.):
        key=(id(source),budget,float(sigma_um))
        with self._lock:
            epoch=self._epoch;item=self._volumes.get(key)
            if item is not None:self._volumes.move_to_end(key);return item[1]
        volume=source.preview(budget,cancel,None,'auto')
        if sigma_um:
            from dataclasses import replace
            values=gaussian_filter(volume.values.astype(np.float32,copy=False),sigma_um/(volume.spacing[::-1]*1000))
            volume=replace(volume,values=values)
        if cancel.is_set():raise ImportCancelled('Projection changed.')
        with self._lock:
            existing=self._volumes.get(key)
            if existing is not None:return existing[1]
            volume.projection_token=next(self._serial)
            if epoch==self._epoch:
                self._volumes[key]=(source,volume)
                while sum(v.values.nbytes for _,v in self._volumes.values())>self.volume_limit and len(self._volumes)>1:
                    self._volumes.popitem(last=False)
        return volume

    def profile(self,volume,axis,y_index,angle,pitch_um,cancel):
        key=(volume.projection_token,axis,int(y_index),int(angle),float(pitch_um))
        with self._lock:
            epoch=self._epoch;item=self._profiles.get(key)
            if item is not None:self._profiles.move_to_end(key);return item
        alignment=sample_rotation(axis)
        shape=np.array(volume.values.shape[::-1]);low=volume.origin-volume.spacing/2;high=low+shape*volume.spacing
        corners=np.array(np.meshgrid(*zip(low,high),indexing='ij')).reshape(3,-1).T@alignment.T
        t=np.deg2rad(angle);normal=np.array([np.cos(t),0.,np.sin(t)])
        distances=corners@normal*1000
        pitch=max(pitch_um,float(np.ptp(distances))/8192)
        grid=np.arange(np.floor(distances.min()/pitch)-2,np.ceil(distances.max()/pitch)+3)*pitch
        y_origin=float((alignment@volume.origin)[1]);y_spacing=float(np.abs(alignment[1])@volume.spacing)
        y=y_origin+y_index*y_spacing
        n=np.array([np.cos(t),0.,np.sin(t)]);direction=np.array([-np.sin(t),0.,np.cos(t)])@alignment
        values=np.empty(len(grid),dtype=np.float32)
        for start in range(0,len(grid),64):
            if cancel.is_set():raise ImportCancelled('Projection changed.')
            p=grid[start:start+64]/1000
            origins=(p[:,None]*n+np.array([0.,y,0.]))@alignment
            values[start:start+len(p)]=integrate_rays(volume,origins,np.broadcast_to(direction,origins.shape))
        item=(grid,values)
        with self._lock:
            if epoch==self._epoch:
                self._profiles[key]=item
                while sum(v[0].nbytes+v[1].nbytes for v in self._profiles.values())>self.profile_limit:
                    self._profiles.popitem(last=False)
        return item

    def project(self,volume,scan,mapping,axis,cancel):
        """Interpolate a canonical (height, direction, ray-distance) field."""
        x,y=transverse_positions(scan,mapping);x=x.reshape(scan.index.shape);y=y.reshape(scan.index.shape)
        alignment=sample_rotation(axis);q=sample_to_stage(mapping);fine=fine_displacement(scan,mapping)
        axis_xz=np.array([mapping['axis_x_um'],0.,mapping['axis_z_um']])
        y_spacing=float(np.abs(alignment[1])@volume.spacing)*1000
        y_origin=float((alignment@volume.origin)[1])*1000
        count_y=int(np.abs(alignment[1])@np.array(volume.values.shape[::-1]))
        pitch=max(float(volume.spacing.min())*1000/4,1e-6)
        result=np.zeros(scan.index.shape,dtype=np.float32)
        for row,turn in enumerate(angles(scan,mapping)):
            if cancel.is_set():raise ImportCancelled('Projection changed.')
            rotation=sample_rotation('y',float(turn));normal=(rotation@q)[0]
            distance=x[row]-(rotation@fine)[0]*1000+normal@axis_xz
            angle=float(np.rad2deg(np.arctan2(normal[2],normal[0]))%360)
            if angle>=180:angle-=180;distance=-distance
            a0=int(np.floor(angle));fraction=angle-a0
            yi=(y[row]-y_origin)/y_spacing
            valid=(yi>=-.5)&(yi<=count_y-.5)
            clipped=np.clip(yi,0,count_y-1);lower=np.floor(clipped).astype(int);upper=np.minimum(lower+1,count_y-1)
            for index in np.unique(np.r_[lower[valid],upper[valid]]):
                weight=np.where(lower==index,1-(clipped-lower),0.)+np.where(upper==index,clipped-lower,0.)
                selected=valid&(weight>0)
                if not selected.any():continue
                for a,w in ((a0,1-fraction),(a0+1,fraction)):
                    if w<=1e-12:continue
                    grid,profile=self.profile(volume,axis,int(index),a,pitch,cancel)
                    result[row,selected]+=weight[selected]*w*np.interp(distance[selected],grid,profile,left=0,right=0)
        return result


class BandCache:
    def __init__(self,limit=16,max_bytes=64*1024**2):self.limit=limit;self.max_bytes=max_bytes;self._data=OrderedDict();self._lock=threading.Lock();self._epoch=0
    def clear(self):
        with self._lock:self._epoch+=1;self._data.clear()
    def read(self,scan,low,high,stale=lambda:False):
        if stale():raise ImportCancelled('Band changed.')
        key=(scan,float(low),float(high))
        with self._lock:
            epoch=self._epoch;value=self._data.get(key)
            if value is not None:self._data.move_to_end(key);return value
        value=scan.band_map(low,high,stale)
        if value is None or stale():raise ImportCancelled('Band changed.')
        with self._lock:
            if epoch==self._epoch:
                self._data[key]=value
                while len(self._data)>self.limit or sum(a.nbytes+b.nbytes for a,b in self._data.values())>self.max_bytes:
                    self._data.popitem(last=False)
        return value
