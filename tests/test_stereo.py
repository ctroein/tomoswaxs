"""Anaglyph rendering, view controls and conservative stereo detail coverage."""
import unittest
import uuid
from unittest.mock import patch

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy
from trame.app import get_server

from sample_fixture import Demo
from tomoswaxs.volume.detail import region_vertices
from tomoswaxs.volume.viewing import array_source
from tomoswaxs.camera import stereo_projection


class StereoChecks(unittest.TestCase):
    def app(self):
        app=Demo(get_server('stereo-'+uuid.uuid4().hex,client_type='vue3'))
        self.addCleanup(app.window.Finalize)
        self.addCleanup(app.reset_auto_detail)
        z,y,x=np.indices((48,48,48))
        first=(x-18)**2+(y-23)**2+(z-15)**2<9**2
        second=(x-30)**2+(y-27)**2+(z-33)**2<7**2
        values=np.uint16(first*50000+second*30000)
        app.volume=values;app.spacing=np.full(3,.02);app.origin=np.full(3,-.47)
        app._empty_source=array_source(values,app.spacing,app.origin)
        app.sync_volume_controls()
        app.set_image_data();app.reset_camera();app.update_scene()
        app.window.SetSize(240,200)
        return app

    def pixels(self,app):
        app.window.Render()
        image=vtk.vtkWindowToImageFilter();image.SetInput(app.window);image.Update()
        return vtk_to_numpy(image.GetOutput().GetPointData().GetScalars()).copy()

    def test_queued_glasses_request_applies_all_fields_atomically(self):
        app=self.app()
        with patch.object(app.view,'update') as render:
            app.receive_stereo(dict(enabled=True,strength=3.5,swap=True))
            self.assertTrue(app.window.GetStereoRender())
            self.assertEqual(app.window.GetAnaglyphColorMask(),(3,4))
            self.assertEqual(app.state.stereo_strength,3.5)
            self.assertEqual(render.call_count,1)
            app.receive_stereo(dict(enabled=False,strength=1.2,swap=False))
            self.assertFalse(app.window.GetStereoRender())
            self.assertEqual(render.call_count,2)
            app.receive_stereo(dict(enabled=True,strength=float('nan'),swap=True))
            self.assertFalse(app.window.GetStereoRender())
            self.assertEqual(app.state.stereo_strength,1.2)
            self.assertEqual(render.call_count,2)

    def test_live_status_distinguishes_off_zero_reductions_and_empty_view(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        app.receive_stereo(dict(enabled=False,strength=2.,swap=False))
        self.assertIn('Glasses off',app.state.stereo_status)
        self.assertEqual(app.state.stereo_eye_angle,0)
        app.receive_stereo(dict(enabled=True,strength=0.,swap=False))
        self.assertIn('Strength is zero',app.state.stereo_status)
        app.receive_stereo(dict(enabled=True,strength=2.,swap=False))
        self.assertIn('Stereo active',app.state.stereo_status)
        self.assertEqual(app.state.stereo_eye_angle,camera.GetEyeAngle())
        with patch.object(app,'stereo_visible_depths',return_value=None):
            app.sync_stereo_camera()
            self.assertEqual(app.state.stereo_eye_angle,0)
            self.assertIn('No visible sample region found',app.state.stereo_status)
        camera.SetViewAngle(15.)
        with patch.object(app,'stereo_visible_depths',return_value=(camera.GetDistance()/100,camera.GetDistance()*10)):
            app.sync_stereo_camera()
            self.assertIn('Limited to 2%',app.state.stereo_status)
        camera.SetViewAngle(30.)
        with patch.object(app,'stereo_visible_depths',return_value=(camera.GetDistance(),camera.GetDistance()*1.1)):
            app.sync_stereo_camera()
            self.assertIn('Stereo active',app.state.stereo_status)
            self.assertAlmostEqual(app.state.stereo_eye_angle,2.)

    def test_anaglyph_channels_swap_and_zero_restores_mono_without_moving_sample(self):
        app=self.app()
        mono=self.pixels(app)
        pose=app.capture_view()
        app.state.update(stereo_enabled=True,stereo_strength=3.)
        app.update_stereo();normal=self.pixels(app)
        self.assertGreater(np.count_nonzero(normal!=mono),100)
        app.state.stereo_swap=True
        app.update_stereo();swapped=self.pixels(app)
        self.assertGreater(np.count_nonzero(normal[:,0]!=swapped[:,0]),20)
        # Both eye images are luminance; swapping exchanges their colour channels.
        np.testing.assert_array_equal(normal[:,0],swapped[:,1])
        np.testing.assert_array_equal(normal[:,1],swapped[:,0])
        self.assertEqual(app.capture_view(),pose)
        app.state.stereo_strength=0
        app.update_stereo();zero=self.pixels(app)
        np.testing.assert_array_equal(zero,mono)
        app.state.update(stereo_strength=3.,stereo_enabled=False)
        app.update_stereo()
        np.testing.assert_array_equal(self.pixels(app),mono)

    def test_strength_validation_and_stereo_detail_region_contains_mono(self):
        app=self.app()
        app.state.detail_depth=60
        mono=app.detail_view_planes()
        app.state.update(stereo_enabled=True,stereo_strength=2.)
        app.update_stereo()
        stereo=app.detail_view_planes()
        bounds=app.crop_world_bounds(app.state.crop_bounds)
        vertices=region_vertices(mono,bounds)
        self.assertTrue(np.all(vertices @ stereo[:,:3].T+stereo[:,3]>=-1e-8))
        self.pixels(app)
        camera=app._stereo_render_camera
        self.assertTrue(camera.GetStereo())
        for eye in (0,1):
            camera.SetLeftEye(eye)
            # GetCompositeProjectionTransformMatrix/GetFrustumPlanes explicitly
            # disable stereo for picking. Compose the actual rendering matrices.
            projection=camera.GetProjectionTransformMatrix(app.renderer.GetTiledAspectRatio(),-1,1)
            projection=np.array([[projection.GetElement(i,j) for j in range(4)] for i in range(4)])
            view=camera.GetViewTransformMatrix()
            view=np.array([[view.GetElement(i,j) for j in range(4)] for i in range(4)])
            clip_planes=np.array([[1,0,0,1],[-1,0,0,1],[0,1,0,1],[0,-1,0,1]])
            actual=clip_planes @ projection @ view @ app.sample_pose_matrix()
            actual/=np.linalg.norm(actual[:,:3],axis=1)[:,None]
            eye_vertices=region_vertices(np.vstack([actual,stereo[-2:]]),bounds)
            self.assertTrue(np.all(eye_vertices @ stereo[:,:3].T+stereo[:,3]>=-1e-8))
        before=app.renderer.GetActiveCamera().GetEyeAngle()
        app.state.stereo_strength=float('nan')
        app.update_stereo()
        self.assertEqual(app.renderer.GetActiveCamera().GetEyeAngle(),before)
        self.assertTrue(app.state.stereo_notice)

    def test_closeup_uses_visible_slab_instead_of_hidden_crop_corners(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        camera.SetPosition(0,0,.3);camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,1,0)
        camera.SetClippingRange(.001,10.)
        app.state.update(stereo_enabled=True,detail_depth=5.,detail_position=30.)
        direction=np.asarray(camera.GetDirectionOfProjection())
        corners=(app.camera_sample_points()-camera.GetPosition())@direction
        self.assertLess(corners.min(),0,'The old bounding-corner safeguard would disable stereo')
        app.update_stereo()
        near,far=app.stereo_visible_depths()
        self.assertGreater(near,.3)
        self.assertGreaterEqual(far,near)
        self.assertGreater(camera.GetEyeAngle(),1.)
        # The result depends on the physical selection, not the last rendered eye
        # or stale cached slab planes.
        angle=camera.GetEyeAngle()
        camera.SetLeftEye(0);app.sync_stereo_camera()
        self.assertAlmostEqual(camera.GetEyeAngle(),angle)
        camera.SetLeftEye(1);app.sync_stereo_camera()
        self.assertAlmostEqual(camera.GetEyeAngle(),angle)
        app.state.detail_position=-30.
        app.sync_stereo_camera()
        self.assertGreater(camera.GetEyeAngle(),0.)
        # Live slicing keeps crop-centre convergence. Moving the material
        # towards the camera can therefore require a smaller capped angle.
        self.assertLess(camera.GetEyeAngle(),angle)
        # Frozen depth bounds keep the same separation when their position draft changes.
        app._detail_frozen=app.depth_slab_planes(report_depth=False)
        app.sync_stereo_camera();angle=camera.GetEyeAngle()
        app.state.detail_position=30.;app.sync_stereo_camera()
        self.assertAlmostEqual(camera.GetEyeAngle(),angle)
        # A visible close-up remains an anaglyph image, not just a nonzero setting.
        app._detail_frozen=None;app.state.detail_position=30.
        app.refresh_slab(force=True)
        pixels=self.pixels(app)
        self.assertGreater(np.count_nonzero(pixels[:,0]!=pixels[:,1]),20)

    def test_both_depth_limits_cap_projected_disparity_in_both_projections(self):
        for parallel in (False,True):
            args=dict(strength=3.,convergence=2.,parallel=parallel,scale=1.,width=800,height=600,view_angle=5.)
            flat=stereo_projection(depths=(2.,2.),**args)
            self.assertAlmostEqual(flat['angle'],3.)
            self.assertFalse(flat['limited'])
            for depths in [(.2,2.),(2.,20.),(.2,20.)]:
                plan=stereo_projection(depths=depths,**args)
                self.assertTrue(plan['limited'])
                self.assertAlmostEqual(plan['disparity'],16.)
                self.assertGreater(plan['angle'],0.)
                self.assertLess(plan['angle'],3.)

    def test_nominal_angle_survives_zoom_until_limit_is_reached(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        camera.SetPosition(0,0,12);camera.SetFocalPoint(0,0,0);camera.SetViewAngle(30.)
        app.state.stereo_enabled=True
        with patch.object(app,'stereo_visible_depths',return_value=(11.9,12.1)):
            app.update_stereo()
            self.assertAlmostEqual(camera.GetEyeAngle(),2.)
            camera.Zoom(2);app.sync_stereo_camera()
            self.assertAlmostEqual(camera.GetEyeAngle(),2.)
            self.assertFalse(app._stereo_model['limited'])
        with patch.object(app,'stereo_visible_depths',return_value=(.1,100.)):
            app.sync_stereo_camera()
            self.assertTrue(app._stereo_model['limited'])
            self.assertAlmostEqual(app._stereo_model['disparity'],app.renderer.GetSize()[0]*.02)

    def test_convergence_follows_slab_without_changing_navigation_or_slice_thickness(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        camera.SetPosition(0,0,3);camera.SetFocalPoint(0,0,1);camera.SetViewUp(0,1,0)
        camera.SetViewAngle(30);camera.SetClippingRange(.001,10)
        app.renderer.RemoveVolume(app.sample);app.renderer.SetBackground(0,0,0)
        plane=vtk.vtkPlaneSource();plane.SetOrigin(-.35,-.3,0);plane.SetPoint1(.35,-.3,0);plane.SetPoint2(-.35,.3,0)
        mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(plane.GetOutputPort())
        actor=vtk.vtkActor();actor.SetMapper(mapper);actor.GetProperty().SetColor(1,1,1);actor.GetProperty().LightingOff();app.renderer.AddActor(actor)
        pose=app.capture_view();span=app.camera_view_span()
        app.receive_stereo(dict(enabled=True,strength=2.,swap=False))
        pixels=self.pixels(app)
        np.testing.assert_array_equal(pixels[:,0],pixels[:,1])
        self.assertAlmostEqual(camera.GetEyeAngle(),2.)
        self.assertIs(app.renderer.GetActiveCamera(),camera)
        self.assertEqual(app.capture_view(),pose)
        self.assertAlmostEqual(app.camera_view_span(),span)
        for position in (-30,30):
            app.state.update(detail_depth=5.,detail_position=position)
            app.refresh_slab(force=True)
            slab=app.slab_clip_planes().copy()
            self.pixels(app)
            convergence=app._stereo_model['convergence']
            expected=float((app.orbit_pivot()-camera.GetPosition())@np.asarray(camera.GetDirectionOfProjection()))
            self.assertAlmostEqual(convergence,expected)
            np.testing.assert_allclose(app.slab_clip_planes(),slab)
            self.assertAlmostEqual(camera.GetEyeAngle(),2.)
            self.assertAlmostEqual(app.camera_view_span(),span)
            self.assertEqual(camera.GetFocalPoint(),(0.,0.,1.))

    def test_repeated_stereo_orbits_preserve_navigation_camera(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        camera.OrthogonalizeViewUp()
        app.state.update(detail_depth=10.,detail_position=15.)
        app.receive_stereo(dict(enabled=True,strength=3.,swap=False))
        position=np.array(camera.GetPosition());focal=np.array(camera.GetFocalPoint());up=np.array(camera.GetViewUp())
        heading=app.camera_heading()
        for step in range(1,37):
            app.receive_camera_angle(app.wrap_angle(heading+step*10),True,app.state.sample_context)
            self.pixels(app)
            self.assertIs(app.renderer.GetActiveCamera(),camera)
        np.testing.assert_allclose(camera.GetPosition(),position,rtol=0,atol=1e-9)
        np.testing.assert_allclose(camera.GetFocalPoint(),focal,rtol=0,atol=1e-9)
        np.testing.assert_allclose(camera.GetViewUp(),up,rtol=0,atol=1e-9)

    def test_rendered_surface_disparity_obeys_the_screen_limit(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        app.renderer.RemoveVolume(app.sample);app.renderer.SetBackground(0,0,0)
        sphere=vtk.vtkSphereSource();sphere.SetCenter(0,0,.3);sphere.SetRadius(.01)
        sphere.SetThetaResolution(48);sphere.SetPhiResolution(48)
        mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(sphere.GetOutputPort())
        actor=vtk.vtkActor();actor.SetMapper(mapper);actor.GetProperty().SetColor(1,1,1);actor.GetProperty().LightingOff();app.renderer.AddActor(actor)
        app.window.SetSize(400,200)
        for parallel in (False,True):
            camera.SetParallelProjection(parallel);camera.SetPosition(0,0,.4);camera.SetFocalPoint(0,0,0)
            camera.SetViewUp(0,1,0);camera.SetViewAngle(105);camera.SetParallelScale(.5);camera.SetClippingRange(.001,10.)
            app.receive_stereo(dict(enabled=True,strength=5.,swap=False))
            pixels=self.pixels(app).reshape(200,400,3).astype(float)
            centres=[]
            for channel in (0,1):
                mass=pixels[:,:,channel].sum(axis=0)
                self.assertGreater(mass.sum(),0)
                centres.append(float((mass*np.arange(400)).sum()/mass.sum()))
            self.assertGreater(abs(centres[0]-centres[1]),.2)
            self.assertLessEqual(abs(centres[0]-centres[1]),8.5)
            self.assertGreater(camera.GetEyeAngle(),0.)
