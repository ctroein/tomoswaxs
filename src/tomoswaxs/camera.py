"""Camera-only orbit controls, independent of measured sample coordinates."""
import math
from itertools import product
import numpy as np
import vtk
from .orientation import sample_rotation


STEREO_DISPARITY_FRACTION = .02  # Initial cap, as a fraction of viewer width.


def stereo_projection(strength,convergence,depths,*,parallel,scale,width,height,view_angle,horizontal=False,foreground='reduce'):
    """Nominal eye angle, capped by projected near/far disparity in pixels."""
    tangent=math.tan(math.radians(strength/2))
    baseline=2*convergence*tangent
    if parallel:
        pixels_per_unit=height/(2*scale)
        coefficient=max(abs(1-depth/convergence) for depth in depths)*pixels_per_unit
    else:
        focal_pixels=(width if horizontal else height)/(2*math.tan(math.radians(view_angle/2)))
        coefficient=max(abs(1/depth-1/convergence) for depth in depths)*focal_pixels
    limit=width*STEREO_DISPARITY_FRACTION
    predicted=baseline*coefficient
    # Clip mode retains the nominal baseline. Solve the foreground disparity
    # equation for depth; background disparity remains unchanged in this mode.
    clip_near=0.
    if foreground=='clip' and baseline>0:
        if parallel:
            clip_near=max(0.,convergence*(1-limit/(pixels_per_unit*baseline)))
        else:
            clip_near=1/(1/convergence+limit/(focal_pixels*baseline))
    limited=foreground=='reduce' and predicted>limit*(1+1e-10)
    if limited:baseline=limit/coefficient
    return dict(angle=math.degrees(2*math.atan(baseline/(2*convergence))),
                baseline=baseline,convergence=convergence,limited=limited,
                disparity=baseline*coefficient,limit=limit,clip_near=clip_near)


def axis_rotation(axis,angle):
    axis=np.asarray(axis,dtype=float);axis=axis/np.linalg.norm(axis)
    x,y,z=axis
    cross=np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
    radians=math.radians(angle)
    return np.eye(3)+math.sin(radians)*cross+(1-math.cos(radians))*(cross@cross)


