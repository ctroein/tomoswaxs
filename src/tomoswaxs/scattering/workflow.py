"""Measured-SWAXS selection, bounded reads and provisional CT placement."""
import asyncio
from copy import deepcopy
import logging
import math
import uuid
from pathlib import Path

import numpy as np

from .data import open_scans, scan_specs
from .registration import initial_placement,angles,MOTORS,motor_rows,rotation_warning,migrate_registration,transverse_positions,image_to_sample,sample_to_laboratory,measurement_x_grid,COORDINATE_LABELS
from ..sources import is_http_url
from ..orientation import sample_rotation
from .tools import SwaxsTools
from .tomography_workflow import SwaxsTomography
from .provenance import record_originals, tags, restore_originals
from .adjustment_workflow import RegistrationAdjustment


class SaxsWorkflow(SwaxsTools,SwaxsTomography,RegistrationAdjustment):
    def init_saxs(self):
        self.init_swaxs_tools()
        self.init_tomography()
        self.saxs_scans=[]
        self._saxs_config=None
        self._saxs_scope=None
        self._saxs_generation=0
        self._saxs_pending=None
        self._saxs_task=None
        self._saxs_attach_task=None
        self._saxs_restore=None
        self._saxs_setting_pose=False
        self._saxs_requested_selection=None
        self._saxs_requested_context=None
        self._saxs_pose_request=None
        self.signal_kind='none'
        self.signal=(np.empty(0),np.empty(0),np.empty((0,0)),np.empty(0))
        self.state.update(saxs_available=False,saxs_loading=False,saxs_error='',saxs_sources=[],saxs_axes=[],
            saxs_scan=0,saxs_row=0,saxs_column=0,saxs_x_coordinate='sample',saxs_revision=0,saxs_pose_revision=0,saxs_frame_info='',saxs_flag='',
            saxs_draft_scan=0,saxs_draft_row=0,saxs_draft_column=0,saxs_input_notice='',
            saxs_input_x='',saxs_input_angle='',
            saxs_registration_status='',saxs_registration_tags={},saxs_registration_edited=False,saxs_link_ct=False,saxs_map_x_origin=0.,saxs_map_y_origin=0.,
            saxs_map_reference_x_um=0.,saxs_map_reference_y_um=0.,saxs_map_x_sign=1,saxs_map_y_sign=1,
            saxs_map_axis_x_um=0.,saxs_map_axis_z_um=0.,saxs_map_sample_to_stage_deg=0.,saxs_map_sample_reflect_x=False,
            saxs_map_angle_sign=1.,saxs_y_marks=[],saxs_selection_label='',saxs_map_model='manual',saxs_map_beam_shift_x_um=0.,saxs_map_beam_shift_y_um=0.,saxs_map_motors=[],saxs_registration_source='',saxs_recorded={},saxs_frame='',saxs_y_source='')
        self.state.client_only('saxs_draft_scan','saxs_draft_row','saxs_draft_column','saxs_input_notice','saxs_input_x','saxs_input_angle')
        self._saxs_pose_scan=None
        self.server.controller.trigger('nim_saxs_selection')(self.receive_saxs_selection)
        self.server.controller.trigger('nim_saxs_remove_scan')(self.remove_saxs_scan)
        self.server.controller.trigger('nim_saxs_coordinates')(self.set_saxs_coordinates)
        self.init_registration_adjustment()

    def scattering_record(self):
        if self.project and self.active_sample_id:
            return self.project.sample(self.active_sample_id)['datasets'].get('scattering',{})
        return {}

    def persist_saxs(self):
        if self._saxs_config is None or not self.project or not self.active_sample_id:
            return
        config=deepcopy(self._saxs_config)
        if self.project and self.active_sample_id:
            record=self.project.sample(self.active_sample_id)
            for spec in config['scans']:
                for key in ('path','metadata'):
                    spec[key]=self.project.reference(spec[key])
            self.project.update_sample(self.active_sample_id,datasets={**record['datasets'],'scattering':config},
                settings={**record.get('settings',{}),'sample_frame':dict(axis_x_um=self.state.sample_axis_x_um,axis_z_um=self.state.sample_axis_z_um,centre_x_um=self.state.sample_centre_x_um,centre_z_um=self.state.sample_centre_z_um)})

    def sync_saxs_sample(self):
        scope=(str(self.project.path) if self.project else None,self.active_sample_id,bool(self.state.has_sample))
        if scope==self._saxs_scope:
            return
        self._saxs_scope=scope
        self.reset_swaxs_tools()
        self._saxs_generation+=1
        self._saxs_pending=None
        self._saxs_requested_selection=None
        self.saxs_scans=[]
        self._saxs_pose_scan=None
        self._saxs_config=None
        self.state.update(saxs_available=False,saxs_loading=False,saxs_sources=[],saxs_axes=[],saxs_error='',
                          saxs_frame_info='',saxs_selection_label='',saxs_flag='',saxs_recorded={},saxs_frame='',saxs_y_source='',saxs_link_ct=False,saxs_y_marks=[])
        self.state.saxs_revision+=1
        record=self.scattering_record() if self.state.has_sample else {}
        frame=self.project.sample(self.active_sample_id).get('settings',{}).get('sample_frame',{}) if self.project and self.active_sample_id else {}
        self.state.update(sample_axis_x_um=frame.get('axis_x_um',0.),sample_axis_z_um=frame.get('axis_z_um',0.),sample_centre_x_um=frame.get('centre_x_um',0.),sample_centre_z_um=frame.get('centre_z_um',0.))
        if record.get('kind')=='formax-integrated':
            config=deepcopy(record)
            if self.project:
                for spec in config['scans']:
                    for key in ('path','metadata'):
                        spec[key]=str((self.project.root/spec[key]).resolve())
            self._saxs_config=config
            self._saxs_restore=config
            self.signal_kind='measured'
            self.signal=(np.empty(0),np.empty(0),np.empty((0,0)),np.empty(0))
            if hasattr(self,'curve'):
                self.update_plots()
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return
            self.restore_saxs()
        else:
            self._saxs_restore=None
            self.signal_kind='none'
            self.signal=(np.empty(0),np.empty(0),np.empty((0,0)),np.empty(0))
            if hasattr(self,'curve'):self.update_plots()

    def restore_saxs(self,**_):
        # CLI project loading has a short-lived asyncio loop before server.start.
        # Restart a restore cancelled when that setup loop closed.
        if self._saxs_restore is None and self._saxs_config and not self.saxs_scans and (
                self._saxs_attach_task is None or self._saxs_attach_task.done()):
            self._saxs_restore=deepcopy(self._saxs_config)
        if self._saxs_restore is not None:
            config=self._saxs_restore;self._saxs_restore=None
            self._saxs_attach_task=asyncio.create_task(self.attach_saxs(config['scans'],config,expected_context=self.state.sample_context))
        elif self.saxs_scans and not self.state.saxs_frame_info and (self._saxs_task is None or self._saxs_task.done()):
            selected=self._saxs_config['selection']
            self.request_saxs_frame(selected['scan'],selected['row'],selected['column'])

    def open_saxs_picker(self):
        if not self.project or not self.state.has_sample or self.state.volume_loading:
            return
        self.close_sample_settings()
        if self.state.show_sample_settings:
            return
        self.state.update(picker_mode='saxs',show_volume_picker=True,volume_directory=str(self.saxs_picker_directory()))
        self.configure_volume_filter()
        self.list_volume_directory()

    def saxs_picker_directory(self):
        """Prefer this sample's SWAXS files, then its original CT source."""
        scans=(self._saxs_config or {}).get('scans',[])
        if scans:
            selected=min(max(int(self.state.saxs_scan),0),len(scans)-1)
            ordered=[scans[selected],*scans[:selected],*scans[selected+1:]]
        else:ordered=[]
        candidates=[spec['path'] for spec in ordered]
        if self.volume_source:
            candidates.extend([getattr(self.volume_source,'import_source',None),self.volume_source.path])
        for location in candidates:
            if location and not is_http_url(location):
                directory=Path(location).expanduser().parent
                if directory.is_dir():return directory
        return self.project.root if self.project else Path(self.state.volume_directory)

    def use_saxs_directory(self):
        self._saxs_attach_task=asyncio.create_task(self.attach_saxs_path(self.state.volume_directory))

    async def attach_saxs_path(self,path):
        try:
            specs=scan_specs(path)
        except (OSError,ValueError) as error:
            self.state.volume_error=str(error);self.state.flush();return
        config=deepcopy(self._saxs_config)
        # GUI loading adds scans. Keep existing indices stable for the current
        # measurement and pinned curves; selecting a file again updates its entry.
        merged={str(Path(spec['path']).expanduser().resolve()):spec
                for spec in (config or {}).get('scans',[])}
        for spec in specs:merged[str(Path(spec['path']).expanduser().resolve())]=spec
        await self.attach_saxs(list(merged.values()),config,preserve_tools=bool(config))

    async def attach_saxs(self,specs,config=None,expected_context=None,preserve_tools=False):
        if not self.project or not self.active_sample_id:
            self.state.saxs_error='Open a project sample first.'
            return
        if expected_context is not None and expected_context!=self.state.sample_context:
            return
        self._saxs_generation+=1
        generation=self._saxs_generation;context=self.state.sample_context
        self.state.update(saxs_loading=True,saxs_error='',volume_error='')
        self.state.flush()
        try:
            scans=await asyncio.to_thread(open_scans,specs)
            if context!=self.state.sample_context or generation!=self._saxs_generation:
                return
            mapping=config.get('placement',{}) if config else {}
            # Upgrade only the original untouched motor estimate. Preserve
            # custom factors, offsets and manual placements as saved.
            if mapping.get('model')=='motors':
                try:baseline=initial_placement(scans)
                except (OSError,KeyError,ValueError):baseline={}
                if (baseline.get('model')=='stack' and
                    mapping.get('motors')==motor_rows({r['name']:r['reference'] for r in baseline['motors']}) and
                    all(mapping.get(k)==baseline[k] for k in (
                        'x_offset','y_offset','camera_x','camera_y','angle_offset','angle_sign'))):
                    mapping={**mapping,'model':'stack','motors':baseline['motors']}
            defaults=initial_placement(scans,discover=not mapping.get('model'))
            # Old unlabelled defaults centred whichever scan was loaded first.
            legacy_default=(mapping and 'model' not in mapping and all(mapping.get(k)==defaults[k] for k in ('x_origin','y_origin','x_offset','y_offset','x_sign','y_sign','angle_offset')))
            if mapping and 'model' not in mapping and not legacy_default:
                defaults['model']='manual'
            placement=self.validate_saxs_placement({**defaults,**({} if legacy_default else mapping)})
            if ('centre_x_um' not in mapping and placement['centre_source']=='CT reference origin (initial estimate)' and self.volume_source):
                source=self.volume_source
                image_centre=source.origin+(np.array(source.shape[::-1])-1)*source.spacing/2
                aligned=sample_rotation(self.state.rotation_axis)@image_centre*1000
                placement.update(centre_x_um=float(aligned[0]),centre_z_um=float(aligned[2]),centre_source='Full CT array centre (initial estimate)')
            if not mapping and self.scattering_record().get('kind')=='none' and self.project:
                frame=self.project.sample(self.active_sample_id).get('settings',{}).get('sample_frame',{})
                placement.update({key:float(frame[key]) for key in ('axis_x_um','axis_z_um','centre_x_um','centre_z_um') if key in frame})
                if 'centre_x_um' in frame:placement['centre_source']='Saved specimen-centre reference'
            original_axis=defaults.get('axis_hint',self.state.rotation_axis) if not config or legacy_default else self.state.rotation_axis
            record_originals(placement,scans,original_axis)
            candidate=dict(kind='formax-integrated',scans=[dict(path=str(s.path),metadata=str(s.metadata)) for s in scans],
                           placement=placement,link_ct=True,
                           selection=(config or {}).get('selection',{}),tomography=deepcopy((config or {}).get('tomography',{})))
            selection=candidate['selection']
            scan=int(selection.get('scan',0));scan=scan if 0<=scan<len(scans) else 0
            index=scans[scan].index
            row=min(max(int(selection.get('row',index.shape[0]//2)),0),index.shape[0]-1)
            col=min(max(int(selection.get('column',index.shape[1]//2)),0),index.shape[1]-1)
            candidate['selection']=dict(scan=scan,row=row,column=col)
            previous=self._saxs_config
            if mapping and mapping.get('sample_frame_version')!=1 and self.state.has_volume:
                self._registration_old_centre=self.visible_crop_centre().copy()
            self._saxs_config=candidate
            self.state.update(sample_axis_x_um=placement['axis_x_um'],sample_axis_z_um=placement['axis_z_um'],sample_centre_x_um=placement['centre_x_um'],sample_centre_z_um=placement['centre_z_um'])
            try:self.persist_saxs()
            except Exception:
                self._saxs_config=previous
                raise
            if defaults.get('axis_hint') and (not config or legacy_default):
                self._applying_pose=True
                try:
                    with self.state:self.state.rotation_axis=defaults['axis_hint']
                finally:self._applying_pose=False
            self.saxs_scans=scans
            if preserve_tools:
                self.reset_tomography()
                self._map_generation+=1
                self._map_key=None;self._map_pending=None
                self.state.swaxs_map_loading=False
            else:self.reset_swaxs_tools()
            self.signal_kind='measured'
            self.state.update(saxs_available=True,saxs_link_ct=True)
            self.publish_saxs_placement()
            self.sync_saxs_marks()
            self.state.update(saxs_scan=scan,saxs_row=row,saxs_column=col,show_volume_picker=False,picker_mode='volume')
            self.state.data_notice=('CT volume' if self.volume_source else 'No CT image')+' · measured SWAXS'
            self.sync_sample_manager()
            self.state.saxs_revision+=1
            # Clear the previous source's plots while the first measured frame loads.
            self.signal=(scans[scan].q,scans[scan].phi,np.full((len(scans[scan].phi),len(scans[scan].q)),np.nan),np.full(len(scans[scan].q),np.nan))
            self.update_plots()
            self.request_saxs_frame(scan,row,col)
        except Exception as error:
            if context==self.state.sample_context and generation==self._saxs_generation:
                logging.getLogger(__name__).exception('Could not open SWAXS scans')
                self.state.saxs_error=f'{type(error).__name__}: {error}'
                self.state.volume_error=self.state.saxs_error
        finally:
            if generation==self._saxs_generation and self._saxs_pending is None:
                self.state.saxs_loading=False
            self.state.flush()

    def remove_saxs_scan(self,path,context=None):
        if context!=self.state.sample_context or self.state.volume_loading or self.state.saxs_loading:
            return
        removed=next((i for i,scan in enumerate(self.saxs_scans) if str(scan.path)==path),None)
        if removed is None:return
        previous=self._saxs_config
        try:
            config=deepcopy(previous)
            config['scans'].pop(removed)
            remaining=[scan for i,scan in enumerate(self.saxs_scans) if i!=removed]
            active=int(self.state.saxs_scan)
            selected=active-(removed<active) if active!=removed else min(removed,len(config['scans'])-1)
            row,col=int(self.state.saxs_row),int(self.state.saxs_column)
            if config['scans']:
                replacement=remaining[selected]
                row=min(row,replacement.index.shape[0]-1);col=min(col,replacement.index.shape[1]-1)
                config['selection']=dict(scan=selected,row=row,column=col)
            else:config=dict(kind='none',scans=[])
            self._saxs_config=config
            try:self.persist_saxs()
            except Exception:
                self._saxs_config=previous
                raise
            self._saxs_generation+=1;self._saxs_pending=None;self._saxs_restore=None
            self._saxs_requested_selection=None;self._saxs_requested_context=None
            self.saxs_scans[removed].clear_cache()
            self.saxs_scans=remaining
            # Selection RPCs carry numeric scan indices. Reject queued requests
            # from before the indices changed, including pending map results.
            self.state.sample_context=uuid.uuid4().hex
            self._map_generation+=1;self._map_key=None;self._map_pending=None
            self.state.update(swaxs_map_loading=False,saxs_error='',sample_settings_notice='')
            pins=[]
            for pin in self.state.swaxs_pins:
                if pin['selection'][0]==removed:
                    self._pinned_curves.pop(pin['id'],None)
                else:
                    pin=deepcopy(pin)
                    pin['selection'][0]-=pin['selection'][0]>removed
                    pins.append(pin)
            self.state.swaxs_pins=pins
            self._curve_identity=None
            if self.saxs_scans:
                self.state.update(saxs_scan=selected,saxs_row=row,saxs_column=col)
                self.sync_saxs_marks()
                scan=self.saxs_scans[selected]
                self.signal=(scan.q,scan.phi,np.full((len(scan.phi),len(scan.q)),np.nan),np.full(len(scan.q),np.nan))
                self.request_saxs_frame(selected,row,col)
            else:
                self._saxs_config=None;self._saxs_positions=[]
                self.reset_swaxs_tools()
                self.signal_kind='none'
                self.signal=(np.empty(0),np.empty(0),np.empty((0,0)),np.empty(0))
                self.state.update(saxs_available=False,saxs_loading=False,saxs_link_ct=False,saxs_sources=[],saxs_axes=[],
                    saxs_y_marks=[],saxs_scan=0,saxs_row=0,saxs_column=0,saxs_frame_info='',saxs_frame='',
                    saxs_selection_label='',saxs_flag='',saxs_recorded={},saxs_y_source='')
            self.state.saxs_revision+=1
            self.sync_sample_manager();self.update_plots()
            self._saxs_setting_pose=True
            try:self.update_scene()
            finally:self._saxs_setting_pose=False
        except Exception as error:
            logging.getLogger(__name__).exception('Could not remove SWAXS scan')
            self.state.sample_settings_notice=f'Could not remove SWAXS scan: {error}'
        self.state.flush()

    @staticmethod
    def validate_saxs_placement(values):
        if values.get('sample_frame_version',1)!=1:raise ValueError('Unknown sample coordinate frame version.')
        migrated=migrate_registration(values)
        result=dict(model=migrated.get('model','manual'),motors=deepcopy(migrated.get('motors',[])),
                    reference_source=migrated.get('reference_source','Manual reference'),sample_frame_version=1)
        if result['model'] not in ('manual','motors','stack'):raise ValueError('Unknown registration model.')
        for key in ('x_origin','y_origin','x_sign','y_sign','angle_sign','axis_x_um','axis_z_um',
                    'centre_x_um','centre_z_um','sample_to_stage_deg','reference_x_um','reference_y_um','beam_shift_x_um','beam_shift_y_um'):
            value=float(migrated.get(key,1. if key.endswith('_sign') else 0.))
            if not math.isfinite(value) or (key.endswith('_sign') and value not in (-1,1)):
                raise ValueError('Enter finite registration values and valid axis directions.')
            result[key]=value
        if result['model'] in ('motors','stack'):
            if [row.get('name') for row in result['motors']]!=list(MOTORS):raise ValueError('Incomplete motor registration.')
            for row in result['motors']:
                for key in ('reference','x','y'):
                    row[key]=float(row[key])
                    if not math.isfinite(row[key]):raise ValueError('Motor registration values must be finite.')
                if result['model']=='stack' and row['name'] in ('tomo_xf','tomo_zf'):row['y']=0.
        result['sample_reflect_x']=migrated['sample_reflect_x']
        if type(result['sample_reflect_x']) is not bool:raise ValueError('Invalid sample reflection setting.')
        for key in ('legacy_placement','registration_status','axis_source','centre_source','provenance','estimation'):
            if key in migrated:result[key]=deepcopy(migrated[key])
        return result

    def publish_saxs_placement(self):
        m=self._saxs_config['placement']
        self.state.update(sample_axis_x_um=m['axis_x_um'],sample_axis_z_um=m['axis_z_um'],sample_centre_x_um=m['centre_x_um'],sample_centre_z_um=m['centre_z_um'])
        self.state.update(**{'saxs_map_'+key:value for key,value in m.items() if key not in ('reference_source','provenance')})
        self.publish_registration_tags()
        self.state.saxs_registration_source=m['reference_source']
        self.state.saxs_registration_status=('CT–SWAXS registration unresolved with a centred rotation axis.' if m.get('registration_status')=='unresolved' else m.get('axis_source','Provisional registration'))

    def publish_registration_tags(self):
        if self._saxs_config:
            self.invalidate_registration_fit()
            labels,edited=tags(self._saxs_config['placement'],self.state.rotation_axis)
            self.state.update(saxs_registration_tags=labels,saxs_registration_edited=edited)

    def restore_saxs_registration(self):
        mapping,axis=restore_originals(self._saxs_config['placement'])
        self._saxs_config['placement']=self.validate_saxs_placement(mapping)
        self._applying_pose=True
        try:self.state.rotation_axis=axis
        finally:self._applying_pose=False
        self.publish_saxs_placement();self.sync_saxs_marks()
        self._saxs_setting_pose=True
        try:self.update_scene()
        finally:self._saxs_setting_pose=False
        self.request_saxs_frame(int(self.state.saxs_scan),int(self.state.saxs_row),int(self.state.saxs_column))

    def sync_saxs_marks(self):
        if not self._saxs_config:
            return
        m=self._saxs_config['placement']
        grids=[transverse_positions(scan,m) for scan in self.saxs_scans]
        self._saxs_positions=grids
        self.state.saxs_axes=[dict(x=scan.index.nominal_x_um.tolist(),x_rows=measurement_x_grid(scan,m,self.state.saxs_x_coordinate).tolist(),angle=scan.index.nominal_angles.tolist())
            for scan,(x,y) in zip(self.saxs_scans,grids)]
        ys=np.unique(np.concatenate([y for x,y in grids]))
        self.state.saxs_y_marks=[dict(raw=float(y),value=float(y)) for y in ys]
        self.state.saxs_sources=[dict(value=i,label=f'{scan.name} (Y {scan.index.y_um[0]:.4f} µm)'.replace('.0000 µm',' µm')) for i,scan in enumerate(self.saxs_scans)]
        maximum=max(float(np.max(np.abs(a))) for grid in grids for a in grid)
        if maximum>self.beam_limit_um:
            self.beam_limit_um=math.ceil(maximum/100)*100
            self.state.beam_limit_um=self.beam_limit_um

    def set_saxs_coordinates(self,mode,context=None):
        if context!=self.state.sample_context:return
        if mode not in COORDINATE_LABELS:
            self.state.saxs_error='Choose an available X coordinate scale.';return
        self.state.saxs_x_coordinate=mode
        self.sync_saxs_marks()

    def receive_saxs_selection(self,spec,context=None):
        if context==self.state.sample_context and self.state.volume_loading and spec.get('apply_registration_fit'):
            self.state.update(registration_fit_error='Sample loading is in progress.',registration_fit_ready=False)
            self.state.flush();return
        if context!=self.state.sample_context or not self.saxs_scans or self.state.volume_loading:
            return
        try:
            if spec.get('apply_registration_fit'):
                self.apply_registration_fit(spec['apply_registration_fit'],spec.get('fit_options'));return
            if spec.get('restore_registration'):
                self.restore_saxs_registration();return
            scan,row,col=(spec[key] for key in ('scan','row','column'))
            if type(scan) is not int or not 0<=scan<len(self.saxs_scans):
                raise ValueError('Select an available SWAXS scan.')
            self.saxs_scans[scan].index.frame(row,col)
            placement=self.validate_saxs_placement({**self._saxs_config['placement'],**spec.get('placement',{})})
            if any(placement[k]!=self._saxs_config['placement'].get(k) for k in ('centre_x_um','centre_z_um')):
                placement['centre_source']='User-supplied specimen centre'
            changed=placement!=self._saxs_config['placement']
            config={**self._saxs_config,'placement':placement,'link_ct':True}
            self._saxs_config=config
            self.state.update(saxs_link_ct=config['link_ct'])
            if changed:
                self.state.update(saxs_scan=scan,saxs_row=row,saxs_column=col)
                self.publish_saxs_placement()
                self.sync_saxs_marks()
                self._saxs_setting_pose=True
                try:self.update_scene()
                finally:self._saxs_setting_pose=False
            self.request_saxs_frame(scan,row,col)
        except (KeyError,TypeError,ValueError) as error:
            if spec.get('apply_registration_fit'):self.state.update(registration_fit_error=str(error),registration_fit_ready=False)
            self.state.saxs_error=str(error);self.state.flush()

    def request_saxs_frame(self,scan,row,column,drive_pose=True):
        self._saxs_generation+=1
        self._saxs_requested_selection=(scan,row,column)
        self._saxs_requested_context=self.state.sample_context
        pose=tuple(self.state[key] for key in ('stage_x_um','stage_y_um','angle'))
        self._saxs_pose_request=(self.state.sample_context,pose) if drive_pose else None
        self._saxs_pending=(self._saxs_generation,self.state.sample_context,scan,row,column,drive_pose,pose)
        self.state.update(saxs_loading=True,saxs_error='')
        if self._saxs_task is None or self._saxs_task.done():
            self._saxs_task=asyncio.create_task(self._read_saxs_frames())

    async def _read_saxs_frames(self):
        while self._saxs_pending:
            generation,context,scan_index,row,column,drive_pose,requested_pose=self._saxs_pending
            self._saxs_pending=None
            scan=self.saxs_scans[scan_index]
            try:
                for other in self.saxs_scans:
                    if other is not scan:
                        other.clear_cache()
                signal=await asyncio.to_thread(scan.read,row,column)
                if generation!=self._saxs_generation or context!=self.state.sample_context:
                    continue
                self.signal=signal;self.signal_kind='measured'
                self._curve_identity=(scan_index,row,column)
                self.state.update(saxs_scan=scan_index,saxs_row=row,saxs_column=column)
                details=scan.index.details(row,column)
                self._saxs_config['selection']=dict(scan=scan_index,row=row,column=column)
                self.state.update(saxs_frame=details['frame'],saxs_recorded={k:round(details[k],4) for k in ('x_um','y_um','angle')},saxs_y_source=('Y recorded at scan start' if scan.y_origin=='start-position snapshot' else 'Y recorded for each measurement'))
                self.state.saxs_selection_label=f'{scan.name}, frame {details["frame"]}'
                self.state.saxs_frame_info=(f'Frame {details["frame"]} · recorded X {details["x_um"]:.3f} µm · '
                    f'Y {details["y_um"]:.3f} µm ({scan.y_origin}) · rotation {details["angle"]:.4f}°')
                self.state.saxs_flag=' '.join(filter(None,[
                    f'Angle readback differs from the nominal {details["nominal_angle"]:g}° row.' if details['angle_flag'] else '',
                    rotation_warning(scan)]))
                self.update_plots()
                self.request_swaxs_map()
                self.state.saxs_revision+=1
                # A newer continuous pose takes precedence even when its nearest
                # measurement is unchanged and therefore needed no second read.
                if drive_pose and requested_pose==tuple(self.state[key] for key in ('stage_x_um','stage_y_um','angle')):
                    self.apply_saxs_pose(scan,row,column)
                self.persist_saxs()
                self.request_tomography()
            except Exception as error:
                logging.getLogger(__name__).exception('Could not read SWAXS measurement')
                if generation==self._saxs_generation and context==self.state.sample_context:
                    self.state.saxs_error=f'{type(error).__name__}: {error}'
                    self._saxs_requested_selection=None
            finally:
                if generation==self._saxs_generation:
                    self._saxs_pose_request=None
                    self.state.saxs_loading=False
                self.state.flush()

    def apply_saxs_pose(self,scan,row,column):
        if not self._saxs_config['link_ct']:
            return
        m=self._saxs_config['placement'];index=scan.index;n=index.frame(row,column)
        x,y=transverse_positions(scan,m);x=float(x[n]);y=float(y[n])
        self._saxs_setting_pose=True
        try:
            self._saxs_pose_scan=scan
            self.receive_pose(dict(stage_x_um=-float(x),stage_y_um=-float(y),angle=float(angles(scan,m)[row])),True,self.state.sample_context)
            self.state.saxs_pose_revision+=1
            if hasattr(self,'_registration_old_centre'):
                delta=self.visible_crop_centre()-self._registration_old_centre
                del self._registration_old_centre
                camera=self.renderer.GetActiveCamera()
                camera.SetPosition(*(np.asarray(camera.GetPosition())+delta))
                camera.SetFocalPoint(*(np.asarray(camera.GetFocalPoint())+delta))
                self.reset_clipping_range();self.view.update()
            self.update_tomography_marker()
        finally:self._saxs_setting_pose=False

    def saxs_from_pose(self):
        if self._saxs_setting_pose or not self.saxs_scans or not self.state.saxs_link_ct:
            return
        # Renderer refreshes must not reverse an explicit selection while its
        # measurement is loading. A newer user pose still supersedes it.
        if self._saxs_pose_request==(self.state.sample_context,tuple(self.state[key] for key in ('stage_x_um','stage_y_um','angle'))):return
        m=self._saxs_config['placement']
        choices=[]
        for i,scan in enumerate(self.saxs_scans):
            angle_distance=np.abs((angles(scan,m)-float(self.state.angle)+180)%360-180)
            row=int(np.argmin(angle_distance))
            x,y=self._saxs_positions[i]
            start=row*scan.index.shape[1];stop=start+scan.index.shape[1]
            distance=(x[start:stop]+float(self.state.stage_x_um))**2+(y[start:stop]+float(self.state.stage_y_um))**2
            col=int(np.argmin(distance))
            choices.append((float(distance[col]),float(angle_distance[row]),i,row,col))
        _,_,i,row,col=min(choices)
        current=self._saxs_requested_selection
        if (i,row,col)!=current or self._saxs_requested_context!=self.state.sample_context:
            self.request_saxs_frame(i,row,col,drive_pose=False)

    def image_to_sample_matrix(self):
        mapping=self._saxs_config['placement'] if self._saxs_config else dict(axis_x_um=self.state.sample_axis_x_um,axis_z_um=self.state.sample_axis_z_um,centre_x_um=self.state.sample_centre_x_um,centre_z_um=self.state.sample_centre_z_um)
        return image_to_sample(mapping,self.state.rotation_axis)

    def sample_to_lab_matrix(self,angle=None):
        mapping=self._saxs_config['placement'] if self._saxs_config else {}
        target=float(self.state.angle) if angle is None else angle
        return sample_to_laboratory(mapping,self._saxs_pose_scan,target,self.stage_lab_position())

    def sample_pose_matrix(self,angle=None):
        """Renderer adapter: image mm → sample mm → laboratory mm."""
        return self.sample_to_lab_matrix(angle) @ self.image_to_sample_matrix()

    def stage_lab_position(self):
        if self._saxs_config is None:return np.zeros(3)
        return np.array([float(self.state.stage_x_um)/1000,float(self.state.stage_y_um)/1000,0.])

    def sample_lab_position(self,angle=None):
        return self.sample_to_lab_matrix(angle)[:3,3]
