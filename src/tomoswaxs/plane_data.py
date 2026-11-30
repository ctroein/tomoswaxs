"""Bounded, tiled oblique sections from a lazy multiscale image."""
from collections import OrderedDict
import threading

import numpy as np
from .volumes import ImportCancelled


def plane_level(source,pixel_size):
    """Coarsest stored resolution that meets the displayed pixel pitch."""
    candidates=[i for i,image in enumerate(source.images)
                if max(source.geometry(image)[0])<=pixel_size*1.25]
    return candidates[-1] if candidates else 0


def _sample_plane(source,plan,cache,cancel,working_bytes,graph=None):
    """Interpolate 64² output tiles, reading only their small voxel enclosures."""
    level=plan['level'];image=source.images[level]
    spacing,origin=source.geometry(image)
    size=np.asarray(image.data.shape[::-1]);nx,ny=plan['shape']
    # Materialize the lazy task graph once, rather than optimizing the whole
    # source again for each small oblique tile. No voxel chunks are read here.
    if graph is None:graph=dict(image.data.__dask_graph__())
    values=np.full((ny,nx),np.nan,dtype=np.float32)
    bounds=np.asarray(plan['bounds']).reshape(3,2)
    def tile(x0,x1,y0,y1):
        if cancel.is_set():raise ImportCancelled('Section load cancelled.')
        xs=plan['low'][0]+np.arange(x0,x1)*plan['spacing']
        ys=plan['low'][1]+np.arange(y0,y1)*plan['spacing']
        points=(plan['centre'][:,None,None]+plan['right'][:,None,None]*xs[None,None,:]
                +plan['up'][:,None,None]*ys[None,:,None])
        coordinates=(points-origin[:,None,None])/spacing[:,None,None]
        valid=np.all((points>=bounds[:,0,None,None]-1e-10)&(points<=bounds[:,1,None,None]+1e-10)
                     &(coordinates>=-.5)&(coordinates<=size[:,None,None]-.5),axis=0)
        if not valid.any():return
        coordinates=np.clip(coordinates[:,valid],0,size[:,None]-1)
        lower=np.floor(coordinates).astype(int);upper=np.minimum(lower+1,size[:,None]-1)
        start=lower.min(axis=1);stop=upper.max(axis=1)+1
        if np.prod(stop-start)*image.data.dtype.itemsize>max(1024**2,working_bytes/4) and (x1-x0>1 or y1-y0>1):
            if x1-x0>=y1-y0:
                middle=(x0+x1)//2;tile(x0,middle,y0,y1);tile(middle,x1,y0,y1)
            else:
                middle=(y0+y1)//2;tile(x0,x1,y0,middle);tile(x0,x1,middle,y1)
            return
        selection=tuple(slice(int(a),int(b)) for a,b in zip(start[::-1],stop[::-1]))
        block=cache.read(image.data,selection,(id(source),level),cancel,working_bytes,graph=graph)
        fraction=coordinates-lower
        result=np.zeros(coordinates.shape[1],dtype=np.float64)
        for z in (0,1):
            for y in (0,1):
                for x in (0,1):
                    flags=np.array([x,y,z])[:,None]
                    index=np.where(flags,upper,lower)-start[:,None]
                    weight=np.prod(np.where(flags,fraction,1-fraction),axis=0)
                    selected=block[index[2],index[1],index[0]]
                    # A missing neighbour with zero weight must not erase an exact voxel.
                    result+=np.where(weight>0,selected,0)*weight
        output=values[y0:y0+len(ys),x0:x0+len(xs)];output[valid]=result
    for y0 in range(0,ny,64):
        for x0 in range(0,nx,64):tile(x0,min(nx,x0+64),y0,min(ny,y0+64))
    return values


