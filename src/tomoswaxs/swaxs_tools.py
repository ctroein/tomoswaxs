"""Pinned measured curves and linked scan-map tools."""
import asyncio
import logging
import re

import numpy as np
import plotly.graph_objects as go
from .registration import positions,angles


PIN_COLOURS=('#e69f00','#56b4e9','#009e73','#cc79a7','#d55e00','#8c8cff','#b3a600','#f08080')
MAX_PINS=16


class SwaxsTools:
    def init_swaxs_tools(self):
        self._pinned_curves={}
        self._curve_identity=None
        self._pin_serial=0
        self._map_generation=0
        self._map_key=None
        self._map_pending=None
        self._map_task=None
        self._map_enabled=False
        self.state.update(swaxs_pins=[],swaxs_current={},swaxs_show_current=True,swaxs_show_legend=True,swaxs_tools_error='')
        self.state.update(swaxs_q_low=None,swaxs_q_high=None,swaxs_q_unit='',swaxs_map_loading=False,
                          swaxs_q_low_input='',swaxs_q_high_input='',swaxs_map_error='',swaxs_map_scan=-1,swaxs_map_x=[],swaxs_map_angles=[])
        self.state.client_only('swaxs_q_low_input','swaxs_q_high_input')
        self.server.controller.trigger('nim_swaxs_pin')(self.pin_swaxs_curve)
        self.server.controller.trigger('nim_swaxs_remove')(self.remove_swaxs_curve)
        self.state.change('swaxs_show_current','swaxs_show_legend')(self.current_curve_visibility)
        self.server.controller.trigger('nim_swaxs_visible')(self.set_swaxs_curve_visible)
        self.server.controller.trigger('nim_swaxs_band')(self.set_swaxs_band)
        self.server.controller.trigger('nim_swaxs_map_open')(self.open_swaxs_map)

    def reset_swaxs_tools(self):
        self._pinned_curves.clear()
        self._curve_identity=None
        self._map_generation+=1
        self._map_key=None;self._map_pending=None;self._map_enabled=False
        self.state.update(swaxs_pins=[],swaxs_current={},swaxs_show_current=True,swaxs_tools_error='')
        self.state.update(swaxs_q_low=None,swaxs_q_high=None,swaxs_q_unit='',swaxs_map_loading=False,
                          swaxs_map_error='',swaxs_map_scan=-1,swaxs_map_x=[],swaxs_map_angles=[])
        if hasattr(self,'band_figure'):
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
        x,y=self._saxs_positions[scan_index] if hasattr(self,'_saxs_positions') else positions(scan,mapping)
        return float(x[n]),float(y[n]),float(angles(scan,mapping)[row])

    def comparison_description(self,selection):
        scan_index,row,column=selection;scan=self.saxs_scans[scan_index]
        n=scan.index.frame(row,column)
        x,y,angle=self.comparison_coordinates(selection)
        number=lambda value,digits=4:format(round(value,digits),f'.{digits}f').rstrip('0').rstrip('.')
        label=f'Y {number(y,2)} µm, X {number(x,2)} µm, {number(angle,2)}°'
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
            q=self.saxs_scans[self.state.saxs_scan].q
            if not (np.isfinite([low,high]).all() and q[0]<=low<high<=q[-1]):
                raise ValueError('Choose an increasing q band within the measured q range.')
            self.state.update(swaxs_q_low=low,swaxs_q_high=high,swaxs_map_error='')
            self._map_enabled=True;self.request_swaxs_map()
        except (TypeError,ValueError) as error:self.state.swaxs_map_error=str(error)

    def request_swaxs_map(self):
        if not self._map_enabled or not self.saxs_scans:return
        index=int(self.state.saxs_scan);scan=self.saxs_scans[index]
        low,high=self.state.swaxs_q_low,self.state.swaxs_q_high
        if low is None or high is None or not scan.q[0]<=low<high<=scan.q[-1]:
            low,high=float(scan.q[0]),float(scan.q[-1])
        self.state.update(swaxs_q_low=low,swaxs_q_high=high,
                          swaxs_q_unit=re.sub('angstrom','Å',scan.q_unit,flags=re.IGNORECASE))
        key=(id(scan),low,high,self.state.sample_context)
        if key==self._map_key:
            self.update_swaxs_map_marker();return
        self.mark_swaxs_band();self.curve.update(self.curve_figure)
        self._map_key=key;self._map_generation+=1
        self._map_pending=(self._map_generation,key,index,scan,low,high)
        self.state.update(swaxs_map_loading=True,swaxs_map_error='')
        if self._map_task is None or self._map_task.done():self._map_task=asyncio.create_task(self._read_swaxs_maps())

    async def _read_swaxs_maps(self):
        while self._map_pending:
            generation,key,index,scan,low,high=self._map_pending;self._map_pending=None
            stale=lambda:generation!=self._map_generation or key[-1]!=self.state.sample_context
            try:
                result=await asyncio.to_thread(scan.band_map,low,high,stale)
                if stale() or result is None:continue
                self.ensure_swaxs_map()
                values,coverage=result
                heat=self.band_figure.data[0]
                heat.x,heat.y=scan.index.nominal_x_um,scan.index.nominal_angles
                heat.z,heat.customdata=values,coverage
                unit=re.sub('angstrom','Å',scan.q_unit,flags=re.IGNORECASE)
                heat.colorbar.title.text=f'∫ I(q) dq<br>(stored I × {unit})'
                self.band_figure.layout.uirevision=str(scan.path)
                self.band_figure.layout.annotations=[]
                self.state.update(swaxs_map_scan=index,swaxs_map_x=heat.x.tolist(),swaxs_map_angles=heat.y.tolist())
                self.update_swaxs_map_marker()
            except Exception as error:
                logging.getLogger(__name__).exception('Could not compute SWAXS q-band map')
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
            xaxis_title='swaxs_x (µm)',yaxis_title='Scan rotation (°)',font=dict(size=14),autosize=True,
            annotations=[dict(text='No SWAXS data loaded',xref='paper',yref='paper',x=.5,y=.5,showarrow=False)])

    def update_swaxs_map_marker(self):
        if not hasattr(self,'band_figure'):return
        marker=self.band_figure.data[1]
        identity=self._curve_identity
        if identity and identity[0]==self.state.swaxs_map_scan:
            scan=self.saxs_scans[identity[0]];_,row,col=identity
            marker.x=[scan.index.nominal_x_um[col]];marker.y=[scan.index.nominal_angles[row]]
        else:marker.x=[];marker.y=[]
        self.band_map.update(self.band_figure)
