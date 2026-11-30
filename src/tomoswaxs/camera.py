"""Camera-only orbit controls, independent of measured sample coordinates."""
import math
from itertools import product
import numpy as np
import vtk
from .orientation import sample_rotation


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
        self.state.update(camera_angle=0.,draft_camera_angle=0.,stereo_enabled=False,stereo_strength=2.,stereo_swap=False,stereo_notice='')
        self.state.client_only('draft_camera_angle')
        self.server.controller.trigger('nim_camera_angle')(self.receive_camera_angle)
        self.server.controller.trigger('nim_beam_view')(self.receive_beam_view)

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
        camera=self.renderer.GetActiveCamera()
        try:strength=float(self.state.stereo_strength)
        except (TypeError,ValueError):return
        if not math.isfinite(strength) or not 0<=strength<=5:return
        angle=0.
        if self.window.GetStereoRender():
            distance=max(camera.GetDistance(),1e-12)
            # Scale the baseline with visible span and camera distance.
            ratio=min(1.,self.camera_view_span()/(2*distance*math.tan(math.radians(15))))
            if self.state.has_volume:
                world=self.camera_sample_points()
                depths=(world-np.asarray(camera.GetPosition())) @ np.asarray(camera.GetDirectionOfProjection())
                # Reduce the baseline as the foreground approaches the camera,
                # bounding disparity instead of letting near-plane parallax diverge.
                ratio*=max(0.,min(1.,float(depths.min())/distance))
            angle=math.degrees(2*math.atan(math.tan(math.radians(strength/2))*ratio))
        if not math.isclose(camera.GetEyeAngle(),angle,rel_tol=1e-10,abs_tol=1e-12):
            camera.SetEyeAngle(angle)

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
        # A live slab's thickness follows zoom; track its newly derived centre.
        shift=self.orbit_pivot()-pivot
        camera.SetPosition(*(np.asarray(camera.GetPosition())+shift))
        camera.SetFocalPoint(*(np.asarray(camera.GetFocalPoint())+shift))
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

    def camera_sample_points(self):
        bounds=np.asarray(self.crop_world_bounds(self.state.crop_bounds)).reshape(3,2)
        key=(id(self.render_source),self.display_array_key()[2])
        if getattr(self,'_camera_data_key',None)==key:
            clipped=np.column_stack([np.maximum(bounds[:,0],self._camera_data_bounds[:,0]),
                                     np.minimum(bounds[:,1],self._camera_data_bounds[:,1])])
            if np.all(clipped[:,1]>clipped[:,0]):bounds=clipped
        corners=np.array([(*point,1.) for point in product(*bounds)])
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
        if float(self.state.detail_depth)>=100:return centre
        from .auto_detail import region_centre
        # Only slab depth planes participate, including for frozen regions.
        # Frustum sides determine loading coverage, not rotation geometry.
        planes=(self._detail_frozen[-2:] if self._detail_frozen is not None
                else self.depth_slab_planes(report_depth=False))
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
        # A live slab changes orientation with the camera. Track its derived
        # centre, preserving the same camera-space offset from that centre.
        # This makes separate small turns compose like one larger turn.
        shift=self.orbit_pivot()-pivot
        camera.SetPosition(*(np.asarray(camera.GetPosition())+shift))
        camera.SetFocalPoint(*(np.asarray(camera.GetFocalPoint())+shift))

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
        self.schedule_project_save()
