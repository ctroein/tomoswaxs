"""Frozen VTK scenes with independent data selection and graphics resources."""
import math
from itertools import product

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk

from ..volume.detail import region_vertices, enclosing_crop
from ..volume.plane import plane_level, read_plane
from ..rendering import create_render_window
from ..volume.cache import DecodedChunkCache
from ..volume_shader import install_volume_ray_correction
from .images import png_resolution


def copy_camera(camera):
    result=vtk.vtkCamera();result.DeepCopy(camera);return result


def image_data(values,spacing,origin):
    image=vtk.vtkImageData();image.SetDimensions(*values.shape[::-1]);image.SetSpacing(*spacing);image.SetOrigin(*origin)
    image.GetPointData().SetScalars(numpy_to_vtk(values.ravel(),deep=False));return image


def clone_prop(prop):
    result=prop.NewInstance();result.ShallowCopy(prop)
    if isinstance(prop,vtk.vtkProp3D):
        matrix=vtk.vtkMatrix4x4();matrix.DeepCopy(prop.GetMatrix())
        result.SetOrigin(0,0,0);result.SetPosition(0,0,0);result.SetOrientation(0,0,0);result.SetScale(1,1,1);result.SetUserMatrix(matrix)
    if hasattr(prop,'GetProperty'):
        style=prop.GetProperty().NewInstance();style.DeepCopy(prop.GetProperty());result.SetProperty(style)
    if isinstance(prop,vtk.vtkVolume):
        mapper=vtk.vtkSmartVolumeMapper();original=prop.GetMapper()
        mapper.SetCropping(original.GetCropping());mapper.SetCroppingRegionFlags(original.GetCroppingRegionFlags())
        mapper.SetCroppingRegionPlanes(*original.GetCroppingRegionPlanes());mapper.SetBlendMode(original.GetBlendMode())
        for plane in original.GetClippingPlanes() or []:
            copy=vtk.vtkPlane();copy.SetNormal(plane.GetNormal());copy.SetOrigin(plane.GetOrigin());mapper.AddClippingPlane(copy)
        result.SetMapper(mapper);install_volume_ray_correction(result)
        colour=vtk.vtkColorTransferFunction();colour.DeepCopy(prop.GetProperty().GetRGBTransferFunction())
        opacity=vtk.vtkPiecewiseFunction();opacity.DeepCopy(prop.GetProperty().GetScalarOpacity())
        result.GetProperty().SetColor(colour);result.GetProperty().SetScalarOpacity(opacity)
    elif hasattr(prop,'GetMapper') and prop.GetMapper() is not None:
        original=prop.GetMapper();original.Update()
        mapper=original.NewInstance();mapper.ShallowCopy(original)
        data=original.GetInputDataObject(0,0)
        if data is not None:
            copied=data.NewInstance();copied.DeepCopy(data);mapper.SetInputDataObject(copied)
        result.SetMapper(mapper)
    if isinstance(prop,vtk.vtkCaptionActor2D):
        text=vtk.vtkTextProperty();text.ShallowCopy(prop.GetCaptionTextProperty());result.SetCaptionTextProperty(text)
        result.GetTextActor().SetTextScaleMode(prop.GetTextActor().GetTextScaleMode())
    return result