class CameraControls:
    def update_clipping_for_render(self,*_):
        if self.state.beamline_visible:self.reset_clipping_range()

    def reset_clipping_range(self,*_):
        """Keep useful depth precision at station scale and protect nearby CT."""
        self.renderer.ResetCameraClippingRange(self.scene_bounds())
        if not self.state.beamline_visible:return
        camera=self.renderer.GetActiveCamera()
        near,far=camera.GetClippingRange()
        # A camera inside the station's enclosing box has no useful lower
        # depth bound. Do not spend precision on the first 0.5% of its orbit
        # distance; unlike a fixed world-space cutoff this follows dolly zoom.
        near=max(near,camera.GetDistance()*.005)
        if self.state.has_volume:
            points=self.camera_sample_points()
            depths=(points-np.asarray(camera.GetPosition())) @ np.asarray(camera.GetDirectionOfProjection())
            front=float(depths.min())
            if front>0:
                # Large equipment behind the camera must not push the near
                # plane through a micron-scale sample. Leave a generous guard.
                near=min(near,front*.5)
            else:
                # Inside the crop, retain the small distance-scaled cutoff.
                near=min(near,camera.GetDistance()*.005)
        near=max(1e-9,min(near,far*.5))
        camera.SetClippingRange(near,far)

    def init_camera_controls(self):
        self.state.update(camera_angle=0.,draft_camera_angle=0.,stereo_enabled=False,stereo_strength=2.,stereo_swap=False,stereo_foreground='reduce',stereo_notice='',
                          stereo_eye_angle=0.,stereo_status='Eye angle 0°. Glasses off.')
        self._stereo_model=None
        self._stereo_main_camera=None
        self._stereo_render_camera=vtk.vtkCamera()
        self.state.update(draft_stereo_enabled=False,draft_stereo_strength=2.,draft_stereo_swap=False,draft_stereo_foreground='reduce')
        self.state.client_only('draft_camera_angle','draft_stereo_enabled','draft_stereo_strength','draft_stereo_swap','draft_stereo_foreground')
        self.server.controller.trigger('nim_stereo')(self.receive_stereo)
        self.server.controller.trigger('nim_camera_angle')(self.receive_camera_angle)
        self.server.controller.trigger('nim_beam_view')(self.receive_beam_view)

    def receive_stereo(self,values):
        """Apply one complete glasses selection between queued interactions."""
        try:
            enabled,swap=values['enabled'],values['swap']
            if type(enabled) is not bool or type(swap) is not bool:raise ValueError()
            strength=float(values['strength'])
            if not math.isfinite(strength) or not 0<=strength<=5:raise ValueError()
        except (KeyError,TypeError,ValueError):
            self.state.stereo_notice='Use a stereo strength between 0 and 5.'
            return
        foreground=values.get('foreground',self.state.stereo_foreground)
        if foreground not in ('reduce','clip'):
            self.state.stereo_notice='Choose Reduce separation or Clip for close foreground.'
            return
        with self.state:
            self.state.update(stereo_enabled=enabled,stereo_strength=strength,stereo_swap=swap,stereo_foreground=foreground,stereo_notice='')
            self.update_stereo()

    def update_stereo(self, **_):
        try:strength=float(self.state.stereo_strength)
        except (TypeError,ValueError):strength=float('nan')
        if not math.isfinite(strength) or not 0<=strength<=5:
            self.state.stereo_notice='Use a stereo strength between 0 and 5.'
            return
        self.state.stereo_notice=''
        self.window.SetStereoTypeToAnaglyph()
        self.window.SetAnaglyphColorMask(3,4) if self.state.stereo_swap else self.window.SetAnaglyphColorMask(4,3)
        self.window.SetAnaglyphColorSaturation(0.)
        self.window.SetStereoRender(bool(self.state.stereo_enabled and strength>0))
        self.sync_stereo_camera()
        if self.state.detail_enabled:
            self._detail_key=None
            self.detail_refresh(force=True)
        self.view.update()

    def sync_stereo_camera(self, *_):
        camera=self._stereo_main_camera or self.renderer.GetActiveCamera()
        try:strength=float(self.state.stereo_strength)
        except (TypeError,ValueError):return
        if not math.isfinite(strength) or not 0<=strength<=5:return
        angle=0.;self._stereo_model=None
        reason='Glasses off.'
        if self.state.stereo_enabled and strength==0:
            reason='Strength is zero.'
        elif self.state.stereo_enabled and not self.window.GetStereoRender():
            reason='Stereo rendering is off.'
        if self.window.GetStereoRender():
            depths=self.stereo_visible_depths() if self.state.has_volume else camera.GetClippingRange()
            if depths is None:
                reason='No visible sample region found.'
            else:
                direction=np.asarray(camera.GetDirectionOfProjection())
                convergence=float((self.orbit_pivot()-camera.GetPosition())@direction)
                if convergence<=0:
                    # If the selected centre is behind the camera, balance the
                    # positive visible depths, without retaining an old centre.
                    near,far=depths
                    convergence=(near+far)/2 if camera.GetParallelProjection() else 2*near/(1+near/far)
                width,height=self.renderer.GetSize()
                self._stereo_model=stereo_projection(strength,convergence,depths,
                    parallel=bool(camera.GetParallelProjection()),scale=camera.GetParallelScale(),
                    width=max(1,width),height=max(1,height),view_angle=camera.GetViewAngle(),
                    horizontal=bool(camera.GetUseHorizontalViewAngle()),foreground=self.state.stereo_foreground)
                angle=self._stereo_model['angle']
                reason=('Limited to 2% of view width.' if self._stereo_model['limited'] else 'Stereo active.')
                if self.state.stereo_foreground=='clip':
                    near=max(camera.GetClippingRange()[0],self._stereo_model['clip_near'])
                    reason=f'Near plane {near*1000:.5g} µm from camera.'
        if not math.isclose(camera.GetEyeAngle(),angle,rel_tol=1e-10,abs_tol=1e-12):
            camera.SetEyeAngle(angle)
        actual=float(camera.GetEyeAngle())
        self.state.update(stereo_eye_angle=actual,stereo_status=f'Eye angle {actual:.3g}°. {reason}')

    def begin_stereo_render(self,*_):
        """Give VTK a convergence distance without changing navigation state."""
        if self._stereo_main_camera is not None:return
        self.sync_stereo_camera()
        if not self.window.GetStereoRender() or self._stereo_model is None:return
        camera=self.renderer.GetActiveCamera()
        render_camera=self._stereo_render_camera
        render_camera.DeepCopy(camera)
        direction=np.asarray(camera.GetDirectionOfProjection())
        render_camera.SetFocalPoint(*(np.asarray(camera.GetPosition())+direction*self._stereo_model['convergence']))
        if self._stereo_model['clip_near']>0:
            near,far=camera.GetClippingRange()
            near=max(near,self._stereo_model['clip_near'])
            render_camera.SetClippingRange(near,max(far,near*(1+1e-6)))
        self._stereo_main_camera=camera
        self.renderer.SetActiveCamera(render_camera)

    def end_stereo_render(self,*_):
        if self._stereo_main_camera is None:return
        self.renderer.SetActiveCamera(self._stereo_main_camera)
        self._stereo_main_camera=None

    def stereo_visible_depths(self):
        """Visible opacity-bearing material, including interpolation support."""
        from .stereo_depth import material_depths
        camera=self._stereo_main_camera or self.renderer.GetActiveCamera()
        centre_camera=vtk.vtkCamera();centre_camera.DeepCopy(camera)
        centre_camera.SetEyeAngle(0.)
        coefficients=[0.]*24
        centre_camera.GetFrustumPlanes(self.renderer.GetTiledAspectRatio(),coefficients)
        planes=np.asarray(coefficients).reshape(6,4)
        pose=self.sample_pose_matrix()
        slab=(self._detail_frozen if self._detail_frozen is not None
              else self.depth_slab_planes(report_depth=False))
        constraints=np.vstack([planes @ pose,self.slab_clip_planes(slab)])
        direction=np.asarray(camera.GetDirectionOfProjection())
        # Express axial depth as an affine function in image coordinates.
        image_direction=pose[:3,:3].T@direction
        image_position=pose[:3,:3].T@(np.asarray(camera.GetPosition())-pose[:3,3])
        depths=material_depths(self).depth_range(constraints,
            self.crop_world_bounds(self.state.crop_bounds),image_position,image_direction)
        if depths is None:return None
        near,far=camera.GetClippingRange()
        # Intersection tolerance can place vertices just outside a clip plane.
        return max(near,depths[0]),min(far,depths[1])

    def receive_beam_view(self,context=None):
        if self.state.volume_loading or not self.state.has_volume or context!=self.state.sample_context:
            return
        self.reset_camera(True)

    def zoom_limits(self):
        """Finest-voxel magnification and a nondegenerate eye-to-target distance."""
        camera=self.renderer.GetActiveCamera()
        coordinate=max(1.,np.max(np.abs(camera.GetPosition())),np.max(np.abs(self.orbit_pivot())))
        precision=max(1e-12,math.ulp(float(coordinate))*64)
        if self.state.has_volume:
            voxel=float(min(self.render_source.spacing))
            bounds=np.asarray(self.crop_world_bounds(self.state.crop_bounds)).reshape(3,2)
            fit=float(np.linalg.norm(np.ptp(bounds,axis=1)))/min(1.,max(1e-6,self.renderer.GetTiledAspectRatio()))
            minimum=max(precision,min(max(1,self.renderer.GetSize()[1])*voxel/4,fit))
            distance=max(precision,2*voxel)
        else:
            # Equipment without a volume has no voxel resolution to magnify.
            minimum=max(precision,float(np.linalg.norm(np.ptp(np.asarray(self.beamline.bounds).reshape(3,2),axis=1)))*1e-6)
            distance=max(precision,minimum/10)
        return minimum,max(minimum,self.zoom_out_limit),distance

    def zoom_target_geometry(self):
        camera=self.renderer.GetActiveCamera()
        pivot=self.orbit_pivot()
        direction=np.asarray(camera.GetDirectionOfProjection())
        depth=float((pivot-camera.GetPosition())@direction)
        span=(2*camera.GetParallelScale() if camera.GetParallelProjection()
              else 2*max(0.,depth)*math.tan(math.radians(camera.GetViewAngle()/2)))
        return pivot,direction,depth,span

    def zoom_camera(self,factor,*,dolly=True):
        """Zoom about the derived centre, preserving its screen position and view direction."""
        if not math.isfinite(factor) or factor<=0:return
        camera=self.renderer.GetActiveCamera()
        minimum,maximum,min_distance=self.zoom_limits()
        pivot,direction,depth,span=self.zoom_target_geometry()
        if depth<=0 or span<=0:
            # A restored camera looking away from its target has no projection
            # to preserve. Recover a view along its existing direction.
            depth=max(min_distance,camera.GetDistance())
            side=np.zeros(3)
            span=(2*camera.GetParallelScale() if camera.GetParallelProjection()
                  else 2*depth*math.tan(math.radians(camera.GetViewAngle()/2)))
        else:
            side=pivot-np.asarray(camera.GetPosition())-direction*depth
        wanted=float(np.clip(span/factor,minimum,maximum))
        ratio=wanted/span
        if camera.GetParallelProjection():
            new_depth=max(depth,min_distance)
            camera.SetParallelScale(wanted/2)
        else:
            proportional_depth=depth*ratio if dolly else depth
            new_depth=max(proportional_depth,min_distance)
            if not dolly or new_depth!=proportional_depth:
                camera.SetViewAngle(math.degrees(2*math.atan(wanted/(2*new_depth))))
        position=pivot-direction*new_depth-side*ratio
        camera.SetPosition(*position)
        # Put the focal plane at the target depth without forcing an off-centre
        # target onto the screen centre or changing the viewing direction.
        camera.SetFocalPoint(*(position+direction*new_depth))
        self.reset_clipping_range()
        self.sync_stereo_camera()

    def camera_mouse_wheel(self,style,event):
        exponent=style.GetMotionFactor()*style.GetMouseWheelMotionFactor()*.2
        if event=='MouseWheelBackwardEvent':exponent=-exponent
        style.StartDolly()
        try:
            self.zoom_camera(1.1**float(np.clip(exponent,-50,50)))
            style.InvokeEvent(vtk.vtkCommand.InteractionEvent)
            self.interactor.Render()
        finally:style.EndDolly()

    def camera_heading(self):
        camera=self.renderer.GetActiveCamera()
        direction=np.asarray(camera.GetPosition())-camera.GetFocalPoint()
        if np.hypot(direction[0],direction[2])>1e-10:
            return math.degrees(math.atan2(direction[0],direction[2]))
        return float(self.state.camera_angle)

    def sync_camera_angle(self,*_):
        if hasattr(self,'renderer'):
            self.state.camera_angle=round(self.camera_heading(),3)

    def camera_sample_bounds(self):
        bounds=np.asarray(self.crop_world_bounds(self.state.crop_bounds)).reshape(3,2)
        key=(id(self.render_source),self.display_array_key()[2])
        if getattr(self,'_camera_data_key',None)==key:
            clipped=np.column_stack([np.maximum(bounds[:,0],self._camera_data_bounds[:,0]),
                                     np.minimum(bounds[:,1],self._camera_data_bounds[:,1])])
            if np.all(clipped[:,1]>clipped[:,0]):bounds=clipped
        return bounds

    def camera_sample_points(self):
        corners=np.array([(*point,1.) for point in product(*self.camera_sample_bounds())])
        return (corners @ self.sample_pose_matrix().T)[:,:3]

    def visible_crop_centre(self,crop=None):
        bounds=np.asarray(self.crop_world_bounds(crop or self.state.crop_bounds)).reshape(3,2)
        centre=np.r_[bounds.mean(axis=1),1.]
        return (self.sample_pose_matrix() @ centre)[:3]

    def visible_crop_bounds(self):
        bounds=np.asarray(self.crop_world_bounds(self.state.crop_bounds)).reshape(3,2)
        points=np.array([(*point,1.) for point in product(*bounds)])
        world=(points @ self.sample_pose_matrix().T)[:,:3]
        return np.column_stack([world.min(axis=0),world.max(axis=0)]).ravel()

    def orbit_pivot(self):
        """Derive the centre from current geometry; never retain an old pivot."""
        if self.state.beamline_visible and self._beamline_scope!='sample':
            return self.equipment_focus()
        if not self.state.has_volume:return np.zeros(3)
        centre=self.visible_crop_centre()
        if float(self.state.detail_depth)>=100 or self._detail_frozen is None:return centre
        from .volume.detail import region_centre
        # A frozen slab is fixed to the sample. Live slicing or stereo clipping
        # must not make the navigation centre move as the camera turns.
        planes=self._detail_frozen[-2:]
        local=region_centre(planes,self.crop_world_bounds(self.state.crop_bounds))
        if local is None:return centre
        return (self.sample_pose_matrix() @ np.r_[local,1.])[:3]

    def rotate_about_pivot(self,rotation):
        """Preserve framing relative to the centre of the selected region."""
        camera=self.renderer.GetActiveCamera()
        pivot=self.orbit_pivot()
        position=np.asarray(camera.GetPosition())
        focal=np.asarray(camera.GetFocalPoint())
        up=np.asarray(camera.GetViewUp())
        camera.SetPosition(*(pivot+rotation @ (position-pivot)))
        camera.SetFocalPoint(*(pivot+rotation @ (focal-pivot)))
        camera.SetViewUp(*(rotation @ up))
        camera.OrthogonalizeViewUp()

    def upright_camera(self):
        camera=self.renderer.GetActiveCamera()
        normal=-np.asarray(camera.GetDirectionOfProjection())
        up=np.array([0.,1.,0.])-normal*normal[1]
        if np.linalg.norm(up)>1e-9:camera.SetViewUp(*(up/np.linalg.norm(up)))

    def orbit_camera(self,azimuth,elevation):
        """Orbit a possibly off-centre pivot, keeping its screen position fixed."""
        camera=self.renderer.GetActiveCamera()
        upright=bool(self.state.beamline_visible)
        if upright:self.upright_camera()
        up=np.array([0.,1.,0.]) if upright else np.asarray(camera.GetViewUp())
        yaw=axis_rotation(up,azimuth)
        normal=yaw @ -np.asarray(camera.GetDirectionOfProjection())
        right=np.cross(up,normal)
        if np.linalg.norm(right)<1e-8:right=np.cross(camera.GetViewUp(),normal)
        right/=np.linalg.norm(right)
        if upright:
            current=math.degrees(math.asin(np.clip(normal[1],-1.,1.)))
            elevation=float(np.clip(current+elevation,-89.,89.)-current)
        rotation=axis_rotation(right,-elevation) @ yaw
        self.rotate_about_pivot(rotation)
        if upright:self.upright_camera()

    def camera_mouse_move(self,style,_event):
        mode=style.GetState()
        if mode not in (vtk.VTKIS_ROTATE,vtk.VTKIS_SPIN,vtk.VTKIS_DOLLY):
            style.OnMouseMove();return
        if mode==vtk.VTKIS_SPIN and self.state.beamline_visible:return
        x,y=self.interactor.GetEventPosition()
        old_x,old_y=self.interactor.GetLastEventPosition()
        width,height=self.window.GetSize()
        if not width or not height:return
        if mode==vtk.VTKIS_DOLLY:
            exponent=style.GetMotionFactor()*(y-old_y)/max(1.,height/2)
            self.zoom_camera(1.1**float(np.clip(exponent,-50,50)))
        elif mode==vtk.VTKIS_ROTATE:
            factor=20*style.GetMotionFactor()
            self.orbit_camera((old_x-x)*factor/width,(old_y-y)*factor/height)
        else:
            self.renderer.SetWorldPoint(*self.orbit_pivot(),1.)
            self.renderer.WorldToDisplay()
            cx,cy,_=self.renderer.GetDisplayPoint()
            delta=math.degrees(math.atan2(y-cy,x-cx)-math.atan2(old_y-cy,old_x-cx))
            self.rotate_about_pivot(axis_rotation(self.renderer.GetActiveCamera().GetDirectionOfProjection(),delta))
        self.reset_clipping_range()
        style.InvokeEvent(vtk.vtkCommand.InteractionEvent)
        self.interactor.Render()

    def receive_camera_angle(self,value,finished=True,context=None):
        if self.state.volume_loading or not self.state.has_volume or (context is not None and context!=self.state.sample_context):
            return
        try:angle=float(value)
        except (TypeError,ValueError):return
        if not math.isfinite(angle):return
        angle=self.wrap_angle(angle)
        # Use the exact geometric heading, never rounded UI state.
        delta=self.wrap_angle(angle-self.camera_heading())
        if self.state.beamline_visible:self.upright_camera()
        self.rotate_about_pivot(sample_rotation('y',delta))
        self.reset_clipping_range()
        self.sync_camera_angle()
        self.view.update()
        if finished:self.schedule_project_save()

    def camera_rendered(self,*_):
        self.sync_camera_angle()
        self._diagram_data.request()
        from .volume.diagram import depth_diagram
        self.state.depth_diagram_svg=depth_diagram(self)
        self.schedule_project_save()
