"""GPU stereo depth, clipped rays and mixed volume/beam transparency."""
import unittest
import uuid

import numpy as np
import vtk
from trame.app import get_server
from vtk.util.numpy_support import numpy_to_vtk, vtk_to_numpy

from sample_fixture import Demo
from tomoswaxs.volume.viewing import array_source
from tomoswaxs.volume_shader import RAY_DIRECTION_MARKER, install_volume_ray_correction


class VolumeRayChecks(unittest.TestCase):
    def app(self):
        app=Demo(get_server('volume-rays-'+uuid.uuid4().hex,client_type='vue3'))
        self.addCleanup(app.window.Finalize)
        self.addCleanup(app.reset_auto_detail)
        z,y,x=np.indices((120,)*3)*.01-.595
        values=np.zeros(x.shape,dtype=np.uint16)
        for cx,cy,cz in [(-.23,0,.23),(.23,0,-.23)]:
            values[(x-cx)**2+(y-cy)**2+(z-cz)**2<.065**2]=50000
        app.volume=values;app.spacing=np.full(3,.01);app.origin=np.full(3,-.595)
        app._empty_source=array_source(values,app.spacing,app.origin)
        app.sync_volume_controls();app.set_image_data();app.update_scene()
        app.sample.GetProperty().ShadeOff()
        app.renderer.SetBackground(0,0,0);app.beam.VisibilityOff()
        app.window.SetSize(400,300)
        self.camera(app)
        return app

    def camera(self,app,parallel=False,distance=2.):
        camera=app.renderer.GetActiveCamera()
        camera.SetPosition(0,0,distance);camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,1,0)
        camera.SetParallelProjection(parallel);camera.SetViewAngle(30)
        camera.SetParallelScale(distance*np.tan(np.deg2rad(15)))
        camera.SetClippingRange(.001,10)
        return camera

    def picture(self,app,gpu=True):
        if gpu:app.mapper.SetRequestedRenderModeToGPU()
        else:app.mapper.SetRequestedRenderModeToRayCast()
        app.window.Render();app.window.WaitForCompletion()
        self.assertEqual(app.mapper.GetLastUsedRenderMode(),app.mapper.GPURenderMode if gpu else app.mapper.RayCastRenderMode)
        capture=vtk.vtkWindowToImageFilter();capture.SetInput(app.window)
        capture.ShouldRerenderOff();capture.Update()
        width,height=app.window.GetSize()
        return vtk_to_numpy(capture.GetOutput().GetPointData().GetScalars()).reshape(height,width,3).astype(float)

    def offsets(self,pixels):
        width=pixels.shape[1];result=[]
        for lo,hi in [(0,width//2),(width//2,width)]:
            mass=pixels[:,lo:hi,:].sum(axis=0)
            self.assertTrue(np.all(mass[:,:2].sum(axis=0)>100),'Both markers must be visible to both eyes')
            positions=np.arange(lo,hi)
            centres=[float((mass[:,i]*positions).sum()/mass[:,i].sum()) for i in (0,1)]
            result.append(centres[0]-centres[1])
        return np.array(result)

    def assert_depth_matches_cpu(self,app):
        gpu=self.picture(app);cpu=self.picture(app,gpu=False)
        offsets=self.offsets(gpu)
        self.assertGreater(offsets[0],.3);self.assertLess(offsets[1],-.3)
        np.testing.assert_allclose(offsets,self.offsets(cpu),atol=.25,rtol=0)
        return gpu

    def test_depth_and_eye_swap_match_cpu_in_both_projection_modes(self):
        app=self.app()
        for parallel in (False,True):
            with self.subTest(parallel=parallel):
                self.camera(app,parallel)
                app.receive_stereo(dict(enabled=True,strength=2.,swap=False))
                gpu=self.assert_depth_matches_cpu(app)
                app.receive_stereo(dict(enabled=True,strength=2.,swap=True))
                swapped=self.picture(app)
                np.testing.assert_allclose(gpu[:,:,0],swapped[:,:,1],atol=1)
                np.testing.assert_allclose(gpu[:,:,1],swapped[:,:,0],atol=1)

    def test_crop_rotation_and_frozen_oblique_slab_match_cpu(self):
        app=self.app()
        app.state.angle=20.;app.update_scene()
        crop=[[34,90],[45,75],[28,92]]
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop)
        camera=self.camera(app)
        # Freeze a thin Y section, then view it from Z. Both depth markers
        # remain visible while the shader applies cropping and clipping.
        camera.SetPosition(0,2,0);camera.SetViewUp(0,0,1)
        app.state.detail_depth=5.
        app._detail_frozen=app.detail_view_planes()
        self.camera(app);app.refresh_slab(force=True)
        app.receive_stereo(dict(enabled=True,strength=2.,swap=False))
        self.assert_depth_matches_cpu(app)

    def test_inside_volume_closeup_and_depth_clipping_match_cpu(self):
        app=self.app()
        for parallel in (False,True):
            with self.subTest(parallel=parallel):
                camera=self.camera(app,parallel,.4)
                camera.SetViewAngle(120);camera.SetParallelScale(.7)
                # The camera is inside the volume box, but in front of this
                # slab. This exercises near-plane entry and clipped ray starts.
                app.state.detail_depth=5.
                app._detail_frozen=app.detail_view_planes()
                app._detail_frozen[-2:]=[[0,0,1,.32],[0,0,-1,.32]]
                app.refresh_slab(force=True)
                app.receive_stereo(dict(enabled=True,strength=5.,swap=False))
                self.assert_depth_matches_cpu(app)

    def test_mono_rendering_agrees_with_native_rays(self):
        app=self.app()
        app.receive_stereo(dict(enabled=False,strength=2.,swap=False))
        for parallel in (False,True):
            self.camera(app,parallel)
            corrected=self.picture(app)
            app.sample.GetShaderProperty().ClearFragmentShaderReplacement(RAY_DIRECTION_MARKER,True)
            native=self.picture(app)
            self.assertGreater(np.count_nonzero(corrected.max(axis=2)>100),500)
            self.assertLess(np.abs(corrected-native).mean(),.25)
            install_volume_ray_correction(app.sample)

    def test_empty_padding_does_not_collapse_closeup_separation(self):
        app=self.app()
        for parallel in (False,True):
            with self.subTest(parallel=parallel):
                camera=self.camera(app,parallel,.4)
                camera.SetViewAngle(120);camera.SetParallelScale(.7)
                app.receive_stereo(dict(enabled=True,strength=2.,swap=False))
                near,far=app.stereo_visible_depths()
                self.assertGreater(near,.08)  # Proxy box surrounds the camera.
                self.assertGreater(camera.GetEyeAngle(),.3)
                before=(near,far,camera.GetEyeAngle())
                self.assert_depth_matches_cpu(app)
                # Grow only empty space, preserving physical material positions.
                app.volume=np.pad(app.volume,16)
                app.origin=app.origin-16*app.spacing
                app._empty_source=array_source(app.volume,app.spacing,app.origin)
                app.sync_volume_controls();app.set_image_data();app.update_scene()
                self.camera(app,parallel,.4).SetViewAngle(120)
                camera.SetParallelScale(.7)
                app.sync_stereo_camera()
                np.testing.assert_allclose((*app.stereo_visible_depths(),camera.GetEyeAngle()),before,atol=1e-8,rtol=0)
                self.assert_depth_matches_cpu(app)

    def test_opacity_changes_invalidate_material_cache_but_camera_motion_does_not(self):
        app=self.app();self.camera(app,distance=.4).SetViewAngle(120)
        app.receive_stereo(dict(enabled=True,strength=2.,swap=False))
        original=app._stereo_material
        app.renderer.GetActiveCamera().Azimuth(5);app.sync_stereo_camera()
        self.assertIs(app._stereo_material,original)
        app.update_scene();app.sync_stereo_camera()  # Identical opacity nodes rebuilt.
        self.assertIs(app._stereo_material,original)
        app.transfer.RemoveAllPoints();app.transfer.AddPoint(0,0);app.transfer.AddPoint(65535,0)
        self.assertIsNone(app.stereo_visible_depths())
        self.assertIsNot(app._stereo_material,original)
        app.sync_stereo_camera()
        self.assertEqual(app.state.stereo_eye_angle,0)
        app.transfer.AddPoint(50000,.1)
        self.assertIsNotNone(app.stereo_visible_depths())

    def test_stereo_volume_occludes_beam_and_transmits_it_when_transparent(self):
        app=self.app()
        image=vtk.vtkImageData();image.SetDimensions(16,16,16)
        image.SetSpacing(.1,.1,.1);image.SetOrigin(-.75,-.75,-.75)
        image.GetPointData().SetScalars(numpy_to_vtk(np.full(16**3,65535,dtype=np.uint16),deep=True))
        app.mapper.SetInputData(image)
        app.beam.SetPosition(0,0,2.25);app.beam.SetScale(.2,.2,1)
        camera=self.camera(app,True)
        camera.SetPosition(0,0,-8);camera.SetParallelScale(1)
        app.renderer.ResetCameraClippingRange(app.scene_bounds())
        app.receive_stereo(dict(enabled=True,strength=2.,swap=False))
        def picture(alpha,visible):
            app.transfer.RemoveAllPoints();app.transfer.AddPoint(0,alpha);app.transfer.AddPoint(65535,alpha)
            app.beam.SetVisibility(visible)
            return self.picture(app)
        opaque_without=picture(1,False);opaque_with=picture(1,True)
        np.testing.assert_allclose(opaque_with,opaque_without,atol=1)
        transparent_without=picture(.002,False);transparent_with=picture(.002,True)
        self.assertGreater(np.abs(transparent_with-transparent_without).max(),10)
        self.assertTrue(app.renderer.GetLastRenderingUsedDepthPeeling())