class SceneSnapshot:
    def __init__(self,app,panel):
        self.panel=panel;self.device=app.render_selection['device']
        self.source=app.render_source if app.state.has_volume else None
        self.budget=float(app.state.volume_preview_mib)
        self.contrast=(float(app.state.contrast_low),float(app.state.contrast_high))
        self.crop=tuple(map(tuple,app.state.crop_bounds))
        self.bounds=np.asarray(app.crop_world_bounds(self.crop)).reshape(3,2) if self.source else None
        renderer=app.renderer if panel=='volume' else app.slice_renderer
        self.camera=copy_camera(renderer.GetActiveCamera())
        self.background=renderer.GetBackground();self.fxaa=renderer.GetUseFXAA()
        self.props=[];self.volume=None;self.stereo=None;self.automatic=bool(app.state.detail_enabled or app.state.render_level=='auto')
        self._last_volume=None;self._last_plane=None
        self.level=app.state.render_level
        if panel=='volume':
            self.pose=app.sample_pose_matrix().copy()
            self.slab=app.slab_clip_planes(app.depth_slab_planes(report_depth=False) if app._detail_frozen is None else app._detail_frozen).copy() if self.source else None
            for prop in renderer.GetViewProps():
                if not prop.GetVisibility():continue
                cloned=clone_prop(prop);self.props.append(cloned)
                if prop is app.sample:self.volume=cloned
            if app.window.GetStereoRender() and app._stereo_model:
                self.stereo=(app.window.GetStereoType(),app.window.GetAnaglyphColorMask(),app.window.GetAnaglyphColorSaturation())
                direction=np.asarray(self.camera.GetDirectionOfProjection())
                self.camera.SetFocalPoint(*(np.asarray(self.camera.GetPosition())+direction*app._stereo_model['convergence']))
                near,far=self.camera.GetClippingRange();near=max(near,app._stereo_model['clip_near'])
                self.camera.SetClippingRange(near,max(far,near*1.000001))
        else:
            self.centre,self.right,self.up,self.bounds=(a.copy() for a in app.centre_plane_frame())
            self.lookup=vtk.vtkColorTransferFunction();self.lookup.DeepCopy(app.colors)

    def volume_plan(self,dimensions):
        if self.source is None or self.volume is None:return None
        w,h=dimensions;coefficients=[0.]*24;self.camera.GetFrustumPlanes(w/h,coefficients)
        sides=np.asarray(coefficients).reshape(6,4)[:4]
        if self.stereo:
            corners=np.array([(*p,1.) for p in product(*self.bounds)])@self.pose.T
            depths=(corners[:,:3]-self.camera.GetPosition())@np.asarray(self.camera.GetDirectionOfProjection())
            margin=math.tan(math.radians(self.camera.GetEyeAngle()/2))*max(abs(depths-self.camera.GetDistance()))
            sides[:,3]+=margin*np.linalg.norm(sides[:,:3],axis=1)
        planes=np.vstack([sides@self.pose,self.slab])
        crop=enclosing_crop(region_vertices(planes,self.bounds),self.source,self.crop)
        if crop is None:return None
        options=self.source.level_options(self.budget,crop)
        if not self.automatic:
            level=int(self.level) if str(self.level).isdigit() else 'auto'
        else:
            span=(2*self.camera.GetParallelScale() if self.camera.GetParallelProjection() else
                  2*self.camera.GetDistance()*math.tan(math.radians(self.camera.GetViewAngle()/2)))
            if self.camera.GetUseHorizontalViewAngle() and not self.camera.GetParallelProjection():span*=h/w
            fitting=[o for o in options if o['fits']]
            useful=[o for o in fitting if max(o['spacing'])<=span/h*1.5]
            level=useful[-1]['level'] if useful else fitting[0]['level'] if fitting else 'auto'
        return crop,level

    def plane_plan(self,dimensions):
        w,h=dimensions;pitch=2*self.camera.GetParallelScale()/h
        normal=np.cross(self.up,self.right);mid=np.r_[normal,-normal@self.centre]
        points=region_vertices(np.array([mid,-mid]),self.bounds)
        if not len(points):return None
        projected=(points-self.centre)@np.array([self.right,self.up]).T
        focus=np.asarray(self.camera.GetFocalPoint())[:2];half=np.array([w,h])*pitch/2
        low=np.maximum(projected.min(axis=0),focus-half);high=np.minimum(projected.max(axis=0),focus+half)
        if np.any(high<=low):return None
        level=plane_level(self.source,pitch)
        spacing=max(float(min(self.source.geometry(self.source.images[level])[0])),pitch)
        spacing=max(spacing,math.sqrt(float(np.prod(high-low))*4/(self.budget*1024**2)) * 1.01)
        shape=tuple(map(int,np.maximum(2,np.ceil((high-low)/spacing).astype(int)+1)))
        return dict(centre=self.centre,right=self.right,up=self.up,bounds=self.bounds,low=low,spacing=spacing,shape=shape,level=level)

    def render(self,dimensions,size,cancel):
        """All graphics allocation/rendering/destruction occurs on this worker."""
        cache=DecodedChunkCache();cache.resize(min(64,self.budget)*1024**2)
        window=None;observers=[]
        try:
            volume=None;plane=None;plan=None
            if self.panel=='volume':
                plan=self.volume_plan(dimensions)
                if plan:
                    crop,level=plan
                    if self._last_volume is not None and self._last_volume[0]==plan:volume=self._last_volume[1]
                    else:
                        volume=self.source.preview(self.budget,cancel,crop,level,cache=cache,contrast=self.contrast,refine=self.automatic)
                        self._last_volume=(plan,volume)
            else:
                plan=self.plane_plan(dimensions)
                if plan:
                    key=(*plan['shape'],*plan['low'],plan['spacing'],plan['level'])
                    if self._last_plane is not None and key==self._last_plane[0]:plane=self._last_plane[1]
                    else:
                        plane=read_plane(self.source,plan,cache,cancel,self.budget*1024**2);self._last_plane=(key,plane)
            if cancel.is_set():raise ValueError('Export closed.')
            renderer=vtk.vtkRenderer();renderer.SetActiveCamera(copy_camera(self.camera))
            renderer.SetBackground(1,1,1) if size.background=='white' else renderer.SetBackground(*self.background)
            renderer.SetUseDepthPeeling(True);renderer.SetUseDepthPeelingForVolumes(True)
            renderer.SetMaximumNumberOfPeels(100);renderer.SetOcclusionRatio(0);renderer.SetUseFXAA(self.fxaa)
            if self.panel=='volume':
                for original in self.props:
                    prop=clone_prop(original)
                    if original is self.volume:
                        if volume is None:continue
                        prop.GetMapper().SetInputData(image_data(volume.values,volume.spacing,volume.origin))
                        prop.GetMapper().SetAutoAdjustSampleDistances(False)
                        prop.GetMapper().SetSampleDistance(float(min(volume.spacing))/2)
                    if isinstance(prop,vtk.vtkCaptionActor2D):
                        text=prop.GetCaptionTextProperty();text.SetFontSize(round(size.font_pt*size.dpi/72 * dimensions[1]/size.pixels[1]))
                        if size.background=='white':
                            text.SetColor(.08,.1,.12);text.SetBackgroundColor(1,1,1);prop.GetProperty().SetColor(.35,.4,.45)
                    renderer.AddViewProp(prop)
            elif plane is not None:
                image=vtk.vtkImageData();image.SetDimensions(*plan['shape'],1);image.SetOrigin(*plan['low'],0);image.SetSpacing(plan['spacing'],plan['spacing'],1)
                image.GetPointData().SetScalars(numpy_to_vtk(plane.ravel(),deep=True))
                colors=vtk.vtkImageMapToColors();colors.SetLookupTable(self.lookup);colors.SetInputData(image);colors.SetOutputFormatToRGBA();colors.Update()
                rgba=vtk.vtkImageData();rgba.DeepCopy(colors.GetOutput())
                from vtk.util.numpy_support import vtk_to_numpy
                vtk_to_numpy(rgba.GetPointData().GetScalars()).reshape(*plane.shape,4)[...,3][~np.isfinite(plane)]=0
                actor=vtk.vtkImageActor();actor.SetInputData(rgba);renderer.AddActor(actor)
            window,_=create_render_window(self.device);window.SetOffScreenRendering(True)
            window.SetAlphaBitPlanes(1);window.SetMultiSamples(0);window.SetDPI(72);window.SetSize(*dimensions);window.AddRenderer(renderer)
            if self.stereo:
                kind,mask,saturation=self.stereo;window.SetStereoType(kind);window.SetAnaglyphColorMask(*mask);window.SetAnaglyphColorSaturation(saturation);window.SetStereoRender(True)
            renderer.ResetCameraClippingRange() if self.panel=='slice' else None
            errors=[]
            @vtk.calldata_type(vtk.VTK_STRING)
            def error(_obj,_event,message):errors.append(message or 'VTK rendering failed.')
            objects=[renderer,window,*[p.GetMapper() for p in renderer.GetViewProps() if hasattr(p,'GetMapper') and p.GetMapper() is not None]]
            observers=[(obj,obj.AddObserver(vtk.vtkCommand.ErrorEvent,error)) for obj in objects]
            window.Render();window.WaitForCompletion()
            if errors:raise RuntimeError('\n'.join(errors))
            capture=vtk.vtkWindowToImageFilter();capture.SetInput(window);capture.ReadFrontBufferOff();capture.SetInputBufferTypeToRGB();capture.ShouldRerenderOff();capture.Update()
            writer=vtk.vtkPNGWriter();writer.SetWriteToMemory(True);writer.SetInputConnection(capture.GetOutputPort());writer.Write()
            return png_resolution(bytes(writer.GetResult()),size.dpi)
        finally:
            for obj,tag in observers:obj.RemoveObserver(tag)
            if window is not None:
                renderer.ReleaseGraphicsResources(window)
                window.Finalize()
                window.RemoveRenderer(renderer)
            cache.close()
