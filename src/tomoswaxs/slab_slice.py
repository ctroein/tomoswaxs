"""Independent camera-aligned sections, with previews from resident voxels."""
import asyncio
import logging
import threading

from .plane_data import PlaneTiles,plane_level,read_plane,resident_plane,coarse_plane_plan
from .volumes import ImportCancelled

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk

from .rendering import create_render_window


def slab_frame(planes):
    """Centre and screen-aligned basis in image coordinates, including frozen views."""
    planes=np.asarray(planes,dtype=float)
    normal=planes[-2,:3]
    right=planes[0,:3]-planes[1,:3]
    right-=normal*np.dot(right,normal)
    right/=np.linalg.norm(right)
    up=np.cross(right,normal)
    # Opposing normalized half-spaces have equal distances on each bisector.
    rows=np.array([planes[0,:3]-planes[1,:3],planes[2,:3]-planes[3,:3],normal])
    rhs=np.array([planes[1,3]-planes[0,3],planes[3,3]-planes[2,3],
                  (planes[-1,3]-planes[-2,3])/2])
    return np.linalg.solve(rows,rhs),right,up


class SlabSlice:
    def init_slab_slice(self):
        self._slice_key=None
        self._slice_timer=None
        self._slice_task=None
        self._slice_active=None
        self._slice_pending=None
        self._slice_cancel=None
        self._slice_desired=None
        self._slice_current=None
        self._slice_failed=None
        self._slice_preview=None
        self._slice_preview_id=None
        self._slice_tiles=PlaneTiles()
        self.state.update(slice_loading=False,slice_level=-1,slice_preview=False,slice_target_level=-1)
        self.state.slice_visible=False
        self.state.client_only('slice_visible')
        self._slice_zoom=None  # None follows fit; otherwise screen pixels per section pixel.
        self._slice_geometry=None
        self._slice_pan=np.zeros(2)
        self._slice_panning=False
        self.state.slice_error=''
        self.slice_window,_=create_render_window(self.render_device)
        self.slice_window.SetOffScreenRendering(True)
        self.slice_window.SetSize(640,480)
        self.slice_renderer=vtk.vtkRenderer()
        self.slice_renderer.SetBackground(.05,.06,.08)
        self.slice_window.AddRenderer(self.slice_renderer)
        self.slice_reslice=vtk.vtkImageResliceToColors()
        self.slice_reslice.SetOutputDimensionality(2)
        self.slice_reslice.SetInterpolationModeToLinear()
        self.slice_reslice.SetLookupTable(self.colors)
        self.slice_reslice.SetBackgroundColor(0,0,0,0)
        self.slice_reslice.BorderOff()
        self.slice_actor=vtk.vtkImageActor()
        self.slice_actor.VisibilityOff()
        self.slice_actor.GetMapper().SetInputConnection(self.slice_reslice.GetOutputPort())
        self.slice_renderer.AddActor(self.slice_actor)
        self.slice_renderer.GetActiveCamera().ParallelProjectionOn()
        interactor=vtk.vtkRenderWindowInteractor()
        interactor.SetRenderWindow(self.slice_window)
        self.slice_interactor=interactor
        self.slice_style=vtk.vtkInteractorStyleUser()
        interactor.SetInteractorStyle(self.slice_style)
        self.slice_style.AddObserver(vtk.vtkCommand.MouseWheelForwardEvent,self.zoom_slab_slice)
        self.slice_style.AddObserver(vtk.vtkCommand.MouseWheelBackwardEvent,self.zoom_slab_slice)
        for event in (vtk.vtkCommand.LeftButtonPressEvent,vtk.vtkCommand.MiddleButtonPressEvent):
            self.slice_style.AddObserver(event,self.begin_slab_pan)
        for event in (vtk.vtkCommand.LeftButtonReleaseEvent,vtk.vtkCommand.MiddleButtonReleaseEvent):
            self.slice_style.AddObserver(event,self.end_slab_pan)
        self.slice_style.AddObserver(vtk.vtkCommand.MouseMoveEvent,self.pan_slab_slice)
        self.server.controller.on_server_exited.add(self.close_slab_slice)
        self.slice_window.AddObserver(vtk.vtkCommand.StartEvent,self.refresh_slab_slice)

    def fit_slab_slice_camera(self):
        """Fit exactly on the limiting viewport dimension, or preserve pixel scale."""
        if self._slice_geometry is None:return
        low,shape,spacing=self._slice_geometry
        width,height=self.slice_window.GetSize()
        if not width or not height:return
        fit=min(width/shape[0],height/shape[1])
        if self._slice_zoom is not None:
            self._slice_zoom=min(max(4.,fit),self._slice_zoom)
            if self._slice_zoom<=fit*(1+1e-9):self._slice_zoom=None
        scale=fit if self._slice_zoom is None else self._slice_zoom
        camera=self.slice_renderer.GetActiveCamera()
        centre=low+(shape-1)*spacing/2
        if self._slice_zoom is None:self._slice_pan[:]=0
        else:
            half_view=np.array([width,height])*spacing/(2*scale)
            extent=np.maximum(0.,shape*spacing/2-half_view)
            self._slice_pan=np.clip(self._slice_pan,-extent,extent)
        centre=centre+self._slice_pan
        camera.SetFocalPoint(float(centre[0]),float(centre[1]),0.)
        camera.SetPosition(float(centre[0]),float(centre[1]),1.)
        camera.SetViewUp(0.,1.,0.)
        camera.SetParallelScale(height*spacing/(2*scale))
        self.slice_renderer.ResetCameraClippingRange()

    def zoom_slab_slice(self,_obj,event):
        if self._slice_geometry is None or not self.slice_actor.GetVisibility():return
        _low,shape,_spacing=self._slice_geometry
        width,height=self.slice_window.GetSize()
        fit=min(width/shape[0],height/shape[1])
        current=fit if self._slice_zoom is None else self._slice_zoom
        steps=min(10.,max(0.,self.slice_style.GetMouseWheelMotionFactor()))
        factor=1.2**steps
        self._slice_zoom=current*(factor if event=='MouseWheelForwardEvent' else 1/factor)
        self.fit_slab_slice_camera()
        if self.server.running:
            self.refresh_slab_slice()
            self.slice_view.update()

    def begin_slab_pan(self,*_):
        self._slice_panning=self._slice_zoom is not None and bool(self.slice_actor.GetVisibility())

    def end_slab_pan(self,*_):
        self._slice_panning=False
        if self.server.running:self.update_slab_slice()

    def pan_slab_slice(self,*_):
        if not self._slice_panning:return
        x,y=self.slice_interactor.GetEventPosition();old_x,old_y=self.slice_interactor.GetLastEventPosition()
        height=max(1,self.slice_window.GetSize()[1])
        pitch=2*self.slice_renderer.GetActiveCamera().GetParallelScale()/height
        self._slice_pan-=np.array([x-old_x,y-old_y])*pitch
        self.fit_slab_slice_camera()
        if self.server.running:
            self.refresh_slab_slice()
            self.slice_view.update()

    def preview_slab_plane(self,key,plan,cached=None):
        loaded=getattr(self,'loaded_volume',None)
        if loaded is not None and loaded.source is not self.render_source:return False
        identity=(key,id(self.volume),tuple(np.broadcast_to(self.spacing,3)),tuple(self.origin))
        if self._slice_preview_id==identity:
            if self._slice_preview and self._slice_key!=(key,self.colors.GetMTime()):
                self.show_plane(*self._slice_preview);return True
            return False
        self._slice_preview_id=identity
        preview,values=resident_plane(self.volume,self.spacing,self.origin,plan)
        has_cached=cached is not None and cached[1].any()
        if not has_cached and not np.isfinite(values).any():return False
        if has_cached:
            fine,coverage=cached
            # Keep exact cached pixels; use the resident preview only in gaps.
            xs=np.clip(np.rint(np.arange(plan['shape'][0])*plan['spacing']/preview['spacing']).astype(int),0,values.shape[1]-1)
            ys=np.clip(np.rint(np.arange(plan['shape'][1])*plan['spacing']/preview['spacing']).astype(int),0,values.shape[0]-1)
            values=values[np.ix_(ys,xs)];values[coverage]=fine[coverage];preview=plan
        self._slice_preview=(key,preview,values)
        self.show_plane(key,preview,values)
        level=plan['level'] if has_cached else (loaded.level if loaded is not None else 0)
        self.state.update(slice_level=level,slice_preview=True)
        return True

    def cancel_slab_read(self):
        if self._slice_cancel:self._slice_cancel.set()
        self._slice_pending=None
        self._slice_desired=self._slice_current=self._slice_failed=None
        self._slice_preview=self._slice_preview_id=None
        self._slice_tiles.clear()
        self.state.update(slice_loading=False,slice_level=-1,slice_preview=False,slice_target_level=-1,slice_error='')

    def close_slab_slice(self,*_,**__):
        self.cancel_slab_read()
        if self._slice_timer:self._slice_timer.cancel()
        self._slice_timer=None
        self._detail_cache.close()
        self.slice_window.Finalize()

    def schedule_slab_slice(self):
        if not hasattr(self,'slice_view') or self._slice_timer is not None:return
        try:loop=asyncio.get_running_loop()
        except RuntimeError:return
        # Latest geometry wins; never perform a second render inside the 3D render.
        self._slice_timer=loop.call_later(.08,self.update_slab_slice)

    def update_slab_slice(self):
        self._slice_timer=None
        try:
            if self.refresh_slab_slice():self.slice_view.update()
        except Exception as error:
            logging.getLogger(__name__).exception('Could not update centre-plane view')
            self.state.slice_error=f'Could not update centre-plane view: {error}'
        self.state.flush()

    def slice_plan(self):
        from .auto_detail import region_vertices
        planes=self._detail_frozen if self._detail_frozen is not None else self.detail_view_planes()
        centre,right,up=slab_frame(planes)
        normal=planes[-2,:3];mid=np.r_[normal,-normal@centre]
        bounds=np.asarray(self.crop_world_bounds(self.state.crop_bounds)).reshape(3,2)
        points=region_vertices(np.vstack([planes[:4],mid,-mid]),bounds)
        base=float(min(self.render_source.spacing))
        if not len(points):return None
        projected=(points-centre) @ np.array([right,up]).T
        low=projected.min(axis=0);high=projected.max(axis=0)
        if np.any(high-low<base*1e-6):return None
        native_shape=np.maximum(2,np.ceil((high-low)/base).astype(int)+1)
        self._slice_geometry=(low,native_shape,base)
        self.fit_slab_slice_camera()
        camera=self.slice_renderer.GetActiveCamera()
        width,height=np.maximum(1,self.slice_window.GetSize())
        pitch=2*camera.GetParallelScale()/height
        view_centre=np.asarray(camera.GetFocalPoint())[:2]
        view_half=np.array([width,height])*pitch/2
        visible_low=np.maximum(low,view_centre-view_half)
        visible_high=np.minimum(high,view_centre+view_half)
        # Sampling stays stable while panning, including near the image edges.
        pitch=max(pitch,float(max(width,height)*pitch/2046))
        level=plane_level(self.render_source,pitch)
        spacing=float(f"{max(float(min(self.render_source.geometry(self.render_source.images[level])[0])),pitch):.12g}")
        if np.any(visible_high<=visible_low):return None
        start=np.floor(visible_low/spacing).astype(int)
        shape=np.maximum(2,np.ceil(visible_high/spacing).astype(int)-start+1)
        plan=dict(centre=centre,right=right,up=up,bounds=bounds,low=start*spacing,spacing=spacing,
                  shape=tuple(map(int,shape)),level=level,context=self.state.sample_context)
        key=(id(self.render_source),self.state.sample_context,tuple(np.round(planes.ravel(),10)),
             tuple(start),tuple(shape),spacing,level,tuple(bounds.ravel()),float(self.state.volume_preview_mib))
        return key,plan

    def refresh_slab_slice(self,*_):
        # Synchronous native checks can still display the already resident array.
        try:loop=asyncio.get_running_loop()
        except RuntimeError:return self._refresh_loaded_slice()
        if not self.state.has_volume or self.state.volume_loading:
            self.cancel_slab_read();self.slice_actor.VisibilityOff();return True
        result=self.slice_plan()
        if result is None:
            self.cancel_slab_read();self._slice_desired=('empty',self.state.sample_context)
            self.slice_actor.VisibilityOff();return True
        key,plan=result
        self.state.slice_target_level=plan['level']
        self._slice_desired=key
        if self._slice_current is not None and self._slice_current[0]==key:
            if self.state.slice_preview or self._slice_key!=(key,self.colors.GetMTime()):
                self.show_plane(*self._slice_current)
                self.state.update(slice_level=plan['level'],slice_preview=False)
                return True
            return False
        if key==self._slice_failed:return False
        cached=self._slice_tiles.assemble(self.render_source,plan)
        if cached[1].all():
            if self._slice_cancel:self._slice_cancel.set()
            self._slice_pending=None
            self._slice_current=(key,plan,cached[0])
            self.show_plane(*self._slice_current)
            self._slice_preview=self._slice_preview_id=None
            self.state.update(slice_level=plan['level'],slice_preview=False,slice_loading=False,slice_error='')
            return True
        preview_changed=self.preview_slab_plane(key,plan,cached)
        if key!=self._slice_active and (self._slice_pending is None or self._slice_pending[0]!=key):
            if self._slice_cancel:self._slice_cancel.set()
            self._slice_pending=(key,plan,self.render_source)
            self.state.update(slice_loading=True,slice_error='')
            if self._slice_task is None or self._slice_task.done():self._slice_task=loop.create_task(self.load_slab_planes())
        return preview_changed

    async def load_slab_planes(self):
        while self._slice_pending is not None:
            # Keep resident previews responsive while pan/zoom input settles.
            await asyncio.sleep(.08)
            if self._slice_pending is None:break
            key,plan,source=self._slice_pending
            self._slice_pending=None
            self._slice_active=key
            self._slice_cancel=cancel=threading.Event()
            try:
                budget=max(1.,float(self.state.volume_preview_mib))*1024**2
                self._detail_cache.resize(min(256*1024**2,max(8*1024**2,budget)))
                if self._slice_preview is None or self._slice_preview[0]!=key:
                    coarse=coarse_plane_plan(source,plan)
                    if coarse['level']!=plan['level']:
                        values=await asyncio.to_thread(read_plane,source,coarse,self._detail_cache,cancel,budget)
                        if cancel.is_set() or key!=self._slice_desired or source is not self.render_source:continue
                        self._slice_preview=(key,coarse,values)
                        self.show_plane(key,coarse,values)
                        self.state.update(slice_level=coarse['level'],slice_preview=True)
                        self.slice_view.update();self.state.flush()
                values=await asyncio.to_thread(read_plane,source,plan,self._detail_cache,cancel,budget,tiles=self._slice_tiles)
                if cancel.is_set() or key!=self._slice_desired or source is not self.render_source:continue
                self._slice_current=(key,plan,values)
                self.show_plane(key,plan,values)
                self._slice_preview=self._slice_preview_id=None
                self.state.update(slice_level=plan['level'],slice_preview=False,slice_error='')
                self.slice_view.update()
            except ImportCancelled:pass
            except Exception as error:
                if key==self._slice_desired:
                    logging.getLogger(__name__).exception('Section load failed')
                    self._slice_failed=key
                    self.state.slice_error=f'Could not load section: {error}'
            finally:
                self._slice_active=None
                if self._slice_pending is None:self.state.slice_loading=False
                self.state.flush()

    def show_plane(self,key,plan,values):
        self._slice_values=np.ascontiguousarray(values)
        image=vtk.vtkImageData();image.SetDimensions(*plan['shape'],1)
        image.SetOrigin(*plan['low'],0);image.SetSpacing(plan['spacing'],plan['spacing'],1)
        image.GetPointData().SetScalars(numpy_to_vtk(self._slice_values.ravel(),deep=False))
        colors=vtk.vtkImageMapToColors();colors.SetLookupTable(self.colors);colors.SetOutputFormatToRGBA()
        colors.SetInputData(image);colors.Update()
        from vtk.util.numpy_support import vtk_to_numpy
        output=vtk.vtkImageData();output.DeepCopy(colors.GetOutput())
        rgba=vtk_to_numpy(output.GetPointData().GetScalars()).reshape(*values.shape,4)
        rgba[...,3][~np.isfinite(values)]=0;output.Modified()
        self.slice_actor.GetMapper().SetInputData(output)
        self.slice_actor.VisibilityOn()
        self._slice_key=(key,self.colors.GetMTime())
        self.slice_renderer.ResetCameraClippingRange()

    def _refresh_loaded_slice(self,*_):
        if not self.state.has_volume or self.state.volume_loading:
            self.slice_actor.VisibilityOff();self._slice_key=None
            self.slice_reslice.SetInputData(None)
            self._slice_values=None
            self._slice_geometry=None
            self._slice_zoom=None
            return True
        planes=self._detail_frozen if self._detail_frozen is not None else self.detail_view_planes()
        key=(id(self.volume),tuple(np.asarray(self.spacing).ravel()),tuple(self.origin),
             tuple(planes.ravel()),tuple(map(tuple,self.state.crop_bounds)),self.colors.GetMTime())
        if key==self._slice_key:
            self.fit_slab_slice_camera()
            return False
        centre,right,up=slab_frame(planes)
        from .auto_detail import region_vertices
        normal=planes[-2,:3]
        mid=np.r_[normal,-normal@centre]
        bounds=np.asarray(self.crop_world_bounds(self.state.crop_bounds)).reshape(3,2).copy()
        voxel_spacing=np.broadcast_to(self.spacing,3)
        bounds[:,0]=np.maximum(bounds[:,0],self.origin-voxel_spacing/2)
        bounds[:,1]=np.minimum(bounds[:,1],self.origin+(np.array(self.volume.shape[::-1])-.5)*voxel_spacing)
        points=(region_vertices(np.vstack([planes[:4],mid,-mid]),bounds)
                if np.all(bounds[:,0]<bounds[:,1]) else np.empty((0,3)))
        if not len(points):
            self._slice_key=key
            self.slice_actor.VisibilityOff()
            return True
        projected=(points-centre) @ np.array([right,up]).T
        low=projected.min(axis=0);high=projected.max(axis=0)
        span=np.maximum(high-low,1e-9)
        spacing=max(float(np.min(self.spacing)),float(max(span)/768))
        shape=np.maximum(2,np.ceil(span/spacing).astype(int)+1)
        matrix=vtk.vtkMatrix4x4()
        for i,vector in enumerate((right,up,np.cross(right,up),centre)):
            for j in range(3):matrix.SetElement(j,i,float(vector[j]))
        # Keep the full loaded array: display trimming may exclude genuine low intensities.
        image=vtk.vtkImageData()
        image.SetDimensions(*self.volume.shape[::-1])
        image.SetSpacing(*np.broadcast_to(self.spacing,3));image.SetOrigin(*self.origin)
        self._slice_values=np.ascontiguousarray(self.volume)
        image.GetPointData().SetScalars(numpy_to_vtk(self._slice_values.ravel(),deep=False))
        self.slice_reslice.SetInputData(image)
        self.slice_reslice.SetResliceAxes(matrix)
        self.slice_reslice.SetOutputOrigin(*low,0)
        self.slice_reslice.SetOutputSpacing(spacing,spacing,1)
        self.slice_reslice.SetOutputExtent(0,int(shape[0])-1,0,int(shape[1])-1,0,0)
        self.slice_reslice.Update()
        # Mask the oblique polygon to the manual crop as well as loaded coverage.
        output=self.slice_reslice.GetOutput()
        from vtk.util.numpy_support import vtk_to_numpy
        rgba=vtk_to_numpy(output.GetPointData().GetScalars()).reshape(int(shape[1]),int(shape[0]),4)
        x=low[0]+np.arange(shape[0])*spacing;y=low[1]+np.arange(shape[1])*spacing
        bounds=np.asarray(self.crop_world_bounds(self.state.crop_bounds)).reshape(3,2)
        for i in range(3):
            coordinate=centre[i]+right[i]*x[None,:]+up[i]*y[:,None]
            rgba[...,3][(coordinate<bounds[i,0]) | (coordinate>bounds[i,1])]=0
        output.Modified()
        self.slice_actor.GetMapper().SetInputConnection(self.slice_reslice.GetOutputPort())
        self.slice_actor.VisibilityOn()
        self._slice_geometry=(low,shape,spacing)
        self.fit_slab_slice_camera()
        self._slice_key=key
        return True
