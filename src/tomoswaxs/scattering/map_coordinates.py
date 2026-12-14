"""Display a translated scan grid without changing its acquired measurements."""
import numpy as np


def map_grid(coordinates,values,coverage):
    """Return X, displayed values/coverage and original-column lookup.

    Angle-dependent offsets use nearest measured values on a common X grid at
    the acquired pitch. Unmeasured cells stay blank. No intensity averaging.
    """
    coordinates=np.asarray(coordinates)
    if coordinates.shape!=values.shape or coverage.shape!=values.shape or not np.isfinite(coordinates).all():
        raise ValueError('The X coordinate grid does not match the measured map.')
    differences=np.diff(coordinates,axis=1)
    if differences.size and not (np.all(differences>0) or np.all(differences<0)):
        raise ValueError('X must vary monotonically across each scan line. Check the motor X factors.')
    if np.allclose(coordinates,coordinates[0],rtol=0,atol=1e-6):
        return coordinates[0],values,coverage,[]
    if coordinates.shape[1]<2:raise ValueError('A sample-centred map needs at least two X positions.')
    pitch=float(np.median(np.abs(differences)))
    if not np.allclose(np.abs(differences),pitch,rtol=1e-5,atol=1e-6):
        raise ValueError('The registered X grid has nonuniform spacing within scan lines.')
    low=float(coordinates.min());high=float(coordinates.max())
    x=low+np.arange(int(np.ceil((high-low)/pitch))+1)*pitch
    if len(x)*len(values)>4_000_000:raise ValueError('The registered X range is too large for this map. Check the registration.')
    columns=np.rint((x[None,:]-coordinates[:,0,None])/differences[:,0,None]).astype(np.int64)
    valid=(columns>=0)&(columns<coordinates.shape[1]);safe=np.clip(columns,0,coordinates.shape[1]-1)
    selected=coordinates[np.arange(len(values))[:,None],safe]
    valid &= np.abs(selected-x[None,:])<=pitch*.500001
    shown=np.where(valid,values[np.arange(len(values))[:,None],safe],np.nan)
    covered=np.where(valid,coverage[np.arange(len(values))[:,None],safe],np.nan)
    return x,shown,covered,np.where(valid,columns,-1).tolist()


def shared_x_range(x,*maps):
    """Common rectangular coverage at every angle, including measured zeros.

    Return None if no X interval is shared, so the caller can show the full
    acquisition instead of hiding a failed registration.
    """
    valid=np.logical_and.reduce([np.isfinite(values) for values in maps])
    common=np.flatnonzero(valid.all(axis=0))
    if not common.size:return None
    step=abs(float(x[1]-x[0])) if len(x)>1 else 1.
    return [float(min(x[common[0]],x[common[-1]])-step/2),
            float(max(x[common[0]],x[common[-1]])+step/2)]
