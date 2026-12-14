"""Read-only ForMAX integrated SWAXS scans and their acquisition coordinates."""
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
import shlex

import h5py
import numpy as np


ONE='/entry/default/data1d/orig/'
TWO='/entry/default/data2d/orig/'


def clamp_q_band(low,high,minimum,maximum):
    """Accept out-of-range requests as the available part of the q band."""
    low,high=float(low),float(high)
    if not np.isfinite([low,high]).all():raise ValueError('Enter finite q limits.')
    low,high=float(np.clip(low,minimum,maximum)),float(np.clip(high,minimum,maximum))
    if low>=high:
        raise ValueError(f'The lower q limit must be below the upper limit (available range {minimum:g} to {maximum:g}).')
    return low,high


def text(value):
    if isinstance(value,np.ndarray) and value.size==1:
        value=value.reshape(-1)[0]
    return value.decode() if isinstance(value,bytes) else str(value)


@dataclass
class MeasurementIndex:
    x_um: np.ndarray
    y_um: np.ndarray
    angle_deg: np.ndarray
    nominal_x_um: np.ndarray
    nominal_angles: np.ndarray

    def __post_init__(self):
        count=len(self.nominal_x_um)*len(self.nominal_angles)
        if not count or any(a.shape!=(count,) or not np.isfinite(a).all()
                            for a in (self.x_um,self.y_um,self.angle_deg)):
            raise ValueError('Motor arrays must be finite and match the scan grid.')
        if any(not np.isfinite(a).all() for a in (self.nominal_x_um,self.nominal_angles)):
            raise ValueError('Invalid nominal scan coordinates.')

    @property
    def shape(self):
        return len(self.nominal_angles),len(self.nominal_x_um)

    def frame(self,row,column):
        if type(row) is not int or type(column) is not int or not (0<=row<self.shape[0] and 0<=column<self.shape[1]):
            raise ValueError('Measurement is outside the acquired scan grid.')
        return row*self.shape[1]+column

    def nearest(self,x_um,angle):
        angular=np.abs((self.nominal_angles-angle+180)%360-180)
        return int(np.argmin(angular)),int(np.argmin(np.abs(self.nominal_x_um-x_um)))

    def details(self,row,column):
        n=self.frame(row,column)
        return dict(frame=n,row=row,column=column,x_um=float(self.x_um[n]),y_um=float(self.y_um[n]),
                    angle=float(self.angle_deg[n]),nominal_angle=float(self.nominal_angles[row]),
                    angle_flag=bool(abs((self.angle_deg[n]-self.nominal_angles[row]+180)%360-180)>.01))


