"""Conservative display bounds for the currently loaded scalar array."""
import math

import numpy as np


def transparent_crop(values, threshold, *, empty_none=False, cancel=None):
    """ZYX slices, stopping at the first occupied plane on each face.

    A one-voxel transparent margin preserves linear interpolation. Nonfinite
    values are retained, and no absolute epsilon is applied to float data.
    """
    _check_cancel(cancel)
    full=tuple(slice(0,n) for n in values.shape)
    if not np.isfinite(threshold):return full
    # Compare Python scalars without rounding the boundary to the array dtype.
    threshold=float(threshold)
    bounds=[]
    def occupied(axis,index):
        _check_cancel(cancel)
        selection=[*bounds,*[slice(None)]*(3-len(bounds))];selection[axis]=index
        plane=values[tuple(selection)]
        maximum=plane.max().item()
        return bool(not math.isfinite(maximum) or maximum>threshold or
                    (values.dtype.kind=='f' and np.isneginf(plane.min())))
    for axis,n in enumerate(values.shape):
        lo=0
        while lo<n and not occupied(axis,lo):lo+=1
        if lo==n:
            if empty_none:return None
            return tuple(slice(0,min(2,size)) for size in values.shape)
        hi=n-1
        while hi>lo and not occupied(axis,hi):hi-=1
        bounds.append(slice(max(0,lo-1),min(n,hi+2)))
    return tuple(bounds)


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        from .volumes import ImportCancelled
        raise ImportCancelled('Load cancelled.')


def refine_preview(volume, budget_mib, threshold, cancel=None, cache=None):
    """Trim the initial array's transparent margins and try one finer read."""
    source=volume.source
    _check_cancel(cancel)
    selection=transparent_crop(volume.values,threshold,empty_none=True,cancel=cancel)
    volume.display_threshold=float(threshold)
    volume.display_selection=selection if selection is not None else tuple(slice(0,min(2,n)) for n in volume.values.shape)
    if selection is None:return volume
    low=volume.origin+(np.array([s.start for s in selection][::-1])-.5)*volume.spacing
    high=volume.origin+(np.array([s.stop for s in selection][::-1])-.5)*volume.spacing
    start=np.floor((low-source.origin)/source.spacing+.5+1e-8).astype(int)
    stop=np.ceil((high-source.origin)/source.spacing+.5-1e-8).astype(int)
    coverage=volume.refinement_crop or volume.crop
    crop=tuple((max(a,int(c)),min(b,int(d))) for (a,b),c,d in zip(coverage,start,stop))
    if any(a>=b for a,b in crop):return volume
    target=next((o for o in source.level_options(budget_mib,crop)
                 if o['fits'] and np.all(np.asarray(o['spacing'])<=volume.spacing*(1+1e-8))
                 and np.any(np.asarray(o['spacing'])<volume.spacing*(1-1e-8))),None)
    if target is None:return volume
    _check_cancel(cancel)
    finer=source.preview(budget_mib,cancel,crop,target['level'],cache=cache,contrast=volume.contrast)
    _check_cancel(cancel)
    finer.crop=volume.crop;finer.requested_level=volume.requested_level
    finer.refined_from=volume.level
    finer.refinement_crop=crop
    finer.refinement_spacing=tuple(volume.spacing)
    return finer
