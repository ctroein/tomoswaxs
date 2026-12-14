#!/usr/bin/env python3
"""Check a centred CT axis against measured SWAXS profiles, without changing projects.

Uses cached q-band integrals from an earlier inspection, or bounded reads from
IntegratedScan. No reconstruction fitting or angle-dependent recentring is used.
All reported lengths are µm; CT source remains read-only.
"""
import argparse
import json
from pathlib import Path
import h5py
import numpy as np
from scipy.ndimage import gaussian_filter, label, binary_fill_holes, center_of_mass
from scipy.optimize import minimize_scalar
from tomoswaxs.scattering.data import IntegratedScan
from tomoswaxs.scattering.registration import initial_placement,migrate_registration,ray_grid


def check(args):
    report=dict(q_band=[args.q_low,args.q_high],axis_constraint_um=5.,scans={})
    profiles={}
    for path in args.scans:
        scan=IntegratedScan(path)
        mapping=migrate_registration(initial_placement([scan]))
        mapping.update(sample_to_stage_deg=-130.,sample_reflect_x=True,reference_x_um=296.4534404811087)
        cached=args.band_cache/f'{scan.name.removeprefix("scan-0")}-bands.npz' if args.band_cache else None
        if cached and cached.exists():
            with np.load(cached) as f:signal=f['bands'][:,:,0].copy()
        else:signal,_=scan.band_map(args.q_low,args.q_high)
        # Row medians outside the sample remove instrumental background only.
        background=np.median(np.c_[signal[:,:30],signal[:,-30:]],axis=1)
        weights=np.maximum(signal-background[:,None],0.)
        motor_x=scan.index.nominal_x_um
        centroid=(weights*motor_x).sum(axis=1)/weights.sum(axis=1)
        # Also examine support midpoints: scattering strength need not follow CT density.
        support=[]
        for w in weights:
            hits=np.flatnonzero(w>.1*w.max())
            support.append((motor_x[hits[0]]+motor_x[hits[-1]])/2)
        theta,distances,ys=ray_grid(scan,mapping)
        normal=np.c_[np.cos(np.deg2rad(theta)),np.sin(np.deg2rad(theta))]
        constant=np.ones((len(theta),1));design=np.c_[constant,normal]
        ray_centroid=(weights*distances).sum(axis=1)/weights.sum(axis=1)
        coefficients=np.linalg.lstsq(design,ray_centroid,rcond=None)[0]
        rawtheta=np.deg2rad(scan.index.nominal_angles)
        support_fit=np.linalg.lstsq(np.c_[constant,np.cos(rawtheta),np.sin(rawtheta)],support,rcond=None)[0]
        residual=ray_centroid-design@coefficients
        with h5py.File(args.ct_hdf5) as f:
            data=f[args.ct_dataset]
            row=int(np.rint(ys.flat[0]/.65+(data.shape[0]-1)/2))
            raw=np.asarray(data[row],dtype=float)
        raw=gaussian_filter(np.maximum(raw,0.),5/.65)
        components,_=label(raw>.05*raw.max());sizes=np.bincount(components.ravel());sizes[0]=0
        body=binary_fill_holes(components==sizes.argmax())
        centre=np.array(center_of_mass(body));origin=(np.array(raw.shape)-1)/2
        body_xz=(centre-origin)*[.65,-.65]
        # Use a bounded 5.2-µm CT grid and retain CT intensity/structure in projections.
        i,j=np.indices(raw[::8,::8].shape);xx=(i*8-origin[0])*.65;zz=-(j*8-origin[1])*.65
        keep=body[::8,::8];points=np.c_[xx[keep],zz[keep]];density=raw[::8,::8][keep]
        edges=np.r_[motor_x-2.5,motor_x[-1]+2.5]
        offsets=distances-motor_x
        def predictions(axis):
            return np.array([points@v-axis@v for v in normal])
        locations=predictions(body_xz)
        def score(correction,axis_delta=(0.,0.)):
            scores=[]
            for k,ray in enumerate(locations):
                # correction adds a constant to the beam reference in sample ray coordinates.
                motor=ray-np.asarray(axis_delta)@normal[k]-offsets[k,0]-correction
                predicted=np.histogram(motor,bins=edges,weights=density)[0]
                observed=weights[k]
                scores.append(float(np.corrcoef(gaussian_filter(predicted,1),gaussian_filter(observed,1))[0,1]) if predicted.std()>0 else 0.)
            return float(np.mean(scores))
        candidates=np.arange(-1000,1001,10.)
        coarse=np.array([score(c) for c in candidates]);best=float(candidates[coarse.argmax()])
        fit=minimize_scalar(lambda c:-score(c),bounds=(best-15,best+15),method='bounded')
        # Independently test ±5 µm around the specimen centre, no free large translation.
        best_axis=max(((score(fit.x,(dx,dz)),dx,dz) for dx in (-5.,0.,5.) for dz in (-5.,0.,5.)),key=lambda a:a[0])
        constrained_distance=ray_centroid-normal@body_xz
        constant_only=constrained_distance-constrained_distance.mean()
        result=dict(ct_slice=row,ct_specimen_centre_xz_um=body_xz.tolist(),
                    motor_x_range_um=motor_x[[0,-1]].tolist(),nominal_angles_deg=scan.index.nominal_angles[[0,-1]].tolist(),
                    motor_centroid_range_um=[float(centroid.min()),float(centroid.max())],
                    inferred_centroid_xz_um=coefficients[1:].tolist(),inferred_centroid_radius_um=float(np.linalg.norm(coefficients[1:])),
                    support_midpoint_sinusoid_amplitude_um=float(np.linalg.norm(support_fit[1:])),
                    sinusoid_residual_rms_um=float(np.sqrt(np.mean(residual**2))),
                    centred_axis_constant_only_residual_rms_um=float(np.sqrt(np.mean(constant_only**2))),
                    best_constant_reference_correction_um=float(fit.x),mean_profile_correlation=float(-fit.fun),
                    best_axis_test=dict(mean_profile_correlation=best_axis[0],delta_x_um=best_axis[1],delta_z_um=best_axis[2]))
        report['scans'][scan.name]=result
        profiles[scan.name+'_centroid']=ray_centroid;profiles[scan.name+'_theta']=theta
        print(scan.name,json.dumps(result),flush=True)
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'results.json').write_text(json.dumps(report,indent=2)+'\n')
    np.savez_compressed(args.output/'profiles.npz',**profiles)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ct-hdf5',type=Path,required=True);p.add_argument('--ct-dataset',default='data/recon_abs')
    p.add_argument('--band-cache',type=Path);p.add_argument('--q-low',type=float,default=.015);p.add_argument('--q-high',type=float,default=.05)
    p.add_argument('--output',type=Path,required=True);p.add_argument('scans',nargs='+',type=Path)
    check(p.parse_args())
