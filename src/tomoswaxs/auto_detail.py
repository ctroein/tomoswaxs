"""View-dependent volume selection; manual crop and camera remain authoritative."""
import asyncio
from itertools import combinations, product
import math
import time

import numpy as np
import vtk

from .volume_cache import DecodedChunkCache
from .slab_slice import SlabSlice


def box_planes(bounds):
    """Half spaces n.x + d >= 0, with inward normals."""
    rows=[]
    for i,(lo,hi) in enumerate(np.asarray(bounds).reshape(3,2)):
        normal=np.eye(3)[i]
        rows.extend([np.r_[normal,-lo],np.r_[-normal,hi]])
    return np.asarray(rows)


def region_vertices(planes,bounds):
    """Vertices of the convex intersection of a viewing region and image crop."""
    constraints=np.vstack([planes,box_planes(bounds)])
    triples=constraints[np.array(list(combinations(range(len(constraints)),3)))]
    nonsingular=np.abs(np.linalg.det(triples[:,:,:3]))>1e-10
    triples=triples[nonsingular]
    if not len(triples):return np.empty((0,3))
    points=np.linalg.solve(triples[:,:,:3],-triples[:,:,3,None])[:,:,0]
    tolerance=1e-8*max(1.,np.max(np.abs(bounds)))
    return points[np.all(points @ constraints[:,:3].T+constraints[:,3]>=-tolerance,axis=1)]


def region_centre(planes,bounds):
    """Volume centroid of a convex clipped box; None for an empty selection."""
    points=region_vertices(planes,bounds)
    if not len(points):return None
    points=np.unique(np.round(points,12),axis=0)
    reference=points.mean(axis=0)
    tolerance=1e-8*max(1.,np.max(np.abs(bounds)))
    faces=set();tetrahedra=[]
    for plane in np.vstack([planes,box_planes(bounds)]):
        normal=plane[:3]/np.linalg.norm(plane[:3])
        indices=tuple(np.flatnonzero(np.abs(points@plane[:3]+plane[3])<=tolerance*np.linalg.norm(plane[:3])))
        if len(indices)<3 or indices in faces:continue
        faces.add(indices)
        face=points[list(indices)]
        centre=face.mean(axis=0)
        axis=np.eye(3)[np.argmin(np.abs(normal))]
        right=np.cross(normal,axis);right/=np.linalg.norm(right)
        up=np.cross(normal,right)
        order=np.argsort(np.arctan2((face-centre)@up,(face-centre)@right))
        face=face[order]-reference
        for i in range(1,len(face)-1):tetrahedra.append([face[0],face[i],face[i+1]])
    if not tetrahedra:return reference
    tetrahedra=np.asarray(tetrahedra)
    weights=np.abs(np.linalg.det(tetrahedra))
    if not weights.sum():return reference
    return reference+np.average(tetrahedra.sum(axis=1)/4,axis=0,weights=weights)


def enclosing_crop(points,source,manual):
    if not len(points):return None
    # Include boundary cells and an interpolation margin.
    low=np.floor((points.min(axis=0)-source.origin)/source.spacing+.5).astype(int)-1
    high=np.ceil((points.max(axis=0)-source.origin)/source.spacing+.5).astype(int)+1
    limits=np.asarray(manual)
    low=np.maximum(low,limits[:,0]);high=np.minimum(high,limits[:,1])
    if np.any(low>=high):return None
    return tuple((int(a),int(b)) for a,b in zip(low,high))


def contains(outer,inner):
    return all(a<=c and b>=d for (a,b),(c,d) in zip(outer,inner))


