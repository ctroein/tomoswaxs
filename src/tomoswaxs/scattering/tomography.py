"""Bounded scalar SWAXS tomography and CT sampling in one stage frame."""
from dataclasses import dataclass
import numpy as np
from .registration import ray_grid,measurement_ray,image_to_sample
from ..volume.source import ImportCancelled
from ..volume.plane import plane_level,read_plane


@dataclass
class Tomogram:
    grid:np.ndarray
    values:np.ndarray
    total_cv:float


def reconstruct(scan,mapping,band,cancel):
    """Scalar diagnostic reconstruction; no CT mask or per-angle normalization."""
    from skimage.transform import iradon
    values,coverage=band
    if not np.all(np.isfinite(values)) or np.any(coverage<.999):
        raise ValueError('The selected q band has missing coverage in some measurements.')
    theta,ray,_=ray_grid(scan,mapping)
    raw=np.asarray(scan.index.nominal_angles)
    if len(theta)<8:raise ValueError('At least eight rotation angles are needed for tomography.')
    steps=np.diff(raw)
    if not np.allclose(steps,steps[0],rtol=0,atol=.01) or abs(abs(raw[-1]-raw[0])-180)>abs(steps[0])+.01:
        raise ValueError('Tomography needs a uniformly sampled 180° rotation scan.')
    count=len(theta)-int(np.isclose(abs(raw[-1]-raw[0]),180,atol=.01))
    theta=theta[:count]
    nominal=np.asarray(scan.index.nominal_x_um)
    if len(nominal)<8 or not np.all(np.diff(nominal)>0):raise ValueError('Tomography needs an increasing X scan.')
    pitch=float(np.median(np.abs(np.diff(ray,axis=1))))
    if pitch<=0:raise ValueError('Registration maps the X scan to a single ray position.')
    extent=max(float(np.max(np.abs(ray))),pitch*4)
    # Limit the working/output grid, independently of CT voxel-array settings.
    pitch=max(pitch,2*extent/512)
    half=int(np.ceil(extent/pitch))+2
    grid=np.arange(-half,half+1)*pitch
    edge=max(2,min(30,len(nominal)//10))
    background=np.median(np.concatenate((values[:,:edge],values[:,-edge:]),axis=1),axis=1)
    corrected=values-background[:,None]
    columns=[]
    for i in range(count):
        order=np.argsort(ray[i])
        columns.append(np.interp(grid,ray[i,order],corrected[i,order],left=0,right=0))
    sinogram=np.column_stack(columns)
    if cancel.is_set():raise ImportCancelled('Tomography changed.')
    image=iradon(sinogram,theta=theta,output_size=len(grid),circle=False,filter_name='hann',preserve_range=True)
    if cancel.is_set():raise ImportCancelled('Tomography changed.')
    totals=corrected[:count].sum(axis=1)
    cv=float(np.std(totals)/abs(np.mean(totals))) if abs(np.mean(totals))>1e-30 else 0.
    # Plotly rows increase with Z, whereas iradon rows increase down the image.
    return Tomogram(grid,np.asarray(image[::-1],dtype=np.float32),cv)


def ct_plane(source,axis,mapping,scan,tomogram,cache,cancel):
    """Read this exact registered Y plane through the existing lazy CT cache."""
    _,_,ys=ray_grid(scan,mapping)
    if np.ptp(ys)>1e-3:raise ValueError('This scan has varying Y; a single CT section cannot represent it.')
    transform=image_to_sample(mapping,axis)
    inverse=np.linalg.inv(transform)
    centre=(inverse @ np.r_[np.array([0.,float(ys.flat[0])/1000,0.]),1.])[:3]
    grid=tomogram.grid/1000;pitch=float(grid[1]-grid[0])
    spacing,origin=source.spacing,source.origin;size=np.asarray(source.shape[::-1])
    bounds=np.column_stack((origin-spacing/2,origin+(size-.5)*spacing))
    plan=dict(level=plane_level(source,pitch),centre=centre,right=inverse[:3,:3] @ [1.,0.,0.],
              up=inverse[:3,:3] @ [0.,0.,1.],low=np.array([grid[0],grid[0]]),spacing=pitch,
              shape=(len(grid),len(grid)),bounds=bounds)
    return read_plane(source,plan,cache,cancel,32*1024**2)


def beam_path(scan,mapping,row,column,grid):
    """Current ray in the stationary, zero-angle SWAXS reconstruction frame."""
    origin,direction=measurement_ray(scan,mapping,row,column)
    origin=origin[[0,2]]*1000;direction=direction[[0,2]]
    # Use the point nearest the origin; along-beam fine offsets do not affect a line.
    origin=origin-direction*np.dot(origin,direction)
    distance=float(max(abs(grid[0]),abs(grid[-1])))*2
    return origin[:,None]+direction[:,None]*[-distance,distance]