class PlaneTiles:
    """Bounded scalar tiles on a plane-space grid, independent of viewport pan."""
    side=64

    def __init__(self,limit=32*1024**2):
        self.limit=limit;self.nbytes=0;self.epoch=0
        self._tiles=OrderedDict();self._lock=threading.Lock()

    def clear(self):
        with self._lock:
            self.epoch+=1;self._tiles.clear();self.nbytes=0

    @staticmethod
    def frame(source,plan):
        return (id(source),plan.get('context'),plan['level'],plan['spacing'],
                *(tuple(np.round(plan[k],12)) for k in ('centre','right','up')),
                tuple(np.asarray(plan['bounds']).ravel()))

    def regions(self,plan):
        start=np.rint(np.asarray(plan['low'])/plan['spacing']).astype(int)
        end=start+plan['shape'];side=self.side
        for y in range(start[1]//side,(end[1]-1)//side+1):
            for x in range(start[0]//side,(end[0]-1)//side+1):
                origin=np.array([x,y])*side
                low=np.maximum(start,origin);high=np.minimum(end,origin+side)
                src=tuple(slice(int(a),int(b)) for a,b in zip((low-origin)[::-1],(high-origin)[::-1]))
                dst=tuple(slice(int(a),int(b)) for a,b in zip((low-start)[::-1],(high-start)[::-1]))
                yield (x,y),origin,src,dst

    def get(self,key):
        with self._lock:
            value=self._tiles.pop(key,None)
            if value is not None:self._tiles[key]=value
            return value

    def put(self,key,value,epoch):
        with self._lock:
            if epoch!=self.epoch or value.nbytes>self.limit:return
            old=self._tiles.pop(key,None)
            if old is not None:self.nbytes-=old.nbytes
            self._tiles[key]=value;self.nbytes+=value.nbytes
            while self.nbytes>self.limit:
                _,old=self._tiles.popitem(last=False);self.nbytes-=old.nbytes

    def assemble(self,source,plan):
        values=np.full(plan['shape'][::-1],np.nan,dtype=np.float32)
        coverage=np.zeros(values.shape,dtype=bool);frame=self.frame(source,plan)
        for index,_,src,dst in self.regions(plan):
            tile=self.get((frame,index))
            if tile is not None:values[dst]=tile[src];coverage[dst]=True
        return values,coverage


def read_plane(source,plan,cache,cancel,working_bytes,*,tiles=None):
    if tiles is None:return _sample_plane(source,plan,cache,cancel,working_bytes)
    epoch=tiles.epoch;frame=tiles.frame(source,plan);graph=None
    values=np.full(plan['shape'][::-1],np.nan,dtype=np.float32)
    for index,origin,src,dst in tiles.regions(plan):
        if cancel.is_set():raise ImportCancelled('Section load cancelled.')
        key=(frame,index);value=tiles.get(key)
        if value is None:
            if graph is None:graph=dict(source.images[plan['level']].data.__dask_graph__())
            tile_plan={**plan,'low':origin*plan['spacing'],'shape':(tiles.side,tiles.side)}
            value=_sample_plane(source,tile_plan,cache,cancel,working_bytes,graph)
            tiles.put(key,value,epoch)
        values[dst]=value[src]
    return values


def resident_plane(values,spacing,origin,plan,max_side=512):
    """A bounded, native VTK preview of this exact plane from resident voxels."""
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk,vtk_to_numpy
    span=(np.array(plan['shape'])-1)*plan['spacing']
    pitch=max(plan['spacing'],float(min(np.broadcast_to(spacing,3))),float(max(span)/max(1,max_side-1)))
    preview={**plan,'spacing':pitch,'shape':tuple(np.maximum(2,np.ceil(span/pitch).astype(int)+1))}
    image=vtk.vtkImageData();image.SetDimensions(*values.shape[::-1])
    image.SetSpacing(*np.broadcast_to(spacing,3));image.SetOrigin(*origin)
    buffer=np.ascontiguousarray(values)
    image.GetPointData().SetScalars(numpy_to_vtk(buffer.ravel(),deep=False))
    axes=vtk.vtkMatrix4x4()
    for i,vector in enumerate((plan['right'],plan['up'],np.cross(plan['right'],plan['up']),plan['centre'])):
        for j in range(3):axes.SetElement(j,i,float(vector[j]))
    section=vtk.vtkImageReslice();section.SetInputData(image);section.SetResliceAxes(axes)
    section.SetOutputDimensionality(2);section.SetInterpolationModeToLinear();section.SetOutputScalarType(vtk.VTK_FLOAT)
    section.SetBackgroundLevel(float('nan'));section.BorderOn()
    section.SetOutputOrigin(*plan['low'],0);section.SetOutputSpacing(pitch,pitch,1)
    nx,ny=map(int,preview['shape']);section.SetOutputExtent(0,nx-1,0,ny-1,0,0);section.Update()
    result=vtk_to_numpy(section.GetOutput().GetPointData().GetScalars()).reshape(ny,nx).copy()
    x=plan['low'][0]+np.arange(nx)*pitch;y=plan['low'][1]+np.arange(ny)*pitch
    for i,(low,high) in enumerate(plan['bounds']):
        coordinate=plan['centre'][i]+plan['right'][i]*x[None,:]+plan['up'][i]*y[:,None]
        result[(coordinate<low-1e-10)|(coordinate>high+1e-10)]=np.nan
    return preview,result


def coarse_plane_plan(source,plan,max_side=256):
    level=len(source.images)-1
    span=(np.array(plan['shape'])-1)*plan['spacing']
    pitch=max(plan['spacing'],float(min(source.geometry(source.images[level])[0])),float(max(span)/(max_side-1)))
    return {**plan,'level':level,'spacing':pitch,'shape':tuple(map(int,np.maximum(2,np.ceil(span/pitch).astype(int)+1)))}
