#!/usr/bin/env python3
"""Plot measured SWAXS sinograms and their motion in acquisition motor coordinates."""
import argparse
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from tomoswaxs.scattering.data import IntegratedScan


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--band-cache',type=Path);p.add_argument('--output',type=Path,required=True)
    p.add_argument('scans',nargs='+',type=Path);args=p.parse_args()
    count=len(args.scans);fig=plt.figure(figsize=(4.5*count,8.2),layout='constrained')
    grid=fig.add_gridspec(2,count,height_ratios=[1.6,1]);curves=fig.add_subplot(grid[1,:])
    colours=['#147d92','#bd4a25','#6358a6'];results={};images=[];top=[]
    for i,path in enumerate(args.scans):
        scan=IntegratedScan(path);index=scan.index;theta=index.nominal_angles
        cache=args.band_cache/f'{scan.name.removeprefix("scan-0")}-bands.npz' if args.band_cache else None
        if cache and cache.exists():
            with np.load(cache) as data:signal=data['bands'][:,:,0].copy()
        else:signal,_=scan.band_map(.015,.05)
        background=np.median(np.c_[signal[:,:30],signal[:,-30:]],axis=1)
        signal=np.maximum(signal-background[:,None],0.)
        actual_x=index.x_um.reshape(index.shape)
        centre=(signal*actual_x).sum(axis=1)/signal.sum(axis=1)
        edges=np.array([actual_x[k][np.flatnonzero(row>.1*row.max())[[0,-1]]] for k,row in enumerate(signal)])
        t=np.deg2rad(theta);A=np.c_[np.ones(len(t)),np.cos(t),np.sin(t)]
        fit=np.linalg.lstsq(A,centre,rcond=None)[0];rms=float(np.sqrt(np.mean((centre-A@fit)**2)))
        colour=colours[i%len(colours)]
        ax=fig.add_subplot(grid[0,i]);top.append(ax)
        im=ax.imshow(signal,origin='lower',aspect='auto',extent=[-3102.5,-997.5,88.2,271.8],cmap='magma',vmin=0,vmax=np.quantile(signal,.997))
        images.append(im)
        ax.plot(edges,theta,color='white',linewidth=.9,alpha=.9)
        ax.plot(centre,theta,color='#58e9ef',linewidth=1.5)
        ax.set(xlabel='Nominal swaxs_x (µm)',ylabel='tomo_ry (°)' if i==0 else '',yticks=[90,135,180,225,270],xticks=[-3000,-2500,-2000,-1500,-1000])
        ax.tick_params(axis='x',labelrotation=30)
        ax.set_title(f'{scan.name}\nswaxs_y = {index.y_um[0]:.2f} µm',fontsize=11)
        fine=np.linspace(90,270,361);angle=np.deg2rad(fine)
        curves.plot(fine,fit[0]+fit[1]*np.cos(angle)+fit[2]*np.sin(angle),color=colour,linewidth=1.5)
        curves.plot(theta,centre,'o',color=colour,markersize=3,label=f'{scan.name}: amplitude {np.hypot(*fit[1:]):.1f} µm; residual RMS {rms:.1f} µm')
        results[scan.name]=dict(motor_y_um=float(index.y_um[0]),constant_cos_sin_um=fit.tolist(),amplitude_um=float(np.hypot(*fit[1:])),residual_rms_um=rms,
                                centroid_um=centre.tolist(),angles_deg=theta.tolist(),support_10_percent_um=edges.tolist())
    curves.set(xlabel='tomo_ry (°)',ylabel='Recorded swaxs_x at signal centroid (µm)',xlim=(90,270),xticks=[90,120,150,180,210,240,270])
    curves.grid(alpha=.22);curves.legend(fontsize=9,loc='upper right')
    curves.set_title('Signal-centroid positions and constant + cosine + sine fits',fontsize=11)
    fig.suptitle('Measured SWAXS motion during rotation\nq = 0.015–0.05 Å⁻¹',fontsize=15)
    fig.supxlabel('Top: brightness = band-integrated signal after row-background subtraction; each scan has one fixed colour scale.\nCyan: intensity centroid. White: outermost positions above 10% of each row’s peak. Coordinates are acquisition motors.',fontsize=9)
    args.output.mkdir(parents=True,exist_ok=True)
    fig.savefig(args.output/'measured-swaxs-motion.png',dpi=120)
    (args.output/'measured-swaxs-motion.json').write_text(json.dumps(results,indent=2)+'\n')
    print(args.output/'measured-swaxs-motion.png')


if __name__=='__main__':main()
