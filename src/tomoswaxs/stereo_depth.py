"""Depth bounds of opacity-bearing voxels, without reading source data.

Pack occupancy into 8³ blocks once per resident image/opacity mapping. During
navigation reject blocks geometrically, then examine individual voxel supports
only at the two depth extremes. Empty parts of a block never set a depth limit.
"""
import math
import numpy as np
from vtk.util.numpy_support import vtk_to_numpy

from .volume.detail import box_planes, region_vertices


BLOCK = 8


def opacity_signature(transfer):
    nodes=[]
    for i in range(transfer.GetSize()):
        node=[0.]*4
        transfer.GetNodeValue(i,node)
        nodes.append(tuple(node))
    return tuple(nodes), bool(transfer.GetClamping())


def opacity_mask(values, signature):
    """Support of the piecewise opacity function; no intensity epsilon.

    A segment can contribute if either endpoint has positive opacity. This
    preserves even faint material. Midpoint/sharpness variants conservatively
    retain the whole segment; the application's mapping uses linear segments.
    """
    nodes,clamp=signature
    mask=np.zeros(values.shape,dtype=bool)
    if not nodes:return mask
    if len(nodes)==1:
        return (np.isfinite(values) & (clamp | (values==nodes[0][0]))) if nodes[0][1]>0 else mask
    # The normal application mapping is monotone and clamped. Its positive
    # support is one interval; avoid comparing every voxel against every ramp.
    if clamp and all(a[1]<=b[1] for a,b in zip(nodes,nodes[1:])):
        if nodes[-1][1]<=0:return mask
        if nodes[0][1]>0:return np.isfinite(values)
        cutoff=next(node[0] for node in reversed(nodes) if node[1]==0)
        return (values>cutoff) & np.isfinite(values)
    for left,right in zip(nodes,nodes[1:]):
        if left[1]>0 or right[1]>0:
            mask |= ((values>=left[0] if left[1]>0 else values>left[0]) &
                     (values<=right[0] if right[1]>0 else values<right[0]))
    if clamp:
        if nodes[0][1]>0:mask |= values<=nodes[0][0]
        if nodes[-1][1]>0:mask |= values>=nodes[-1][0]
    return mask & np.isfinite(values)


class MaterialDepths:
    def __init__(self,image,signature):
        self.origin=np.array(image.GetOrigin())
        self.spacing=np.array(image.GetSpacing())
        self.shape=np.array(image.GetDimensions())
        values=vtk_to_numpy(image.GetPointData().GetScalars()).reshape(tuple(self.shape[::-1]))
        nz,ny,nx=(self.shape[::-1]+BLOCK-1)//BLOCK
        packed=[];starts=[]
        # Bound temporary masks to eight Z slices, including for large arrays.
        for iz in range(nz):
            slab=opacity_mask(values[iz*BLOCK:(iz+1)*BLOCK],signature)
            slab=np.pad(slab,((0,BLOCK-len(slab)),(0,ny*BLOCK-self.shape[1]),(0,nx*BLOCK-self.shape[0])))
            blocks=slab.reshape(BLOCK,ny,BLOCK,nx,BLOCK).transpose(1,3,0,2,4).reshape(-1,BLOCK**3)
            active=np.flatnonzero(blocks.any(axis=1))
            if not len(active):continue
            packed.append(np.packbits(blocks[active],axis=1))
            starts.append(np.column_stack([active%nx,active//nx,np.full(len(active),iz)])*BLOCK)
        self.packed=np.concatenate(packed) if packed else np.empty((0,BLOCK**3//8),dtype=np.uint8)
        self.starts=np.concatenate(starts) if starts else np.empty((0,3),dtype=int)
        # Linear interpolation can carry a voxel's opacity to its neighbours.
        self.lower=self.origin+(self.starts-1)*self.spacing
        self.upper=self.origin+(self.starts+BLOCK)*self.spacing
        self.bounds=np.column_stack([self.origin,self.origin+(self.shape-1)*self.spacing]).ravel()
        self._local=np.indices((BLOCK,)*3).reshape(3,-1).T[:,::-1]

    def depth_range(self,planes,crop,position,direction):
        key=(planes.tobytes(),np.asarray(crop).tobytes(),position.tobytes(),direction.tobytes())
        if getattr(self,'_query_key',None)==key:return self._query_value
        result=self._depth_range(planes,crop,position,direction)
        self._query_key,self._query_value=key,result
        return result

    def _depth_range(self,planes,crop,position,direction):
        if not len(self.starts):return None
        crop=np.asarray(crop,dtype=float).reshape(3,2).copy()
        image=self.bounds.reshape(3,2)
        crop[:,0]=np.maximum(crop[:,0],image[:,0])
        crop[:,1]=np.minimum(crop[:,1],image[:,1])
        if np.any(crop[:,0]>=crop[:,1]):return None
        cull=np.vstack([planes,box_planes(crop)])
        centre=(self.lower+self.upper)/2
        half=(self.upper-self.lower)/2
        candidates=np.flatnonzero(np.all(centre@cull[:,:3].T+cull[:,3]+half@np.abs(cull[:,:3]).T>=-1e-10,axis=1))
        if not len(candidates):return None
        origin_depth=-float(position@direction)
        region=region_vertices(planes,crop.ravel())
        if not len(region):return None
        region_depth=region@direction+origin_depth
        middle=centre[candidates]@direction+origin_depth
        extent=half[candidates]@np.abs(direction)
        near=self.extreme(candidates,np.maximum(middle-extent,region_depth.min()),planes,crop,direction,origin_depth,float(region_depth.min()))
        if near is None:return None
        far=self.extreme(candidates,np.maximum(-middle-extent,-region_depth.max()),planes,crop,-direction,-origin_depth,float(-region_depth.max()))
        return near,-far

    def extreme(self,candidates,lower,planes,crop,direction,origin_depth,floor):
        best=math.inf
        tolerance=1e-10*max(1.,abs(origin_depth),float(np.max(np.abs(self.bounds))))
        for i in np.argsort(lower):
            if lower[i]>=best-tolerance:break
            block=candidates[i]
            occupied=np.unpackbits(self.packed[block]).astype(bool)
            points=self.origin+(self.starts[block]+self._local[occupied])*self.spacing
            # Individual interpolation-support boxes, not the enclosing block.
            keep=np.all(points@planes[:,:3].T+planes[:,3]+self.spacing@np.abs(planes[:,:3]).T>=-1e-10,axis=1)
            points=points[keep]
            depths=np.maximum(points@direction+origin_depth-self.spacing@np.abs(direction),floor)
            for j in np.argsort(depths):
                if depths[j]>=best-tolerance:break
                bounds=np.column_stack([np.maximum(points[j]-self.spacing,crop[:,0]),
                                        np.minimum(points[j]+self.spacing,crop[:,1])])
                if np.any(bounds[:,0]>=bounds[:,1]):continue
                vertices=region_vertices(planes,bounds.ravel())
                if len(vertices):
                    best=min(best,float((vertices@direction+origin_depth).min()))
        return best if math.isfinite(best) else None


def material_depths(app):
    image=app.mapper.GetInput()
    transfer=app.sample.GetProperty().GetScalarOpacity()
    signature=opacity_signature(transfer)
    key=(image.__this__,image.GetMTime(),signature)
    if getattr(app,'_stereo_material_key',None)!=key:
        app._stereo_material=MaterialDepths(image,signature)
        app._stereo_material_key=key
    return app._stereo_material
