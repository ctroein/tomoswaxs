"""Native zoom follows the selected centre and stays within physical limits."""
import unittest
import uuid

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy
from trame.app import get_server

from sample_fixture import Demo


class CameraZoomChecks(unittest.TestCase):
    def app(self):
        app=Demo(get_server('zoom-'+uuid.uuid4().hex,client_type='vue3'))
        app.window.SetSize(240,160)
        self.addCleanup(app.window.Finalize)
        self.addCleanup(app.close_slab_slice)
        return app

    def screen(self,app):
        app.renderer.SetWorldPoint(*app.orbit_pivot(),1.)
        app.renderer.WorldToDisplay()
        return np.array(app.renderer.GetDisplayPoint()[:2])

    def crop(self,app):
        crop=[[10,30],[120,150],[10,30]]
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop)

    def assert_bounded(self,app):
        minimum,maximum,distance=app.zoom_limits()
        _pivot,_direction,depth,span=app.zoom_target_geometry()
        self.assertGreaterEqual(depth,distance*(1-1e-8))
        self.assertGreaterEqual(span,minimum*(1-1e-8))
        self.assertLessEqual(span,maximum*(1+1e-8))
        self.assertGreaterEqual(app.renderer.GetActiveCamera().GetDistance(),distance*(1-1e-8))

    def visible_pixels(self,app):
        app.window.Render()
        grab=vtk.vtkWindowToImageFilter();grab.SetInput(app.window)
        grab.SetInputBufferTypeToRGB();grab.ReadFrontBufferOff();grab.Update()
        rgb=vtk_to_numpy(grab.GetOutput().GetPointData().GetScalars())
        return np.count_nonzero(np.linalg.norm(rgb-np.array(app.renderer.GetBackground())*255,axis=1)>12)

    def test_repeated_native_wheel_zoom_after_crop_stays_visible_and_stops(self):
        app=self.app();app.volume[:]=50000;app.set_image_data();self.crop(app)
        camera=app.renderer.GetActiveCamera()
        self.assertFalse(np.allclose(camera.GetFocalPoint(),app.orbit_pivot()))
        screen=self.screen(app);direction=camera.GetDirectionOfProjection()
        before=self.visible_pixels(app)
        self.assertGreater(before,0)
        app.interactor.SetEventInformation(120,80,0,0)
        for _ in range(80):app.interactor.MouseWheelForwardEvent()
        self.assert_bounded(app)
        np.testing.assert_allclose(self.screen(app),screen,atol=1e-7)
        np.testing.assert_allclose(camera.GetDirectionOfProjection(),direction,atol=1e-12)
        self.assertGreater(self.visible_pixels(app),before)
        stopped=(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewAngle())
        for _ in range(10):app.interactor.MouseWheelForwardEvent()
        np.testing.assert_allclose(camera.GetPosition(),stopped[0],atol=1e-10)
        np.testing.assert_allclose(camera.GetFocalPoint(),stopped[1],atol=1e-10)
        self.assertAlmostEqual(camera.GetViewAngle(),stopped[2])
        for _ in range(100):app.interactor.MouseWheelBackwardEvent()
        self.assert_bounded(app)
        self.assertAlmostEqual(app.zoom_target_geometry()[-1],app.zoom_out_limit)
        np.testing.assert_allclose(self.screen(app),screen,atol=1e-7)

    def test_right_drag_and_ctrl_shift_drag_zoom_about_crop_centre(self):
        app=self.app();self.crop(app)
        for button,ctrl,shift in [('Right',0,0),('Left',1,1)]:
            with self.subTest(button=button,ctrl=ctrl,shift=shift):
                full=[[0,160]]*3
                app.publish_crop(dict(crop=full));app.set_crop_planes(full)
                app.reset_camera();self.crop(app)
                camera=app.renderer.GetActiveCamera();screen=self.screen(app)
                depth=app.zoom_target_geometry()[2];direction=camera.GetDirectionOfProjection()
                app.interactor.SetEventInformation(120,80,ctrl,shift)
                getattr(app.interactor,button+'ButtonPressEvent')()
                self.assertEqual(app.camera_style.GetState(),vtk.VTKIS_DOLLY)
                app.interactor.SetEventInformation(120,120,ctrl,shift);app.interactor.MouseMoveEvent()
                getattr(app.interactor,button+'ButtonReleaseEvent')()
                self.assertLess(app.zoom_target_geometry()[2],depth)
                np.testing.assert_allclose(self.screen(app),screen,atol=1e-7)
                np.testing.assert_allclose(camera.GetDirectionOfProjection(),direction,atol=1e-12)
                self.assert_bounded(app)

    def test_parallel_zoom_and_live_depth_keep_derived_centre_on_screen(self):
        app=self.app();self.crop(app)
        for parallel,depth in [(True,100),(False,5)]:
            with self.subTest(parallel=parallel,depth=depth):
                app.reset_camera(parallel)
                app.receive_auto_detail(dict(enabled=False,depth=depth,position=40),app.state.sample_context)
                screen=self.screen(app)
                for _ in range(40):app.interactor.MouseWheelForwardEvent()
                self.assert_bounded(app)
                np.testing.assert_allclose(self.screen(app),screen,atol=1e-7)

    def test_minimum_magnification_uses_finest_source_voxels_and_allows_tiny_crop_fit(self):
        app=self.app()
        app.spacing=np.full(3,.16)  # A coarse resident array must not set the limit.
        self.assertAlmostEqual(app.zoom_limits()[0],160*.02/4)
        crop=[[79,80]]*3
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop)
        app.reset_camera();app.window.Render()
        # Even a single-voxel crop can fill the view at its initial framing.
        self.assertLess(app.zoom_target_geometry()[-1],.1)
        for _ in range(40):app.interactor.MouseWheelForwardEvent()
        self.assert_bounded(app)
        # A wide-angle camera reaches the distance floor before the pixel limit.
        camera=app.renderer.GetActiveCamera();camera.SetViewAngle(120)
        screen=self.screen(app)
        app.zoom_camera(1e6)
        self.assert_bounded(app)
        self.assertAlmostEqual(app.zoom_target_geometry()[2],app.zoom_limits()[2])
        self.assertLess(camera.GetViewAngle(),120)
        np.testing.assert_allclose(self.screen(app),screen,atol=1e-7)

    def test_changing_crop_and_depth_at_zoom_limit_does_not_move_camera(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        app.zoom_camera(1e6)
        before=(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewAngle())
        crop=[[50,70],[30,50],[90,110]]
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop)
        app.window.Render()
        self.assertEqual((camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewAngle()),before)
        app.receive_auto_detail(dict(enabled=False,depth=1,position=40),app.state.sample_context)
        app.window.Render()
        self.assertEqual((camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewAngle()),before)

    def test_render_guard_repairs_excessive_lens_zoom_and_collapsed_focal_distance(self):
        app=self.app();self.crop(app);camera=app.renderer.GetActiveCamera()
        camera.Zoom(1e6);app.window.Render();self.assert_bounded(app)
        # Reproduce the stale focal point of a camera that approached the old centre.
        camera.SetPosition(0,0,1e-10);camera.SetFocalPoint(0,0,0)
        app.window.Render();self.assert_bounded(app)
        self.assertTrue(np.isfinite(camera.GetPosition()).all())


if __name__=='__main__':unittest.main()
