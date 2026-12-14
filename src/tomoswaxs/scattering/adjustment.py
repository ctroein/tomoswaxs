"""Local, shared CT–SWAXS registration adjustment with held-out validation."""
from copy import deepcopy
from dataclasses import dataclass
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import minimize

from .registration import angles,sample_to_stage
from ..orientation import sample_rotation
from ..volume.source import ImportCancelled

PARAMETERS=('beam_shift_x_um','axis_x_um','axis_z_um')
LABELS=('SWAXS beam X offset from CT reference (µm)','Rotation axis X (µm)','Rotation axis Z (µm)')


def fit_labels(mapping):
    return ('Beam X offset from scan origin (µm)' if mapping['model']=='manual' else LABELS[0],*LABELS[1:])


def fit_parameters(mapping):
    return ('reference_x_um' if mapping['model']=='manual' else 'beam_shift_x_um',*PARAMETERS[1:])


def smooth(values,sigma):
    values=np.asarray(values,dtype=float);valid=np.isfinite(values);out=values.copy();x=np.arange(values.shape[1])
    for i,row in enumerate(out):
        keep=valid[i]
        if keep.any():out[i]=np.interp(x,x[keep],row[keep])
        else:out[i]=0.
    return gaussian_filter1d(out,sigma,axis=1),valid


def correlations(predicted,target,valid):
    good=valid&np.isfinite(predicted);count=good.sum(axis=1)
    a=np.where(good,predicted,0.);b=np.where(good,target,0.)
    a=np.where(good,a-a.sum(axis=1)[:,None]/np.maximum(count[:,None],1),0.)
    b=np.where(good,b-b.sum(axis=1)[:,None]/np.maximum(count[:,None],1),0.)
    scale=np.linalg.norm(a,axis=1)*np.linalg.norm(b,axis=1)
    usable=(count>=4)&(np.linalg.norm(b,axis=1)>1e-20)
    result=np.full(len(target),np.nan)
    result[usable]=np.where(scale[usable]>1e-30,np.sum(a*b,axis=1)[usable]/np.maximum(scale[usable],1e-30),-1.)
    result[usable]-=1-count[usable]/np.maximum(valid.sum(axis=1)[usable],1)
    return result


@dataclass
class AdjustmentResult:
    mapping:dict
    deltas:dict
    scores:list
    baseline:list
    proposed:list
    bands:list
    sigma_um:float
    parameters:list
    limit_um:float
    evaluations:int
    converged:bool
    at_bound:bool


def adjust_registration(scans,mapping,axis,volume,cache,bands,band_values,parameters,limit_um,sigma_um,cancel,progress=lambda message:None):
    """Fit only shared geometry; measurements and the supplied mapping stay intact."""
    allowed=fit_parameters(mapping)
    if any(key not in allowed for key in parameters):raise ValueError('Choose supported registration parameters.')
    columns=[allowed.index(key) for key in parameters]
    if not columns:raise ValueError('Select at least one registration parameter.')
    design=[]
    for scan in scans:
        q=sample_to_stage(mapping)
        n=np.array([(sample_rotation('y',float(a))@q)[0,[0,2]] for a in angles(scan,mapping)])
        design.append(np.c_[np.ones(len(n)),n][:,columns][::2])
    matrix=np.concatenate(design)
    if len(matrix)<len(columns)+1 or np.linalg.matrix_rank(matrix)<len(columns) or np.linalg.cond(matrix)>1000:
        raise ValueError('The selected angles cannot separate these parameters. Fit X offset alone or include scans over more angles.')
    prepared=[]
    for scan,values in zip(scans,band_values):
        pitch=float(np.median(np.abs(np.diff(scan.index.nominal_x_um))))
        if not np.isfinite(pitch) or pitch<=0:raise ValueError('The scan needs distinct acquired X positions.')
        row=[]
        for measured,coverage in values:
            target,valid=smooth(np.where(coverage>0,measured,np.nan),max(.5,sigma_um/(4*pitch)))
            good=np.isfinite(correlations(target,target,valid))
            if not good[::2].any() or not good[1::2].any():raise ValueError('Each band needs varying profiles at training and held-out angles.')
            row.append((target,valid,max(.5,sigma_um/(4*pitch))))
        prepared.append(row)
    progress('Preparing CT projections')
    baseline=[cache.project(volume,scan,mapping,axis,cancel) for scan in scans]
    calls=0
    def candidate(p):
        result=deepcopy(mapping)
        for key,value in zip(parameters,p):result[key]+=float(value)
        return result
    def evaluate(p,detail=False):
        nonlocal calls
        if cancel.is_set():raise ImportCancelled('Registration adjustment cancelled.')
        current=candidate(p)
        projected=[cache.project(volume,scan,current,axis,cancel) for scan in scans]
        records=[];scores=[]
        for ct,items in zip(projected,prepared):
            each=[]
            for target,valid,sigma in items:
                prediction,ct_valid=smooth(ct,sigma)
                prediction=np.where(ct_valid,prediction,np.nan)
                correlations_=correlations(prediction,target,valid)
                train=correlations_[::2];check=correlations_[1::2]
                if not np.isfinite(train).any():return (projected,[]) if detail else 2.
                scores.append(float(np.nanmean(train)))
                each.append(dict(training=float(np.nanmean(train)),validation=float(np.nanmean(check)),all=float(np.nanmean(correlations_))))
            records.append(each)
        calls+=1
        if calls%25==0:progress(f'Comparing profiles ({calls} evaluations)')
        return (projected,records) if detail else -float(np.mean(scores))
    _,before=evaluate(np.zeros(len(parameters)),True)
    if not before:raise ValueError('CT and SWAXS profiles cannot be compared at this registration.')
    progress('Adjusting X registration')
    initial=np.zeros(len(parameters))
    # A short coarse search prevents a displaced specimen starting in flat air.
    if allowed[0] in parameters:
        index=parameters.index(allowed[0]);candidates=[]
        for value in np.linspace(-limit_um,limit_um,17):
            p=initial.copy();p[index]=value;candidates.append((evaluate(p),p))
        candidates.append((evaluate(initial),initial))
        initial=min(candidates,key=lambda item:item[0])[1]
    fit=minimize(evaluate,initial,method='Powell',bounds=[(-limit_um,limit_um)]*len(parameters),
                 options=dict(xtol=max(.01,limit_um/10000),ftol=1e-8,maxiter=80,maxfev=1500))
    # Never replace a better starting registration with a poorer optimizer result.
    if evaluate(fit.x)>=evaluate(np.zeros(len(parameters)))-1e-8:fit.x=np.zeros(len(parameters))
    progress('Checking held-out angles')
    proposed,after=evaluate(fit.x,True)
    records=[]
    for i,(old,new) in enumerate(zip(before,after)):
        for j,(a,b) in enumerate(zip(old,new)):
            records.append(dict(scan=i,band=j,before=a,after=b))
    return AdjustmentResult(candidate(fit.x),dict(zip(parameters,map(float,fit.x))),records,baseline,proposed,
                            bands,sigma_um,parameters,limit_um,calls,bool(fit.success),bool(np.any(np.abs(fit.x)>limit_um*.99)))
