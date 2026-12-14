"""Latest-request scheduling for the linked scalar tomography panel."""
import asyncio
from collections import OrderedDict
from copy import deepcopy
import json
import logging
import re
import threading
import numpy as np
import plotly.graph_objects as go
from .data import clamp_q_band
from .tomography import reconstruct,ct_plane,beam_path
from ..volume.source import ImportCancelled


class SwaxsTomography:
    def init_tomography(self):
        self._tomo_enabled=False;self._tomo_generation=0;self._tomo_pending=None;self._tomo_task=None
        self._tomo_key=None;self._tomo_cancel=threading.Event();self._tomo_data=None;self._tomo_ct=None;self._tomo_scan=None
        self._tomo_bands=OrderedDict();self._tomo_images=OrderedDict()
        self.state.update(tomo_low=.015,tomo_high=.05,tomo_low_input=.015,tomo_high_input=.05,
                          tomo_q_min=None,tomo_q_max=None,tomo_unit='Å⁻¹',tomo_ray=[[],[]],tomo_ray_visible=True,tomo_show_beam=True,tomo_display='overlay',tomo_loading=False,tomo_error='')
        self.state.client_only('tomo_low_input','tomo_high_input')
        self.server.controller.trigger('nim_tomography')(self.tomography_options)
        self.state.change('rotation_axis')(lambda **_:self.request_tomography())
        self.state.change('contrast_low','contrast_high')(lambda **_:self.paint_tomography())
        self.server.controller.on_server_exited.add(lambda **_:self._tomo_cancel.set())

    def reset_tomography(self):
        self._tomo_generation+=1;self._tomo_pending=None;self._tomo_key=None;self._tomo_cancel.set()
        self._tomo_data=None;self._tomo_ct=None;self._tomo_bands.clear();self._tomo_images.clear()
        self.state.update(tomo_loading=False,tomo_error='',tomo_q_min=None,tomo_q_max=None)
        self.paint_tomography()

    def tomography_options(self,options,context=None):
        if context!=self.state.sample_context:return
        if 'enabled' in options:
            enabled=options['enabled'] is True
            if enabled==self._tomo_enabled:
                if enabled:self.request_tomography()
                return
            self._tomo_enabled=enabled
            if not enabled:
                self._tomo_generation+=1;self._tomo_pending=None;self._tomo_key=None;self._tomo_cancel.set()
                self.state.tomo_loading=False;return
        try:
            if 'low' in options or 'high' in options:
                low,high=float(options['low']),float(options['high'])
                if not self.saxs_scans:return
                scan=self.saxs_scans[int(self.state.saxs_scan)]
                low,high=clamp_q_band(low,high,float(scan.q[0]),float(scan.q[-1]))
                self.state.update(tomo_low=low,tomo_high=high)
            if 'display' in options:
                if options['display'] not in ('swaxs','ct','overlay'):raise ValueError('Choose a tomography display.')
                self.state.tomo_display=options['display']
            if 'show_beam' in options:
                if type(options['show_beam']) is not bool:raise ValueError('Choose whether to show the beam.')
                self.state.tomo_show_beam=options['show_beam']
            if self._saxs_config is not None and any(k in options for k in ('low','high','display','show_beam')):
                self._saxs_config['tomography']=dict(low=self.state.tomo_low,high=self.state.tomo_high,display=self.state.tomo_display,show_beam=bool(self.state.tomo_show_beam))
                self.persist_saxs()
            self.state.tomo_error=''
            if set(options)=={'show_beam'}:self.update_tomography_marker()
            else:self.request_tomography();self.paint_tomography()
        except (ValueError,TypeError,KeyError) as error:self.state.tomo_error=str(error)

    def request_tomography(self):
        if not self._tomo_enabled or not self.saxs_scans or not self._saxs_config:return
        scan=self.saxs_scans[int(self.state.saxs_scan)];m=deepcopy(self._saxs_config['placement'])
        settings=self._saxs_config.get('tomography',{})
        low=float(settings.get('low',max(float(scan.q[0]),.015)))
        high=float(settings.get('high',min(float(scan.q[-1]),.05)))
        try:low,high=clamp_q_band(low,high,float(scan.q[0]),float(scan.q[-1]))
        except ValueError:low,high=float(scan.q[0]),float(scan.q[-1])
        self.state.update(tomo_low=low,tomo_high=high,tomo_q_min=float(scan.q[0]),tomo_q_max=float(scan.q[-1]),tomo_display=settings.get('display','overlay'),tomo_show_beam=settings.get('show_beam',True),
                          tomo_unit=re.sub('angstrom','Å',scan.q_unit,flags=re.I))
        source=self.volume_source;axis=self.state.rotation_axis;context=self.state.sample_context
        key=(id(scan),low,high,json.dumps({k:v for k,v in m.items() if not k.startswith('centre_')},sort_keys=True),id(source),axis,context)
        if key==self._tomo_key:
            self.update_tomography_marker();return
        self._tomo_generation+=1;self._tomo_cancel.set();self._tomo_cancel=threading.Event()
        self._tomo_key=key;self._tomo_pending=(self._tomo_generation,key,scan,m,source,axis,self._tomo_cancel)
        self.state.update(tomo_loading=True,tomo_error='')
        if self._tomo_scan!=id(scan):
            self._tomo_data=None;self._tomo_ct=None;self.paint_tomography()
        try:asyncio.get_running_loop()
        except RuntimeError:
            self._tomo_key=None;self._tomo_pending=None;self.state.tomo_loading=False;return
        if self._tomo_task is None or self._tomo_task.done():self._tomo_task=asyncio.create_task(self._tomography_worker())

    @staticmethod
    def _remember_tomography(cache,key,value):
        cache[key]=value;cache.move_to_end(key)
        while len(cache)>4:cache.popitem(last=False)

    async def _tomography_worker(self):
        while self._tomo_pending:
            generation,key,scan,m,source,axis,cancel=self._tomo_pending;self._tomo_pending=None
            stale=lambda:cancel.is_set() or generation!=self._tomo_generation or key[-1]!=self.state.sample_context
            try:
                bandkey=key[:3]
                band=self._tomo_bands.get(bandkey)
                if band is None:
                    band=await asyncio.to_thread(scan.band_map,key[1],key[2],stale)
                    if stale() or band is None:continue
                    self._remember_tomography(self._tomo_bands,bandkey,band)
                projection={k:v for k,v in m.items() if not k.startswith('centre_') and k not in ('axis_x_um','axis_z_um','legacy_placement','registration_status')}
                imagekey=(*bandkey,json.dumps(projection,sort_keys=True))
                image=self._tomo_images.get(imagekey)
                if image is None:
                    image=await asyncio.to_thread(reconstruct,scan,m,band,cancel)
                    if stale():continue
                    self._remember_tomography(self._tomo_images,imagekey,image)
                if stale():continue
                self._tomo_data=image;self._tomo_ct=None;self._tomo_scan=id(scan)
                self.paint_tomography();self.state.flush()
                if source is not None:
                    plane=await asyncio.to_thread(ct_plane,source,axis,m,scan,image,self._detail_cache,cancel)
                    if stale():continue
                    if not np.isfinite(plane).any():raise ValueError('The registered CT section is outside the tomography view.')
                    self._tomo_ct=plane
                self.paint_tomography()
            except ImportCancelled:pass
            except Exception as error:
                logging.getLogger(__name__).exception('Could not reconstruct SWAXS tomography')
                if not stale():self.state.tomo_error=f'{type(error).__name__}: {error}';self._tomo_key=None
            finally:
                if not stale():self.state.tomo_loading=False
                self.state.flush()

    def ensure_tomography(self):
        if hasattr(self,'tomo_figure'):return
        self.tomo_figure=go.Figure(go.Heatmap(colorscale='Magma',colorbar=dict(thickness=12,title='SWAXS',xanchor='left',xpad=10),hoverongaps=False,
            hovertemplate='X=%{x:.4f} µm<br>Z=%{y:.4f} µm<br>Scattering=%{z:.5g}<extra></extra>'))
        self.tomo_figure.add_trace(go.Heatmap(colorscale=[[0,'rgba(0,0,0,0)'],[1,'rgb(0,230,230)']],showscale=False,
            hoverinfo='skip',opacity=.5,hoverongaps=False))
        self.tomo_figure.add_trace(go.Scatter(mode='lines',line=dict(color='#5dd9ff',width=1.5),hoverinfo='skip',showlegend=False))
        self.tomo_figure.update_layout(template='plotly_dark',font=dict(size=14),margin=dict(l=55,r=65,t=8,b=48),
            xaxis=dict(title='Sample X (µm)',constrain='domain'),yaxis=dict(title='Sample Z (µm)',scaleanchor='x',scaleratio=1,constrain='domain'),
            annotations=[dict(text='No SWAXS data loaded',xref='paper',yref='paper',x=.5,y=.5,showarrow=False)])

    def paint_tomography(self):
        if not hasattr(self,'tomo_figure') or not hasattr(self,'tomo_plot'):return
        figure=self.tomo_figure;image=self._tomo_data
        if image is None:
            self.state.update(tomo_ray=[[],[]],tomo_ray_visible=False)
            for trace in figure.data:trace.x=[];trace.y=[]
            figure.data[0].z=np.empty((0,0));figure.data[1].z=np.empty((0,0))
            figure.layout.annotations=[dict(text='Reconstructing…' if self.state.tomo_loading else 'No SWAXS data loaded',xref='paper',yref='paper',x=.5,y=.5,showarrow=False)]
        else:
            mode=self.state.tomo_display;heat,ct,_=figure.data
            heat.x=heat.y=ct.x=ct.y=image.grid;heat.z=image.values
            heat.visible=mode!='ct';heat.showscale=mode!='ct'
            finite=image.values[np.isfinite(image.values)&(image.values>0)]
            heat.zmin=0;heat.zmax=float(np.percentile(finite,99)) if len(finite) else 1.
            ct.z=self._tomo_ct if self._tomo_ct is not None else np.full_like(image.values,np.nan)
            ct.visible=mode!='swaxs';ct.opacity=1. if mode=='ct' else .5
            ct.colorscale='Gray' if mode=='ct' else [[0,'rgba(0,0,0,0)'],[1,'rgb(0,230,230)']]
            ct.zmin,ct.zmax=float(self.state.contrast_low),float(self.state.contrast_high)
            figure.layout.annotations=[]
            scan=self.saxs_scans[int(self.state.saxs_scan)] if self.saxs_scans else None
            figure.layout.uirevision=str(scan.path) if scan else ''
            from scipy.ndimage import gaussian_filter,label,find_objects
            smooth=gaussian_filter(image.values,1.);labels,count=label(smooth>.05*float(smooth.max()))
            figure.layout.xaxis.range=[float(image.grid[0]),float(image.grid[-1])]
            figure.layout.yaxis.range=[float(image.grid[0]),float(image.grid[-1])]
            if count:
                sizes=np.bincount(labels.ravel());sizes[0]=0;region=find_objects(labels)[int(sizes.argmax())-1]
                z,x=region;pad=40.
                figure.layout.xaxis.range=[float(image.grid[x.start]-pad),float(image.grid[x.stop-1]+pad)]
                figure.layout.yaxis.range=[float(image.grid[z.start]-pad),float(image.grid[z.stop-1]+pad)]
            self.update_tomography_marker()
        self.tomo_plot.update(figure)

    def update_tomography_marker(self):
        if not self._tomo_enabled or not hasattr(self,'tomo_figure') or self._tomo_data is None or not self.saxs_scans:return
        scan=self.saxs_scans[int(self.state.saxs_scan)]
        if id(scan)!=self._tomo_scan:return
        points=beam_path(scan,self._saxs_config['placement'],int(self.state.saxs_row),int(self.state.saxs_column),self._tomo_data.grid)
        self.tomo_figure.data[2].x,self.tomo_figure.data[2].y=points
        self.tomo_figure.data[2].visible=bool(self.state.tomo_show_beam)
        self.state.tomo_ray_visible=bool(self.state.tomo_show_beam)
        self.state.tomo_ray=points.tolist()