class AutoDetail(SlabSlice):
    def init_auto_detail(self):
        from .diagram_data import DiagramData
        self._diagram_data=DiagramData(self)
        self.server.controller.on_server_ready.add(self._diagram_data.request)
        self.server.controller.on_server_exited.add(self._diagram_data.close)
        self._detail_timer=None
        self._detail_legacy_position=None
        self._detail_legacy_thickness=None
        self._detail_overview=None
        self._detail_planes=None
        self._detail_frozen=None
        self._detail_key=None
        self._slab_key=None
        self._detail_plan=None
        self._detail_failure=None
        self._detail_changed_at=0.
        self._detail_cache=DecodedChunkCache()
        self._detail_busy=False
        self._detail_rendering=False
        self.state.update(detail_enabled=False,detail_depth=100.,detail_position=0.,detail_frozen=False,detail_level=0,
                          detail_thickness_um=None,detail_min_um=1.,detail_max_um=1000.,detail_depth_um='',detail_notice='',depth_diagram_svg='',depth_diagram_error='')
        self.state.update(detail_position_draft=0.,detail_depth_draft=100.,detail_thickness_draft='')
        self.state.client_only('detail_position_draft','detail_depth_draft','detail_thickness_draft')
        self.server.controller.trigger('nim_auto_detail')(self.receive_auto_detail)

    def reset_auto_detail(self):
        self._diagram_data.close()
        self._detail_cache.clear()
        self._detail_cache.close()
        if self._detail_timer:self._detail_timer.cancel()
        self._detail_timer=None
        self._detail_legacy_position=None
        self._detail_legacy_thickness=None
        self._detail_overview=None
        self._detail_planes=self._detail_frozen=self._detail_key=self._detail_plan=None
        self._slab_key=None
        self._detail_failure=None
        self._detail_busy=False
        self.state.update(detail_enabled=False,detail_depth=100.,detail_position=0.,detail_frozen=False,
                          detail_thickness_um=None,detail_depth_um='',detail_notice='',depth_diagram_svg='',depth_diagram_error='')
        if hasattr(self,'mapper'):self.mapper.RemoveAllClippingPlanes()

    def auto_detail_state(self):
        return dict(enabled=bool(self.state.detail_enabled),depth=float(self.state.detail_depth),thickness_um=self.physical_slice_thickness_um(),position=float(self.state.detail_position),position_reference='crop',
                    frozen_planes=self._detail_frozen.tolist() if self._detail_frozen is not None else None)

    def restore_auto_detail(self,spec,level=None):
        self._detail_legacy_position=(float(spec.get('position',0.)) if spec.get('enabled') and spec.get('position_reference')!='crop' else None)
        self._detail_legacy_thickness=(float(spec.get('depth',100.)) if 'thickness_um' not in spec and float(spec.get('depth',100.))<100 else None)
        self._detail_frozen=np.asarray(spec['frozen_planes'],dtype=float) if spec.get('frozen_planes') is not None else None
        self._detail_key=None
        self._slab_key=None
        self.state.update(detail_enabled=(self.state.render_level if level is None else level)=='auto',detail_depth=spec.get('depth',100.),detail_position=spec.get('position',0.),
                          detail_thickness_um=spec.get('thickness_um'),detail_frozen=self._detail_frozen is not None)

    def thickness_limits_um(self):
        source=self.render_source
        minimum=max(1e-9,float(np.min(source.spacing))*1000)
        maximum=max(minimum*2,float(np.linalg.norm(np.asarray(source.shape[::-1])*source.spacing))*1000)
        return minimum,maximum

    def thickness_from_slider(self,depth):
        if depth>=100:return None
        minimum,maximum=self.thickness_limits_um()
        return minimum*(maximum/minimum)**(depth/99)

    def slider_from_thickness(self,thickness):
        if thickness is None:return 100.
        minimum,maximum=self.thickness_limits_um()
        return float(np.clip(99*math.log(thickness/minimum)/math.log(maximum/minimum),0,99))

    def physical_slice_thickness_um(self):
        if float(self.state.detail_depth)>=100:return None
        value=self.state.detail_thickness_um
        return self.thickness_from_slider(float(self.state.detail_depth)) if value is None else float(value)

    def migrate_slice_thickness(self):
        if self._detail_legacy_thickness is None:return
        depth=self._detail_legacy_thickness
        thickness=(max(0.,float(self._detail_frozen[-2,3]+self._detail_frozen[-1,3]))*1000
                   if self._detail_frozen is not None else self.camera_view_span()*2**(-3+6*depth/100)*1000)
        thickness=max(self.thickness_limits_um()[0],thickness)
        self.state.update(detail_thickness_um=thickness,detail_depth=self.slider_from_thickness(thickness))
        self._detail_legacy_thickness=None

    def migrate_depth_position(self):
        if self._detail_legacy_position is None:return
        camera=self.renderer.GetActiveCamera()
        bounds=np.asarray(self.crop_world_bounds(self.state.crop_bounds)).reshape(3,2)
        corners=np.array([(*p,1.) for p in product(*bounds)]) @ self.sample_pose_matrix().T
        depths=(corners[:,:3]-camera.GetFocalPoint()) @ np.asarray(camera.GetDirectionOfProjection())
        old=self._detail_legacy_position/100*max(abs(depths.min()),abs(depths.max()))
        self.state.detail_position=float(np.clip(200*(old-depths.min())/max(1e-15,np.ptp(depths))-100,-100,100))
        self._detail_legacy_position=None

    def receive_auto_detail(self,spec,context):
        if context!=self.state.sample_context or not self.state.has_volume or self.state.volume_loading:return
        try:
            depth=float(spec['depth'])
            if not math.isfinite(depth) or not 0<=depth<=100:raise ValueError('Depth must be between 0 and 100.')
            position=float(spec.get('position',self.state.detail_position))
            if not math.isfinite(position) or not -100<=position<=100:raise ValueError('Slice position must be between −100 and 100.')
            thickness=spec.get('thickness_um',
                self.physical_slice_thickness_um() if depth==float(self.state.detail_depth) else self.thickness_from_slider(depth))
            if thickness is not None:
                thickness=float(thickness)
                minimum=self.thickness_limits_um()[0]
                if not math.isfinite(thickness) or thickness<minimum:raise ValueError(f'Slice thickness must be at least {minimum:.5g} µm.')
            if 'thickness_um' in spec:depth=self.slider_from_thickness(thickness)
            enabled=bool(spec['enabled']);was_enabled=bool(self.state.detail_enabled)
            self.state.update(detail_enabled=enabled,detail_depth=depth,detail_thickness_um=thickness,detail_position=position,render_error='')
            if was_enabled and not enabled:self.stop_detail_loading()
            if 'freeze' in spec:
                self._detail_frozen=self.detail_view_planes().copy() if spec['freeze'] else None
                self.state.detail_frozen=self._detail_frozen is not None
            self._slab_key=self._detail_key=None;self._detail_failure=None
            if enabled:
                self.cancel_render_load()
                self.state.render_level='auto'
                self._render_spec=dict(crop=tuple(map(tuple,self.state.crop_bounds)),level='auto')
            self.detail_refresh()
            if was_enabled and not enabled:
                self.receive_volume_view(dict(crop=self.state.crop_bounds,level=self.state.render_level,
                    limit=self.state.volume_preview_mib),context)
            self.view.update()
            self.schedule_project_save()
        except (KeyError,TypeError,ValueError) as error:
            self.state.render_error=str(error)
        self.state.flush()

    def depth_slab_planes(self,crop=None,*,report_depth=True):
        """Depth-only half-spaces, independent of camera translation/frustum."""
        camera=self.renderer.GetActiveCamera()
        direction=np.asarray(camera.GetDirectionOfProjection())
        bounds=np.asarray(self.crop_world_bounds(crop or self.state.crop_bounds)).reshape(3,2)
        pose=self.sample_pose_matrix()
        corners=np.array([(*p,1.) for p in product(*bounds)]) @ pose.T
        depths=corners[:,:3] @ direction
        value=float(self.state.detail_depth)
        thickness=float(np.ptp(depths)) if value>=100 else self.physical_slice_thickness_um()/1000
        thickness=max(float(np.min(self.render_source.spacing)),thickness)
        if report_depth:self.state.detail_depth_um=f'{thickness*1000:.5g} µm'
        centre=float(depths.min())+(float(self.state.detail_position)+100)/200*float(np.ptp(depths))
        world=np.array([np.r_[direction,-centre+thickness/2],np.r_[-direction,centre+thickness/2]])
        local=world @ pose
        return local/np.linalg.norm(local[:,:3],axis=1)[:,None]

    def detail_view_planes(self,crop=None,*,report_depth=True):
        camera=self.renderer.GetActiveCamera()
        copy=vtk.vtkCamera();copy.DeepCopy(camera)
        # Plan from the centre camera, independently of which eye rendered last.
        copy.SetEyeAngle(0.)
        coefficients=[0.]*24
        copy.GetFrustumPlanes(self.renderer.GetTiledAspectRatio(),coefficients)
        sides=np.asarray(coefficients).reshape(6,4)[:4]
        if self.window.GetStereoRender():
            bounds=np.asarray(self.crop_world_bounds(crop or self.state.crop_bounds)).reshape(3,2)
            corners=np.array([(*p,1.) for p in product(*bounds)]) @ self.sample_pose_matrix().T
            depths=(corners[:,:3]-camera.GetPosition()) @ np.asarray(camera.GetDirectionOfProjection())
            convergence=(self._stereo_model['convergence'] if self._stereo_model is not None else camera.GetDistance())
            margin=math.tan(math.radians(camera.GetEyeAngle()/2))*max(abs(depths-convergence))
            sides=sides.copy()
            sides[:,3]+=margin*np.linalg.norm(sides[:,:3],axis=1)
        local=sides @ self.sample_pose_matrix()
        local=local/np.linalg.norm(local[:,:3],axis=1)[:,None]
        return np.vstack([local,self.depth_slab_planes(crop,report_depth=report_depth)])

    def detail_clip(self):
        self.mapper.RemoveAllClippingPlanes()
        if self._detail_planes is None:return
        world=self.slab_clip_planes() @ np.linalg.inv(self.sample_pose_matrix())
        for coefficients in world:
            normal=coefficients[:3]
            plane=vtk.vtkPlane();plane.SetNormal(*normal)
            plane.SetOrigin(*(-coefficients[3]*normal/(normal @ normal)))
            self.mapper.AddClippingPlane(plane)

    def slab_clip_planes(self,planes=None,crop=None):
        """Physical slab depth only; the view frustum never cuts the sample."""
        if planes is None:planes=self._detail_planes
        planes=np.asarray(planes)[-2:]
        if float(self.state.detail_depth)<100:return planes
        bounds=np.asarray(self.crop_world_bounds(crop or self.state.crop_bounds)).reshape(3,2)
        corners=np.array(list(product(*bounds)))
        normal=planes[-2,:3];depths=corners @ normal
        result=planes.copy()
        result[-2]=np.r_[normal,-depths.min()]
        result[-1]=np.r_[-normal,depths.max()]
        return result

    def detail_region_planes(self):
        """Load the part of the physical slab visible through the current camera."""
        return np.vstack([self.detail_view_planes(report_depth=False)[:4],self.slab_clip_planes()])

    def detail_camera_key(self):
        camera=self.renderer.GetActiveCamera()
        return (tuple(np.round((*camera.GetPosition(),*camera.GetFocalPoint(),*camera.GetViewUp(),
                    camera.GetViewAngle(),camera.GetParallelScale(),float(camera.GetParallelProjection()),
                    self.renderer.GetTiledAspectRatio()),9)),
                tuple(self.sample_pose_matrix().ravel()),tuple(map(tuple,self.state.crop_bounds)),
                float(self.state.detail_depth),self.physical_slice_thickness_um(),float(self.state.detail_position),float(self.state.volume_preview_mib),bool(self.state.detail_frozen),
                bool(self.window.GetStereoRender()),float(camera.GetEyeAngle()))

    def detail_render_start(self,*_):
        if self._detail_rendering:return
        self.schedule_slab_slice()
        if self.state.volume_loading or not self.state.has_volume:return
        self._detail_rendering=True
        try:self.detail_refresh()
        except Exception as error:
            self.state.render_error=f'Volume view: {error}'
        finally:self._detail_rendering=False

    def refresh_slab(self,key=None,force=False):
        """Apply the viewing slab independently of data-loading policy."""
        if not self.state.has_volume or self.state.volume_loading:return
        if key is None:key=self.detail_camera_key()
        if not force and key==self._slab_key:return
        self._slab_key=key
        planes=self._detail_frozen if self._detail_frozen is not None else self.detail_view_planes()
        if self._detail_frozen is not None:
            thickness=max(0.,planes[-2,3]+planes[-1,3])
            self.state.detail_depth_um=f'{thickness*1000:.5g} µm'
        self._detail_planes=planes
        self.detail_clip()

    def stop_detail_loading(self):
        """Leave the viewing slab in place when leaving automatic detail."""
        self.cancel_render_load()
        if self._detail_timer:self._detail_timer.cancel()
        self._detail_timer=None
        self._detail_plan=self._detail_key=self._detail_failure=self._detail_overview=None
        self._detail_cache.clear()
        self.state.update(detail_enabled=False,detail_notice='')

    def detail_refresh(self,force=False):
        if not self.state.has_volume or self.state.volume_loading:return
        key=self.detail_camera_key()
        self.refresh_slab(key,force)
        if not self.state.detail_enabled:return
        changed=key!=self._detail_key
        if not force and not changed:return
        if changed:self._detail_changed_at=time.monotonic()
        self._detail_key=key
        planes=self.detail_region_planes()
        manual=tuple(map(tuple,self.state.crop_bounds))
        points=region_vertices(planes,self.crop_world_bounds(manual))
        required=enclosing_crop(points,self.render_source,manual)
        if required is None:
            self._detail_plan=None
            self.state.detail_notice='No sample in view'
            if self._detail_timer:self._detail_timer.cancel()
            self._detail_timer=None
            self.cancel_render_load()
            return
        self.state.detail_notice=''
        total=float(self.state.volume_preview_mib)
        overview_budget=max(1.,min(8.,total/8))
        budget=max(1.,total-overview_budget)
        self._detail_cache.resize(min(256.,max(8.,2*total))*1024**2)
        # Fetch extra coverage, but test reuse against the actual visible region.
        # Padding all image axes protects oblique rotations as well as pans.
        crop=tuple((max(a,c-int(math.ceil((d-c)*.12))),
                    min(b,d+int(math.ceil((d-c)*.12))))
                   for (c,d),(a,b) in zip(required,manual))
        options=self.render_source.level_options(budget,crop)
        pixel=self.camera_view_span()/max(1,self.renderer.GetSize()[1])
        fitting=[o for o in options if o['fits']]
        chosen=fitting[0] if fitting else options[-1]
        useful=[o for o in fitting if max(o['spacing'])<=pixel*1.5]
        if useful:chosen=useful[-1]
        old=self._detail_plan
        if old and old['level']<len(options):
            previous=options[old['level']]
            if previous['fits'] and pixel*.65<=max(previous['spacing'])<=pixel*1.8:chosen=previous
        stride=1
        while np.prod([(n+stride-1)//stride for n in chosen['shape']])*self.render_source.images[chosen['level']].data.dtype.itemsize>budget*1024**2:
            stride*=2
        self._detail_plan=dict(crop=crop,required=required,level=chosen['level'],budget=budget,
                              spacing=np.asarray(chosen['spacing'])*stride,
                              request_level=chosen['level'] if chosen['fits'] else 'auto')
        self.state.detail_level=chosen['level']
        overview_key=(id(self.render_source),manual,overview_budget)
        if self._detail_overview and self._detail_overview[0]!=overview_key:self._detail_overview=None
        loaded=getattr(self,'loaded_volume',None)
        if loaded is not None and loaded.source is self.render_source:
            if loaded.values.nbytes<=overview_budget*1024**2 and self._detail_overview is None:
                self._detail_overview=(overview_key,loaded)
            if self.detail_sufficient(loaded,self._detail_plan):
                if self._detail_timer:self._detail_timer.cancel()
                self._detail_timer=None
                return
        # Never replace useful detail merely because its padded box is too small.
        # Only use a retained coarse array when it restores otherwise absent coverage.
        if (self._detail_overview and loaded is not self._detail_overview[1]
                and not self.detail_overlap(loaded,required)
                and contains(self._detail_overview[1].crop,required)):
            self.install_detail_volume(self._detail_overview[1],render=False)
        self.schedule_detail()

    @staticmethod
    def detail_overlap(volume,crop):
        if volume is None or volume.crop is None:return 0.
        intersection=np.prod([max(0,min(b,d)-max(a,c)) for (a,b),(c,d) in zip(volume.crop,crop)])
        return float(intersection/np.prod([b-a for a,b in crop]))

    def detail_sufficient(self,volume,plan):
        return (volume is not None and volume.source is self.render_source and volume.crop is not None
                and contains(volume.crop,plan['required'])
                and (volume.display_threshold is None or volume.display_threshold==self.display_array_key()[2])
                and (volume.refinement_crop is None or contains(volume.refinement_crop,plan['required'])
                     or np.all(np.asarray(plan['spacing'])>=np.asarray(volume.refinement_spacing)*(1-1e-8)))
                and np.all(np.asarray(volume.spacing)<=plan['spacing']*1.01)
                and volume.values.nbytes<=plan['budget']*1024**2)

    def schedule_detail(self):
        if self._detail_busy or self._detail_timer is not None:return
        try:loop=asyncio.get_running_loop()
        except RuntimeError:return
        # One settling policy, shared by initial and subsequent refinement stages.
        # Once stable, continue through the remaining stages without another delay.
        delay=max(0.,.10-(time.monotonic()-self._detail_changed_at))
        self._detail_timer=loop.call_later(delay,self.detail_request)

    def detail_request(self):
        self._detail_timer=None
        if not self.state.detail_enabled or self._detail_plan is None or self.state.volume_loading:return
        if self._detail_busy:return
        plan=self._detail_plan
        loaded=getattr(self,'loaded_volume',None)
        if self.detail_sufficient(loaded,plan):return
        target=plan['level']
        candidates=[]
        # Two intermediate scales at most; coarse data covers the new view,
        # rather than repeatedly displaying a tiny full-sample overview.
        for level in range(min(len(self.render_source.images)-1,target+2),target,-1):
            spacing=self.render_source.geometry(self.render_source.images[level])[0]
            candidates.append((level,plan['budget'],spacing))
        if plan['request_level']=='auto':
            # Single-scale and unusually large coarsest levels refine by stride.
            coarse_budget=max(1.,plan['budget']/8)
            candidates.append(('auto',coarse_budget,plan['spacing']*2))
        candidates.append((plan['request_level'],plan['budget'],plan['spacing']))
        useful=self.detail_overlap(loaded,plan['required'])>=.6
        for level,budget,spacing in candidates:
            if (loaded is not None and loaded.source is self.render_source
                    and (loaded.display_threshold is None or loaded.display_threshold==self.display_array_key()[2])
                    and np.all(np.asarray(loaded.spacing)<=np.asarray(spacing)*1.01)
                    and (contains(loaded.crop,plan['required']) or useful)
                    and loaded.values.nbytes<=plan['budget']*1024**2):
                continue
            failure=(plan['crop'],level,budget)
            if failure==self._detail_failure:return
            self._detail_busy=True
            self.queue_render_load(plan['crop'],level,budget,('detail',))
            return
        # Partial overlap can skip coarser stages, but the final region must cover
        # the whole view even when its spacing equals the currently loaded array.
        failure=(plan['crop'],plan['request_level'],plan['budget'])
        if failure==self._detail_failure:return
        self._detail_busy=True
        self.queue_render_load(*failure,kind=('detail',))

    def install_detail_volume(self,volume,render=True):
        self.volume,self.spacing,self.origin=volume.values,volume.spacing,volume.origin
        self.loaded_volume=volume
        self.set_image_data()
        self.set_crop_planes(self.state.crop_bounds)
        self.detail_clip()
        self.update_render_summary(volume)
        self.reset_clipping_range()
        if render:self.view.update()

    def detail_loaded(self,volume,kind):
        if not self.state.detail_enabled or self._detail_plan is None:return
        plan=self._detail_plan
        # A moved camera can still use a completed intermediate, but not replace
        # a sharper full-coverage array with a late, coarser result.
        loaded=getattr(self,'loaded_volume',None)
        sharper=(loaded is not None and loaded.source is self.render_source
                 and (loaded.display_threshold is None or loaded.display_threshold==self.display_array_key()[2])
                 and self.detail_overlap(loaded,plan['required'])>=.6
                 and np.all(np.asarray(loaded.spacing)<=np.asarray(volume.spacing)*1.01))
        if (contains(volume.crop,plan['required']) and volume.values.nbytes<=plan['budget']*1024**2
                and not self.detail_sufficient(loaded,plan)
                and not (sharper and np.any(np.asarray(volume.spacing)>np.asarray(loaded.spacing)*1.01))):
            total=float(self.state.volume_preview_mib)
            overview_budget=max(1.,min(8.,total/8))
            if volume.values.nbytes<=overview_budget*1024**2:
                self._detail_overview=((id(self.render_source),tuple(map(tuple,self.state.crop_bounds)),overview_budget),volume)
            self.install_detail_volume(volume)

    def detail_load_finished(self):
        self._detail_busy=False
        if self.state.detail_enabled:
            self.detail_refresh(force=True)
