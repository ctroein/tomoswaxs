"""Reviewable background registration proposals; Apply is the only mutation."""
import asyncio
from copy import deepcopy
import logging
import re
import uuid

import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .data import clamp_q_band
from .adjustment import adjust_registration,fit_parameters,fit_labels
from .projection import Cancellation,composite_image,display_range,projection_support
from .map_coordinates import map_grid,shared_x_range
from .registration import measurement_x_grid
from ..volume.source import ImportCancelled


class RegistrationAdjustment:
    def init_registration_adjustment(self):
        self._fit_generation=0;self._fit_pending=None;self._fit_task=None;self._fit_result=None
        self.state.update(show_registration_fit=False,registration_fit_busy=False,registration_fit_ready=False,
            registration_fit_status='',registration_fit_error='',registration_fit_rows=[],registration_fit_scores=[],
            registration_fit_scans=[],registration_fit_q_low=0.,registration_fit_q_high=1.,registration_fit_parameters=[],registration_fit_sigma=20.,
            registration_fit_limit=100.,registration_fit_token='',registration_fit_preview_scan=0,
            registration_fit_notice='',registration_fit_preview_scans=[],registration_fit_q_min=0.,registration_fit_q_max=1.,registration_fit_q_unit='')
        self.state.client_only('show_registration_fit','registration_fit_scans','registration_fit_q_low','registration_fit_q_high','registration_fit_parameters',
            'registration_fit_sigma','registration_fit_limit','registration_fit_preview_scan')
        self.server.controller.trigger('nim_registration_fit')(self.registration_fit_action)
        self.server.controller.on_server_exited.add(self.cancel_registration_adjustment)
        self.registration_fit_figure=go.Figure()

    def _fit_signature(self):
        return (self.state.sample_context,id(self.render_source),self.state.rotation_axis,
                tuple(id(scan) for scan in self.saxs_scans),deepcopy(self._saxs_config['placement']))

    def _fit_current(self,signature):
        return (self._saxs_config is not None and signature[:4]==(self.state.sample_context,id(self.render_source),self.state.rotation_axis,
                tuple(id(scan) for scan in self.saxs_scans)) and signature[-1]==self._saxs_config['placement'])

    def invalidate_registration_fit(self):
        if self._fit_result and not self._fit_current(self._fit_result['signature']):
            self._fit_result=None
            self.state.update(registration_fit_ready=False,registration_fit_token='',registration_fit_status='Registration changed')

    def cancel_registration_adjustment(self,**_):
        self._fit_generation+=1;self._fit_pending=None;self._fit_result=None
        self.state.update(show_registration_fit=False,registration_fit_busy=False,registration_fit_ready=False,registration_fit_token='')
        self.server.clear_state_client_cache('show_registration_fit')

    def registration_fit_action(self,action,options=None,context=None):
        if context!=self.state.sample_context:return
        try:
            if action=='close':self.cancel_registration_adjustment();return
            if self.state.volume_loading:raise ValueError('Sample loading is in progress.')
            if not self.saxs_scans or not self._saxs_config or not self.state.has_volume:
                raise ValueError('Open CT and SWAXS data to adjust registration.')
            if action=='open':
                self.cancel_registration_adjustment()
                scans=self.saxs_scans;low=max(float(s.q[0]) for s in scans);high=min(float(s.q[-1]) for s in scans)
                if low>=high or len({s.q_unit for s in scans})!=1:raise ValueError('The scans need compatible q ranges and units.')
                band_low=self.state.swaxs_q_low;band_high=self.state.swaxs_q_high
                if band_low is None or band_high is None or not low<=band_low<band_high<=high:band_low,band_high=low,high
                source=self.render_source
                if any(len(s.index.nominal_x_um)<2 for s in scans):raise ValueError('At least two X positions are needed for registration adjustment.')
                level=next((x['level'] for x in source.level_options(128) if x['fits']),len(source.images)-1)
                sigma=max(4*float(np.median(np.abs(np.diff(s.index.nominal_x_um)))) for s in scans)
                sigma=max(sigma,2*float(max(source.geometry(source.images[level])[0]))*1000)
                parameters=fit_parameters(self._saxs_config['placement'])
                self.state.update(show_registration_fit=True,registration_fit_error='',registration_fit_status='',registration_fit_notice='',
                    registration_fit_rows=[],registration_fit_scores=[],registration_fit_q_min=low,registration_fit_q_max=high,registration_fit_q_unit=re.sub('angstrom','Å',scans[0].q_unit,flags=re.IGNORECASE),registration_fit_sigma=round(sigma,4),registration_fit_limit=round(max(5*sigma,20),4),
                    registration_fit_scans=[dict(value=i,label=self.state.saxs_sources[i]['label'],selected=True) for i in range(len(scans))],
                    registration_fit_q_low=band_low,registration_fit_q_high=band_high,
                    registration_fit_parameters=[dict(key=key,label=label.removesuffix(' (µm)'),selected=True) for key,label in zip(parameters,fit_labels(self._saxs_config['placement']))])
                self.registration_fit_figure=go.Figure();self.registration_fit_plot.update(self.registration_fit_figure)
                return
            if action=='preview':self.paint_registration_fit(int(options['scan']));return
            if action!='run':raise ValueError('Unknown registration action.')
            opts=self.validate_registration_fit_options(options)
            self._fit_generation+=1;self._fit_result=None
            self._fit_pending=(self._fit_generation,self._fit_signature(),opts)
            self.state.update(registration_fit_busy=True,registration_fit_ready=False,registration_fit_error='',registration_fit_status='Preparing comparison',
                              registration_fit_rows=[],registration_fit_scores=[],registration_fit_notice='')
            if self._fit_task is None or self._fit_task.done():self._fit_task=asyncio.create_task(self._registration_fit_worker())
        except (ValueError,TypeError,KeyError) as error:self.state.registration_fit_error=str(error)
        self.state.flush()

    def validate_registration_fit_options(self,options):
        indices=options['scans'];band=options['band'];parameters=options['parameters']
        if not isinstance(indices,list) or not indices or len(set(indices))!=len(indices) or any(type(i) is not int or not 0<=i<len(self.saxs_scans) for i in indices):
            raise ValueError('Select scans to compare.')
        allowed=fit_parameters(self._saxs_config['placement'])
        if not isinstance(parameters,list) or not parameters or len(set(parameters))!=len(parameters) or any(k not in allowed for k in parameters):raise ValueError('Select registration parameters to adjust.')
        sigma=float(options['sigma_um']);limit=float(options['limit_um'])
        if not np.isfinite([sigma,limit]).all() or sigma<=0 or limit<=0:raise ValueError('Smoothing and search range must be positive finite values.')
        scans=[self.saxs_scans[i] for i in indices]
        if len({s.q_unit for s in scans})!=1:raise ValueError('The scans need matching q units.')
        low,high=float(band['low']),float(band['high'])
        low,high=clamp_q_band(low,high,max(float(s.q[0]) for s in scans),min(float(s.q[-1]) for s in scans))
        return dict(scans=indices,band=(low,high),parameters=parameters,sigma_um=sigma,limit_um=limit)

    async def _registration_fit_worker(self):
        while self._fit_pending:
            generation,signature,opts=self._fit_pending;self._fit_pending=None
            stale=lambda:generation!=self._fit_generation or not self._fit_current(signature)
            cancel=Cancellation(stale);loop=asyncio.get_running_loop()
            def progress(message):
                def publish():
                    if not stale():self.state.registration_fit_status=message;self.state.flush()
                loop.call_soon_threadsafe(publish)
            try:
                scans=[self.saxs_scans[i] for i in opts['scans']];values=[]
                for scan in scans:
                    each=[]
                    for low,high in [opts['band']]:
                        progress(f'Reading {scan.name}, q {low:g}–{high:g}')
                        each.append(await asyncio.to_thread(self._band_cache.read,scan,low,high,stale))
                    values.append(each)
                progress('Preparing CT overview')
                volume=await asyncio.to_thread(self._projection_cache.volume,self.render_source,128,cancel,opts['sigma_um'])
                result=await asyncio.to_thread(adjust_registration,scans,signature[-1],signature[2],volume,self._projection_cache,
                    [opts['band']],values,opts['parameters'],opts['limit_um'],opts['sigma_um'],cancel,progress)
                if stale():continue
                token=uuid.uuid4().hex
                self._fit_result=dict(signature=signature,options=opts,result=result,scans=scans,values=values,volume=volume,token=token)
                rows=[]
                for key,label in zip(fit_parameters(signature[-1]),fit_labels(signature[-1])):
                    before=signature[-1][key];after=result.mapping[key]
                    if key in ('beam_shift_x_um','reference_x_um'):
                        other='reference_x_um' if key=='beam_shift_x_um' else None
                        if other:before+=signature[-1][other];after+=result.mapping[other]
                    tooltip=('Horizontal SWAXS beam position at CT reference motor settings; beam-centre shift + reference correction.' if key=='beam_shift_x_um' else 'Reference correction from the manual origin.' if key=='reference_x_um' else 'Axis location in CT coordinates.')
                    rows.append(dict(label=label,before=f'{before:.3f}',after=f'{after:.3f}',delta=f'{after-before:+.3f}',tooltip=tooltip))
                scores=[]
                for record in result.scores:
                    scores.append(dict(scan=scans[record['scan']].name,
                        before=f"{record['before']['all']:.4f}",after=f"{record['after']['all']:.4f}",
                        validation_before=f"{record['before']['validation']:.4f}",validation_after=f"{record['after']['validation']:.4f}"))
                notes=[]
                if result.at_bound:notes.append('The proposal reaches the search limit.')
                if not result.converged:notes.append('The optimizer stopped before convergence.')
                if np.mean([r['after']['validation']-r['before']['validation'] for r in result.scores])<0:notes.append('Agreement decreased at held-out angles.')
                changed=any(abs(delta)>1e-5 for delta in result.deltas.values())
                if not changed:notes.append('No improvement found within this search range.')
                self.state.update(registration_fit_rows=rows,registration_fit_scores=scores,registration_fit_token=token,
                    registration_fit_ready=changed,registration_fit_busy=False,registration_fit_status='Proposal ready' if changed else 'Comparison complete',
                    registration_fit_notice=' '.join(notes),registration_fit_preview_scans=[dict(value=i,label=s.name) for i,s in enumerate(scans)],
                    registration_fit_preview_scan=0)
                self.paint_registration_fit(0)
            except ImportCancelled:pass
            except Exception as error:
                logging.getLogger(__name__).exception('Could not adjust registration')
                if generation==self._fit_generation:self.state.update(registration_fit_error=str(error),registration_fit_ready=False)
            finally:
                if generation==self._fit_generation:
                    self.state.registration_fit_busy=False
                    if stale():self.state.update(registration_fit_ready=False,registration_fit_error='The sample or registration changed. Estimate again.')
                    self.state.flush()

    def paint_registration_fit(self,index):
        if not self._fit_result:return
        fit=self._fit_result;result=fit['result']
        if not 0<=index<len(fit['scans']):raise ValueError('Choose an available preview.')
        scan=fit['scans'][index];measured,coverage=fit['values'][index][0]
        coordinates=measurement_x_grid(scan,fit['signature'][-1],'sample')
        x,swaxs,covered,_=map_grid(coordinates,measured,coverage)
        ct=[map_grid(coordinates,values,np.ones_like(values))[1] for values in (result.baseline[index],result.proposed[index])]
        supports=[]
        for mapping in (fit['signature'][-1],result.mapping):
            support=projection_support(fit['volume'],scan,mapping,fit['signature'][2])
            supports.append(map_grid(coordinates,np.where(support,0.,np.nan),np.ones_like(measured))[1])
        shared=shared_x_range(x,swaxs,*supports)
        figure=make_subplots(rows=1,cols=2,subplot_titles=('Current','Proposed'))
        xr=display_range(np.concatenate(ct));sr=display_range(swaxs)
        for column,values in enumerate(ct,1):
            suffix='' if column==1 else '2'
            image=composite_image(swaxs,values,x,scan.index.nominal_angles,sr,xr)
            image.update(xref='x'+suffix,yref='y'+suffix)
            figure.add_layout_image(image)
            figure.add_trace(go.Heatmap(x=x,y=scan.index.nominal_angles,z=np.zeros_like(values),showscale=False,
                colorscale=[[0,'rgba(0,0,0,0)'],[1,'rgba(0,0,0,0)']],customdata=np.stack([swaxs,values,covered],axis=-1),
                hovertemplate='X=%{x:.2f} µm<br>Rotation=%{y:.2f}°<br>SWAXS=%{customdata[0]:.5g}<br>CT=%{customdata[1]:.5g}<extra></extra>'),row=1,col=column)
            figure.update_xaxes(title_text='X relative to sample (µm)',fixedrange=True,range=shared,autorange=shared is None,row=1,col=column)
            figure.update_yaxes(title_text='Rotation (°)' if column==1 else '',fixedrange=True,row=1,col=column)
        figure.update_layout(template='plotly_dark',margin=dict(l=50,r=12,t=30,b=45),dragmode=False,font=dict(size=14),autosize=True)
        self.registration_fit_figure=figure;self.registration_fit_plot.update(figure)

    def apply_registration_fit(self,token,options=None):
        fit=self._fit_result
        if not fit or token!=fit['token']:raise ValueError('Estimate a registration before applying it.')
        if not self._fit_current(fit['signature']):raise ValueError('The sample or registration changed. Estimate again.')
        if options is not None and self.validate_registration_fit_options(options)!=fit['options']:raise ValueError('Options changed. Estimate again before applying.')
        result=fit['result'];mapping=deepcopy(result.mapping)
        mapping['estimation']=dict(method='CT–SWAXS profile fit',sigma_um=result.sigma_um,bands=result.bands,q_unit=fit['scans'][0].q_unit,
            scans=[str(s.path) for s in fit['scans']],parameters=result.parameters,
            values={key:mapping[key] for key in result.parameters},scores=result.scores)
        if any(key in result.parameters for key in ('axis_x_um','axis_z_um')):mapping['axis_source']='CT–SWAXS profile fit'
        self.receive_saxs_selection(dict(scan=int(self.state.saxs_scan),row=int(self.state.saxs_row),column=int(self.state.saxs_column),placement=mapping),self.state.sample_context)
        self.cancel_registration_adjustment()