class IntegratedScan:
    def __init__(self,path,metadata=None):
        self.path=Path(path).expanduser().resolve()
        self.metadata=Path(metadata).expanduser().resolve() if metadata else self.path.parent/'Metadata'/self.path.name.replace('_eiger_integrated','')
        with h5py.File(self.metadata,'r') as f:
            self.title=text(f['/entry/title'][()])
            args=shlex.split(self.title)
            if len(args)<9 or args[0:2]!=['mesh','swaxs_x'] or args[5]!='tomo_ry':
                raise ValueError(f'Unsupported SWAXS scan layout: {self.title}')
            cols=int(args[4])+1;rows=int(args[8])+1
            if not (1<=cols<=100000 and 1<=rows<=100000):
                raise ValueError('Invalid SWAXS scan dimensions.')
            nominal_x=np.linspace(float(args[2]),float(args[3]),cols)*1000
            angles=np.linspace(float(args[6]),float(args[7]),rows)
            motors=f['/entry/measurement']
            x=np.asarray(motors['swaxs_x'],dtype=float)*1000
            theta=np.asarray(motors['tomo_ry'],dtype=float)
            if 'swaxs_y' in motors:
                y=np.asarray(motors['swaxs_y'],dtype=float)*1000;self.y_origin='per-measurement readback'
            else:
                y=np.full(x.shape,float(f['/entry/instrument/start_positioners/swaxs_y'][()])*1000)
                self.y_origin='start-position snapshot'
            self.start_positioners={name:float(ds[()]) for name,ds in f['/entry/instrument/start_positioners'].items()}
        self.index=MeasurementIndex(x,y,theta,nominal_x,angles)
        with h5py.File(self.path,'r') as f:
            self.q=np.asarray(f[ONE+'q'],dtype=float)
            self.phi=np.asarray(f[TWO+'azi'],dtype=float)
            self.q_unit=text(f[ONE+'q'].attrs.get('units','unknown unit'))
            phi_unit=text(f[TWO+'azi'].attrs.get('units',''))
            if phi_unit not in ('degree','degrees'):
                raise ValueError(f'Unsupported scattering azimuth unit: {phi_unit!r}')
            self.norm1=np.asarray(f[ONE+'norm'],dtype=float)
            norm2_shape=f[TWO+'norm'].shape
            expected=(len(x),len(self.phi),len(self.q))
            if f[TWO+'cake'].shape!=expected or f[ONE+'I'].shape!=(len(x),len(self.q)):
                raise ValueError('Integrated SWAXS data and motor metadata have different dimensions.')
            if self.norm1.shape!=self.q.shape or norm2_shape!=expected[1:]:
                raise ValueError('SWAXS normalization arrays do not match the scattering axes.')
            if not np.array_equal(self.q,np.asarray(f[TWO+'q'])) or not all(np.isfinite(a).all() for a in (self.q,self.phi)):
                raise ValueError('SWAXS q/azimuth coordinates are inconsistent or non-finite.')
        self.name=self.path.name.removesuffix('_eiger_integrated.h5')
        self._cache=OrderedDict()
        self._norm2=None

    @property
    def covered_q_min(self):
        covered=self.q[self.norm1>0]
        if not covered.size:
            raise ValueError('This scan has no q bins with positive normalization coverage.')
        return float(covered.min())

    def clear_cache(self):
        self._cache.clear()
        self._norm2=None

    def band_map(self,low,high,cancel=lambda:False):
        """Integrate stored I(q) in bounded blocks, excluding uncovered intervals.

        Linear interpolation clips the endpoint intervals exactly to the band.
        Coverage is the integrated q width divided by the requested band width.
        """
        q=self.q
        if not (np.all(np.diff(q)>0) and np.isfinite([low,high]).all() and q[0]<=low<high<=q[-1]):
            raise ValueError('Choose an increasing q band within the measured q range.')
        first=max(0,int(np.searchsorted(q,low,side='right'))-1)
        last=min(len(q)-1,int(np.searchsorted(q,high,side='left')))
        x=q[first:last+1]
        left=np.maximum(x[:-1],low);right=np.minimum(x[1:],high)
        width=right-left;step=np.diff(x)
        t0=(left-x[:-1])/step;t1=(right-x[:-1])/step
        w1=width*(t0+t1)/2;w0=width-w1
        covered=(self.norm1[first:last]>0)&(self.norm1[first+1:last+1]>0)
        count=int(np.prod(self.index.shape));values=np.full(count,np.nan);coverage=np.zeros(count)
        block=max(1,min(256,4*1024**2//max(8,len(x)*8)))
        with h5py.File(self.path,'r') as f:
            data=f[ONE+'I']
            for start in range(0,count,block):
                if cancel():return None
                a=np.asarray(data[start:start+block,first:last+1],dtype=float)
                good=np.isfinite(a[:,:-1])&np.isfinite(a[:,1:])&covered
                total=np.sum(np.where(good,a[:,:-1]*w0+a[:,1:]*w1,0.),axis=1)
                valid=np.sum(good*width,axis=1)
                values[start:start+len(a)]=np.where(valid>0,total,np.nan)
                coverage[start:start+len(a)]=valid/(high-low)
        return values.reshape(self.index.shape),coverage.reshape(self.index.shape)

    def read(self,row,column):
        n=self.index.frame(row,column)
        if n in self._cache:
            self._cache.move_to_end(n)
            return self._cache[n]
        with h5py.File(self.path,'r') as f:
            intensity=np.asarray(f[ONE+'I'][n],dtype=float)
            cake=np.asarray(f[TWO+'cake'][n],dtype=float)
            if self._norm2 is None:
                self._norm2=np.asarray(f[TWO+'norm'],dtype=float)
        intensity=np.where(self.norm1>0,intensity,np.nan)
        cake=np.where(self._norm2>0,cake,np.nan)
        result=(self.q,self.phi,cake,intensity)
        # Bound by bytes: future detectors need not have the same cake shape.
        self._cache[n]=result
        while len(self._cache)>1 and sum(v[2].nbytes+v[3].nbytes for v in self._cache.values())>18*1024**2:
            self._cache.popitem(last=False)
        return result


def scan_specs(path):
    path=Path(path).expanduser().resolve()
    paths=sorted(path.glob('*_eiger_integrated.h5')) if path.is_dir() else [path]
    if not paths:
        raise ValueError('No *_eiger_integrated.h5 files found in this directory.')
    return [dict(path=str(p),metadata=str(p.parent/'Metadata'/p.name.replace('_eiger_integrated',''))) for p in paths]


def open_scans(specs):
    scans=[IntegratedScan(spec['path'],spec.get('metadata')) for spec in specs]
    if not scans:
        raise ValueError('Select at least one integrated SWAXS scan.')
    return scans
