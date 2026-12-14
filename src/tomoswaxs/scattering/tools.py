"""Pinned measured curves and linked scan-map tools."""
import asyncio
from copy import deepcopy
import logging
import re
from types import SimpleNamespace

import numpy as np
import plotly.graph_objects as go
from .data import clamp_q_band
from .registration import measurement_x_grid,COORDINATE_LABELS
from .map_coordinates import map_grid,shared_x_range
from .projection import Cancellation,geometry_key,display_range,composite_image,projection_support
from .projection_cache import ProjectionCache,BandCache
from ..volume.source import ImportCancelled


PIN_COLOURS=('#e69f00','#56b4e9','#009e73','#cc79a7','#d55e00','#8c8cff','#b3a600','#f08080')
MAX_PINS=16


class SwaxsTools:
    def init_swaxs_tools(self):
        self._projection_cache=ProjectionCache();self._band_cache=BandCache()
        self._pinned_curves={}
        self._curve_identity=None
        self._pin_serial=0
        self._map_generation=0
        self._map_key=None
        self._map_pending=None
        self._map_task=None
        self._map_enabled=False
        self._map_values=None;self._map_coverage=None;self._map_display_key=None
        self._map_band_key=None;self._map_ct_key=None;self._map_ct_values=None;self._map_ct_volume=None
        self.state.update(swaxs_pins=[],swaxs_current={},swaxs_show_current=True,swaxs_show_legend=True,swaxs_tools_error='')
        self.state.update(swaxs_q_low=None,swaxs_q_high=None,swaxs_q_min=None,swaxs_q_max=None,swaxs_q_decimals=6,swaxs_q_unit='',swaxs_map_loading=False,
                          swaxs_q_low_input='',swaxs_q_high_input='',swaxs_map_generation=self._map_generation,swaxs_map_rendered=-1,swaxs_map_error='',swaxs_map_scan=-1,swaxs_map_x=[],swaxs_map_angles=[],swaxs_map_columns=[])
        self.state.swaxs_map_coordinate='sample'
        self.state.swaxs_map_display='swaxs'
        self.state.swaxs_map_zoom=False
        self.state.client_only('swaxs_q_low_input','swaxs_q_high_input','swaxs_map_rendered')
        self.server.controller.trigger('nim_swaxs_pin')(self.pin_swaxs_curve)
        self.server.controller.trigger('nim_swaxs_remove')(self.remove_swaxs_curve)
        self.state.change('swaxs_show_current','swaxs_show_legend')(self.current_curve_visibility)
        self.server.controller.trigger('nim_swaxs_visible')(self.set_swaxs_curve_visible)
        self.server.controller.trigger('nim_swaxs_band')(self.set_swaxs_band)
        self.server.controller.trigger('nim_swaxs_map_open')(self.open_swaxs_map)
        self.server.controller.trigger('nim_swaxs_coordinates')(self.set_swaxs_map_coordinates)
        self.server.controller.trigger('nim_swaxs_map_display')(self.set_swaxs_map_display)
        self.server.controller.trigger('nim_swaxs_map_zoom')(self.set_swaxs_map_zoom)
        self.state.change('rotation_axis')(lambda **_:self.request_swaxs_map())

    def reset_swaxs_tools(self):
        self._projection_cache.clear();self._band_cache.clear()
        if hasattr(self,'_fit_generation'):self.cancel_registration_adjustment()
        if hasattr(self,'_tomo_generation'):self.reset_tomography()
        self._pinned_curves.clear()
        self._curve_identity=None
        self._map_generation+=1
        self._map_key=None;self._map_pending=None;self._map_enabled=False
        self._map_values=None;self._map_coverage=None;self._map_display_key=None
        self._map_band_key=None;self._map_ct_key=None;self._map_ct_values=None;self._map_ct_volume=None
        self.state.swaxs_map_display='swaxs'
        self.state.swaxs_map_zoom=False
        self.state.update(swaxs_pins=[],swaxs_current={},swaxs_show_current=True,swaxs_tools_error='')
        self.state.update(swaxs_q_low=None,swaxs_q_high=None,swaxs_q_min=None,swaxs_q_max=None,swaxs_q_decimals=6,swaxs_q_unit='',swaxs_map_loading=False,
                          swaxs_map_generation=self._map_generation,swaxs_map_rendered=-1,swaxs_map_error='',swaxs_map_scan=-1,swaxs_map_x=[],swaxs_map_angles=[],swaxs_map_columns=[])
        if hasattr(self,'band_figure'):
            self.band_figure.layout.images=[]
            self.band_figure.data[0].opacity=1
            self.band_figure.data[0].z=np.empty((0,0))
            self.band_figure.data[0].x=[];self.band_figure.data[0].y=[];self.band_figure.data[0].customdata=[]
            self.band_figure.data[1].x=[];self.band_figure.data[1].y=[]
            self.band_figure.layout.annotations=[dict(text='No SWAXS data loaded',xref='paper',yref='paper',x=.5,y=.5,showarrow=False)]
            self.band_map.update(self.band_figure)

    def current_curve_visibility(self,**_):
        if hasattr(self,'curve_figure'):
            self.update_comparison_traces()
            self.curve.update(self.curve_figure)

    def pin_swaxs_curve(self,context=None):
        if context!=self.state.sample_context:return
        try:
            if self.state.saxs_loading or self._curve_identity is None:
                raise ValueError('Wait for the selected measurement to load.')
            scan_index,row,column=self._curve_identity
            if any(pin['selection']==[scan_index,row,column] for pin in self.state.swaxs_pins):return
            if len(self._pinned_curves)>=MAX_PINS:
                raise ValueError(f'Remove a pinned curve before adding more than {MAX_PINS}.')
            scan=self.saxs_scans[scan_index]
            self._pin_serial+=1;identifier=str(self._pin_serial)
            used={pin['colour'] for pin in self.state.swaxs_pins}
            colour=next((c for c in PIN_COLOURS if c not in used),PIN_COLOURS[(self._pin_serial-1)%len(PIN_COLOURS)])
            q,_,_,iq=self.signal
            self._pinned_curves[identifier]=(q.copy(),iq.copy(),scan.q_unit)
            self.state.swaxs_pins=[*self.state.swaxs_pins,dict(id=identifier,colour=colour,visible=True,selection=[scan_index,row,column])]
            self.state.swaxs_tools_error=''
            self.current_curve_visibility()
        except (ValueError,IndexError) as error:self.state.swaxs_tools_error=str(error)

    def remove_swaxs_curve(self,identifier,context=None):
        if context!=self.state.sample_context:return
        self._pinned_curves.pop(str(identifier),None)
        self.state.swaxs_pins=[pin for pin in self.state.swaxs_pins if pin['id']!=str(identifier)]
        self.state.swaxs_tools_error=''
        self.current_curve_visibility()

    def set_swaxs_curve_visible(self,identifier,visible,context=None):
        if context!=self.state.sample_context or type(visible) is not bool:return
        self.state.swaxs_pins=[{**pin,'visible':visible} if pin['id']==str(identifier) else pin for pin in self.state.swaxs_pins]
        self.current_curve_visibility()

    def comparison_coordinates(self,selection):
        scan_index,row,column=selection;scan=self.saxs_scans[scan_index]
        n=scan.index.frame(row,column)
        mapping=self._saxs_config['placement']
        return float(scan.index.nominal_x_um[column]),float(scan.index.y_um[n]),float(scan.index.nominal_angles[row])

    def comparison_description(self,selection):
        scan_index,row,column=selection;scan=self.saxs_scans[scan_index]
        n=scan.index.frame(row,column)
        x,y,angle=self.comparison_coordinates(selection)
        number=lambda value,digits=4:format(round(value,digits),f'.{digits}f').rstrip('0').rstrip('.')
        label=f'Y {number(y,2)} µm, swaxs_x {number(x,2)} µm, {number(angle,2)}°'
        details=f'{scan.path.name}\nFrame {n}\nMotor X: {number(scan.index.x_um[n])} µm\nMotor Y: {number(scan.index.y_um[n])} µm\nMotor rotation: {number(scan.index.angle_deg[n])}°'
        return dict(x=number(x),y=number(y),angle=number(angle),label=label,details=details)

    def refresh_comparison_labels(self):
        pins=[{**pin,**self.comparison_description(pin['selection'])} for pin in self.state.swaxs_pins]
        if pins!=self.state.swaxs_pins:self.state.swaxs_pins=pins
        current=self.comparison_description(self._curve_identity) if self._curve_identity is not None else {}
        if current!=self.state.swaxs_current:self.state.swaxs_current=current

    def update_comparison_traces(self):
        self.refresh_comparison_labels()
        figure=self.curve_figure
        current=figure.data[0]
        current.name='Current';current.showlegend=True
        current.visible=bool(self.state.swaxs_show_current)
        # Preserve existing trace objects when only the current measurement changes.
        wanted=[pin['id'] for pin in self.state.swaxs_pins]
        existing={trace.uid:trace for trace in figure.data[1:]}
        current_unit=self.saxs_scans[self.state.saxs_scan].q_unit if self.saxs_scans else None
        compatible=[key for key in wanted if self._pinned_curves[key][2]==current_unit]
        unit_notice='Pinned curves use different q units. Select their scan to compare them.'
        if self.state.swaxs_tools_error==unit_notice:self.state.swaxs_tools_error=''
        figure.data=(current,*(existing[key] for key in compatible if key in existing))
        for pin in self.state.swaxs_pins:
            q,iq,unit=self._pinned_curves[pin['id']]
            if unit!=current_unit:
                self.state.swaxs_tools_error=unit_notice
                continue
            if pin['id'] not in existing:
                figure.add_trace(go.Scatter(x=q,y=iq,mode='lines',name=pin['label'],uid=pin['id'],
                    line=dict(color=pin['colour'],width=1.5),meta=dict(pinned=True)))
            trace=next(trace for trace in figure.data[1:] if trace.uid==pin['id'])
            trace.name=pin['label'];trace.visible=pin['visible']
            trace.hovertemplate=pin['label']+'<br>q=%{x:.5g}<br>I(q)=%{y:.5g}<extra></extra>'
        figure.layout.showlegend=bool(wanted) and bool(self.state.swaxs_show_legend)
        figure.layout.legend=dict(orientation='h',x=0,y=1,yanchor='bottom',itemclick=False,itemdoubleclick=False)

    def mark_swaxs_band(self):
        low,high=self.state.swaxs_q_low,self.state.swaxs_q_high
        self.curve_figure.layout.shapes=[] if low is None or high is None else [dict(type='rect',
            xref='x',yref='paper',x0=low,x1=high,y0=0,y1=1,line_width=0,fillcolor='#84909f',opacity=.2,layer='below')]

    def open_swaxs_map(self,context=None):
        if context!=self.state.sample_context or not self.saxs_scans:return
        self._map_enabled=True
        self.request_swaxs_map()

    def set_swaxs_band(self,low,high,context=None):
        if context!=self.state.sample_context or not self.saxs_scans:return
        try:
            low,high=float(low),float(high)
            scan=self.saxs_scans[self.state.saxs_scan]
            low,high=clamp_q_band(low,high,scan.covered_q_min,float(scan.q[-1]))
            self.state.update(swaxs_q_low=low,swaxs_q_high=high,swaxs_map_error='')
            self._map_enabled=True;self.request_swaxs_map()
        except (TypeError,ValueError) as error:self.state.swaxs_map_error=str(error)

    def request_swaxs_map(self):
        if not self._map_enabled or not self.saxs_scans:return
        index=int(self.state.saxs_scan);scan=self.saxs_scans[index]
        try:minimum=scan.covered_q_min
        except ValueError as error:
            self._map_generation+=1;self._map_key=None;self._map_pending=None
            self.state.update(swaxs_q_min=None,swaxs_q_low=None,swaxs_map_loading=False,
                swaxs_map_generation=self._map_generation,swaxs_map_error=str(error))
            self.state.flush();return
        low,high=self.state.swaxs_q_low,self.state.swaxs_q_high
        try:low,high=clamp_q_band(low,high,minimum,float(scan.q[-1]))
        except (ValueError,TypeError):low,high=minimum,float(scan.q[-1])
        spacing=np.diff(scan.q);spacing=spacing[spacing>0]
        decimals=min(16,max(0,int(np.ceil(-np.log10(float(spacing.min()))))+2)) if len(spacing) else 6
        self.state.update(swaxs_q_low=low,swaxs_q_high=high,swaxs_q_min=minimum,swaxs_q_max=float(scan.q[-1]),swaxs_q_decimals=decimals,
                          swaxs_q_unit=re.sub('angstrom','Å',scan.q_unit,flags=re.IGNORECASE))
        mapping=deepcopy(self._saxs_config['placement']);axis=self.state.rotation_axis
        source=self.render_source if self.state.has_volume else None
        needs_ct=self.state.swaxs_map_display!='swaxs'
        bandkey=(id(scan),low,high,self.state.sample_context)
        ctkey=(id(scan),id(source),axis,geometry_key(mapping),self.state.sample_context)
        key=(bandkey,ctkey,needs_ct,self.state.swaxs_map_display!='ct',self.state.sample_context)
        if key==self._map_key:
            self.update_swaxs_map_marker();return
        self.mark_swaxs_band();self.curve.update(self.curve_figure)
        self._map_key=key;self._map_generation+=1
        self._map_pending=(self._map_generation,key,index,scan,low,high,mapping,axis,source)
        self.state.update(swaxs_map_loading=True,swaxs_map_generation=self._map_generation,swaxs_map_error='')
        self.state.flush()
        if self._map_task is None or self._map_task.done():self._map_task=asyncio.create_task(self._read_swaxs_maps())

    def set_swaxs_map_display(self,mode,context=None):
        if context!=self.state.sample_context:return
        if mode not in ('swaxs','ct','both'):
            self.state.swaxs_map_error='Choose SWAXS, CT or Both.';return
        if mode!='swaxs' and not self.state.has_volume:
            self.state.swaxs_map_error='Open a CT image to display CT projections.';return
        self.state.update(swaxs_map_display=mode,swaxs_map_error='')
        self.request_swaxs_map()

    def set_swaxs_map_zoom(self,enabled,context=None):
        if context!=self.state.sample_context or type(enabled) is not bool:return
        if enabled and not self.state.has_volume:return
        self.state.swaxs_map_zoom=enabled
        self.update_swaxs_map_marker()

    async def _read_swaxs_maps(self):
        while self._map_pending:
            generation,key,index,scan,low,high,mapping,axis,source=self._map_pending;self._map_pending=None
            stale=lambda:generation!=self._map_generation or key[-1]!=self.state.sample_context
            cancel=Cancellation(stale)
            try:
                bandkey,ctkey,needs_ct,needs_band,_=key
                if needs_band and bandkey!=self._map_band_key:
                    result=await asyncio.to_thread(self._band_cache.read,scan,low,high,stale)
                    if stale() or result is None:continue
                    self._map_values,self._map_coverage=result;self._map_band_key=bandkey
                if needs_ct and ctkey!=self._map_ct_key:
                    if source is None:raise ValueError('Open a CT image to display CT projections.')
                    if self._map_ct_volume is None or self._map_ct_volume[0] is not source:
                        volume=await asyncio.to_thread(self._projection_cache.volume,source,32,cancel)
                        if stale():continue
                        self._map_ct_volume=(source,volume)
                    projected=await asyncio.to_thread(self._projection_cache.project,self._map_ct_volume[1],scan,mapping,axis,cancel)
                    if stale():continue
                    self._map_ct_key=ctkey;self._map_ct_values=projected
                if stale():continue
                self.ensure_swaxs_map();self._map_display_key=None
                self.band_figure.data[0].y=scan.index.nominal_angles
                self.band_figure.layout.uirevision=str(scan.path)
                self.band_figure.layout.meta=dict(map_generation=generation,map_scan=index)
                self.band_figure.layout.annotations=[]
                self.state.update(swaxs_map_scan=index,swaxs_map_angles=scan.index.nominal_angles.tolist(),swaxs_map_loading=False)
                self.update_swaxs_map_marker()
            except ImportCancelled:pass
            except Exception as error:
                logging.getLogger(__name__).exception('Could not compute q-band map')
                if not stale():
                    self._map_key=None
                    self.state.swaxs_map_error=f'{type(error).__name__}: {error}'
            finally:
                if not stale():self.state.swaxs_map_loading=False
                self.state.flush()

    def ensure_swaxs_map(self):
        if hasattr(self,'band_figure'):return
        self.band_figure=go.Figure(go.Heatmap(colorscale='Viridis',hoverongaps=False,zsmooth=False,
            colorbar=dict(thickness=14),hovertemplate='Motor X=%{x:.4f} µm<br>Rotation=%{y:.4f}°<br>∫ I(q) dq=%{z:.5g}<br>q coverage=%{customdata:.1%}<extra></extra>'))
        self.band_figure.add_trace(go.Scatter(x=[],y=[],mode='markers',showlegend=False,hoverinfo='skip',
            marker=dict(symbol='circle-open',size=13,color='#ffffff',line_width=2)))
        self.band_figure.update_layout(template='plotly_dark',margin=dict(l=65,r=110,t=12,b=48),
            dragmode=False,xaxis=dict(fixedrange=True),yaxis=dict(fixedrange=True),
            xaxis_title='swaxs_x (µm)',yaxis_title='Scan rotation (°)',font=dict(size=14),autosize=True,
            annotations=[dict(text='No SWAXS data loaded',xref='paper',yref='paper',x=.5,y=.5,showarrow=False)])

    def set_swaxs_map_coordinates(self,mode,context=None):
        if context!=self.state.sample_context:return
        if mode not in COORDINATE_LABELS:
            self.state.swaxs_map_error='Choose an available X coordinate scale.';return
        previous=self.state.swaxs_map_coordinate
        self.state.swaxs_map_coordinate=mode
        try:
            if self.saxs_scans:self.swaxs_map_coordinates(self.saxs_scans[int(self.state.saxs_scan)])
            self.state.swaxs_map_error=''
            self.update_swaxs_map_marker()
        except ValueError as error:
            self.state.swaxs_map_coordinate=previous
            self.state.dirty('swaxs_map_coordinate')
            self.state.swaxs_map_error=str(error)

    def swaxs_map_coordinates(self,scan):
        mode=self.state.swaxs_map_coordinate
        return measurement_x_grid(scan,self._saxs_config['placement'],mode),COORDINATE_LABELS[mode]

    def update_swaxs_map_marker(self):
        if not hasattr(self,'band_figure') or self.state.swaxs_map_loading:return
        marker=self.band_figure.data[1]
        index=int(self.state.swaxs_map_scan)
        if 0<=index<len(self.saxs_scans):
            scan=self.saxs_scans[index]
            try:
                coordinates,label=self.swaxs_map_coordinates(scan)
                mode=self.state.swaxs_map_display
                display_key=(id(self._map_values),id(self._map_ct_values),mode,self.state.swaxs_map_coordinate,bool(self.state.swaxs_map_zoom),coordinates.tobytes())
                if display_key!=self._map_display_key:
                    self.paint_swaxs_map(scan,coordinates,label,mode)
                    self._map_display_key=display_key
                x=np.asarray(self.state.swaxs_map_x)
                if not x.size:return
            except ValueError as error:
                self.state.swaxs_map_error=str(error);return
            self.band_figure.layout.xaxis.title.text=label+' (µm)'
            self.band_figure.layout.xaxis.uirevision=f'{scan.path}:{self.state.swaxs_map_coordinate}:{self.state.swaxs_map_zoom}:{x[0]}:{x[-1]}'
            self.state.swaxs_map_x=x.tolist()
        identity=self._curve_identity
        if identity and identity[0]==index and 0<=index<len(self.saxs_scans):
            _,row,col=identity
            marker.x=[coordinates[row,col]];marker.y=[scan.index.nominal_angles[row]]
        else:marker.x=[];marker.y=[]
        self.band_map.update(self.band_figure)

    def paint_swaxs_map(self,scan,coordinates,label,mode):
        heat=self.band_figure.data[0];figure=self.band_figure
        unit=re.sub('angstrom','Å',scan.q_unit,flags=re.IGNORECASE)
        values=self._map_ct_values if mode=='ct' else self._map_values
        if values is None:return
        if mode!='swaxs' and self._map_ct_values is None:return
        coverage=np.ones_like(values) if mode=='ct' else self._map_coverage
        x,shown,covered,columns=map_grid(coordinates,values,coverage)
        if self.state.swaxs_map_zoom and self.state.has_volume:
            source=self.render_source
            geometry=SimpleNamespace(values=source.data,spacing=source.spacing,origin=source.origin)
            support=projection_support(geometry,scan,self._saxs_config['placement'],self.state.rotation_axis)
            _,ct_coverage,_,_=map_grid(coordinates,np.where(support,0.,np.nan),np.ones_like(values))
            _,measured,_,_=map_grid(coordinates,np.zeros_like(values),np.ones_like(values))
            shared=shared_x_range(x,measured,ct_coverage)
        else:shared=None
        figure.update_xaxes(range=shared,autorange=shared is None)
        self.state.update(swaxs_map_x=x.tolist(),swaxs_map_columns=columns)
        heat.x=x;heat.y=scan.index.nominal_angles;heat.z=shown;heat.customdata=covered
        heat.opacity=1;heat.showscale=mode!='both';heat.colorscale='Viridis'
        figure.layout.images=[];figure.layout.annotations=[]
        figure.layout.margin.r=12 if mode=='both' else 110
        prefix=label+'=%{x:.2f} µm<br>Rotation=%{y:.2f}°<br>'
        if mode=='ct':
            heat.zmin,heat.zmax=display_range(self._map_ct_values)
            heat.colorbar.title.text='∫ CT ds<br>(CT × µm)'
            heat.hovertemplate=prefix+'∫ CT ds=%{z:.5g}<extra></extra>'
        elif mode=='swaxs':
            heat.zmin,heat.zmax=display_range(self._map_values)
            heat.colorbar.title.text=f'∫ I(q) dq<br>(stored I × {unit})'
            heat.hovertemplate=prefix+'∫ I(q) dq=%{z:.5g}<br>q coverage=%{customdata:.1%}<extra></extra>'
        else:
            _,ct,_,_=map_grid(coordinates,self._map_ct_values,np.ones_like(self._map_ct_values))
            figure.layout.images=[composite_image(shown,ct,x,scan.index.nominal_angles,
                display_range(self._map_values),display_range(self._map_ct_values))]
            heat.colorscale=[[0,'rgba(0,0,0,0)'],[1,'rgba(0,0,0,0)']]
            heat.customdata=np.stack([shown,ct,covered],axis=-1)
            # Keep zero-valued and missing cells hoverable over the RGB image.
            heat.z=np.zeros_like(shown)
            heat.hovertemplate=prefix+'∫ I(q) dq=%{customdata[0]:.5g}<br>∫ CT ds=%{customdata[1]:.5g}<br>q coverage=%{customdata[2]:.1%}<extra></extra>'
            figure.layout.annotations=[dict(text='<span style="color:#00ff00">SWAXS</span>  <span style="color:#ff00ff">CT</span>',
                xref='paper',yref='paper',x=1,y=1,xanchor='right',yanchor='top',showarrow=False,bgcolor='rgba(0,0,0,0.8)')]
