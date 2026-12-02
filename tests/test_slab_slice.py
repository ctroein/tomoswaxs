"""The 2D section and slab use one plane in image coordinates."""
import unittest
import uuid

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy
from trame.app import get_server

from sample_fixture import Demo
from tomoswaxs.volume.slice import slab_frame
from tomoswaxs.projects import validate_view


class SlabSliceChecks(unittest.TestCase):
    def app(self):
        app=Demo(get_server('slice-'+uuid.uuid4().hex,client_type='vue3'))
        self.addCleanup(app.window.Finalize)
        self.addCleanup(app.close_slab_slice)
        self.addCleanup(app.reset_auto_detail)
        return app

    def test_position_thickness_orbit_freeze_and_persistence(self):
        app=self.app();context=app.state.sample_context
        app.receive_auto_detail(dict(enabled=True,depth=20,position=0),context)
        centre,right,up=slab_frame(app._detail_planes)
        np.testing.assert_allclose(centre,app.renderer.GetActiveCamera().GetFocalPoint(),atol=1e-10)
        app.receive_auto_detail(dict(enabled=True,depth=20,position=35),context)
        shifted,r,u=slab_frame(app._detail_planes)
        delta=shifted-centre
        self.assertGreater(np.linalg.norm(delta),0)
        self.assertAlmostEqual(delta@right,0);self.assertAlmostEqual(delta@up,0)
        app.receive_auto_detail(dict(enabled=True,depth=75,position=35),context)
        np.testing.assert_allclose(slab_frame(app._detail_planes)[0],shifted,atol=1e-10)
        app.receive_auto_detail(dict(enabled=True,depth=75,position=35,freeze=True),context)
        app.refresh_slab_slice()
        axes=np.array(app.centre_plane_frame()[:3])
        app.renderer.GetActiveCamera().Azimuth(50);app.detail_refresh();app.refresh_slab_slice()
        np.testing.assert_allclose(slab_frame(app._detail_planes)[0],shifted)
        np.testing.assert_allclose(np.array(app.centre_plane_frame()[:3]),axes)
        view=app.capture_view();validate_view(view)
        app.reset_auto_detail();app.restore_view(view);app.detail_refresh()
        self.assertEqual(app.state.detail_position,35)
        np.testing.assert_allclose(slab_frame(app._detail_frozen)[0],shifted)
        app.receive_auto_detail(dict(enabled=True,depth=75,position=35,freeze=False),context)
        self.assertFalse(np.allclose(slab_frame(app._detail_planes)[1],right))
        legacy=app.capture_view();del legacy['volume']['auto_detail']['position'];validate_view(legacy)
        app.restore_auto_detail(legacy['volume']['auto_detail'])
        self.assertEqual(app.state.detail_position,0)

    def test_oblique_interpolation_matches_analytic_ramp(self):
        app=self.app()
        z,y,x=np.indices(app.volume.shape,dtype=np.float32)
        app.volume=x+2*y+3*z
        app.colors.RemoveAllPoints();app.colors.AddRGBPoint(0,0,0,0);app.colors.AddRGBPoint(1000,1,1,1)
        app.receive_auto_detail(dict(enabled=True,depth=30,position=12),app.state.sample_context)
        app.refresh_slab_slice()
        output=app.slice_actor.GetMapper().GetInput()
        rgba=vtk_to_numpy(output.GetPointData().GetScalars()).reshape(output.GetDimensions()[1],output.GetDimensions()[0],4)
        j,i=np.array(rgba.shape[:2])//2
        centre,right,up,_bounds=app.centre_plane_frame()
        point=centre+right*(output.GetOrigin()[0]+i*output.GetSpacing()[0])+up*(output.GetOrigin()[1]+j*output.GetSpacing()[1])
        indices=(point-app.origin)/app.spacing
        expected=np.dot(indices,[1,2,3])
        self.assertEqual(rgba[j,i,3],255)
        self.assertAlmostEqual(float(app._slice_values[j,i]),expected,delta=.0001)
        self.assertAlmostEqual(float(rgba[j,i,0]),expected/1000*255,delta=1.1)
        self.assertLessEqual(max(output.GetDimensions()),514)
        app.state.has_volume=False;app.refresh_slab_slice()
        self.assertFalse(app.slice_actor.GetVisibility())

    def test_fit_zoom_limits_resize_and_new_pixel_counts(self):
        app=self.app();app.refresh_slab_slice()
        app._slice_geometry=(np.array([-2.,-1.]),np.array([400,200]),.01)
        app._slice_reference_half=np.array([2.,1.])
        app.slice_window.SetSize(1000,800);app.fit_slab_slice_camera()
        camera=app.slice_renderer.GetActiveCamera()
        self.assertAlmostEqual(camera.GetParallelScale(),1.6)
        np.testing.assert_allclose(camera.GetFocalPoint(),[0.,0.,0.],atol=1e-12)
        self.assertIsNone(app._slice_zoom)
        # Fit follows viewport shape: now height is the limiting dimension.
        app.slice_window.SetSize(1000,200);app.fit_slab_slice_camera()
        self.assertAlmostEqual(camera.GetParallelScale(),1.)
        app.slice_interactor.Initialize()
        app.slice_interactor.InvokeEvent(vtk.vtkCommand.MouseWheelForwardEvent)
        self.assertAlmostEqual(app._slice_zoom,1.2)
        for _ in range(30):app.slice_interactor.InvokeEvent(vtk.vtkCommand.MouseWheelForwardEvent)
        self.assertEqual(app._slice_zoom,4.)
        self.assertAlmostEqual(camera.GetParallelScale(),.25)
        # New section sampling and a resized panel retain four screen pixels per pixel.
        app._slice_geometry=(np.array([-1.,-2.]),np.array([600,500]),.005)
        app.slice_window.SetSize(900,600);app.fit_slab_slice_camera()
        self.assertEqual(app._slice_zoom,4.)
        self.assertAlmostEqual(camera.GetParallelScale(),.375)
        for _ in range(30):app.slice_interactor.InvokeEvent(vtk.vtkCommand.MouseWheelBackwardEvent)
        self.assertIsNone(app._slice_zoom)
        self.assertAlmostEqual(camera.GetParallelScale(),4/3)
        app._slice_geometry=(np.zeros(2),np.array([300,250]),.01)
        app.fit_slab_slice_camera()
        self.assertIsNone(app._slice_zoom)
        self.assertAlmostEqual(camera.GetParallelScale(),4/3)

    def test_resident_preview_coverage_does_not_change_framing(self):
        app=self.app();app.refresh_slab_slice()
        camera=app.slice_renderer.GetActiveCamera()
        framing=(camera.GetFocalPoint(),camera.GetParallelScale())
        # A small resident preview must occupy only its true physical coverage.
        app.volume=np.full((20,20,20),50000,dtype=np.uint16)
        app.origin=np.full(3,-.19);app.spacing=np.full(3,.02)
        app.refresh_slab_slice()
        self.assertTrue(app.slice_actor.GetVisibility())
        self.assertEqual((camera.GetFocalPoint(),camera.GetParallelScale()),framing)
        coverage=np.isfinite(app._slice_values).mean()
        self.assertGreater(coverage,0);self.assertLess(coverage,.1)

    def test_plane_framing_is_independent_of_3d_pan_zoom_and_viewport(self):
        app=self.app();app.slice_window.SetSize(640,480)
        key,before=app.slice_plan();camera=app.slice_renderer.GetActiveCamera()
        framing=(camera.GetFocalPoint(),camera.GetParallelScale())
        volume_camera=app.renderer.GetActiveCamera()
        for get,put in [(volume_camera.GetPosition,volume_camera.SetPosition),(volume_camera.GetFocalPoint,volume_camera.SetFocalPoint)]:
            put(*(np.asarray(get())+[100,20,-40]))
        volume_camera.Zoom(8);app.window.SetSize(200,1500)
        after_key,after=app.slice_plan()
        self.assertEqual(after_key,key)
        for field in ('centre','right','up','low','shape'):
            np.testing.assert_allclose(after[field],before[field],atol=1e-10)
        self.assertEqual((camera.GetFocalPoint(),camera.GetParallelScale()),framing)

    def test_new_crop_reframes_default_but_preserves_explicit_zoom_and_pan(self):
        app=self.app();app.slice_window.SetSize(200,160);app.slice_plan()
        camera=app.slice_renderer.GetActiveCamera();full_scale=camera.GetParallelScale()
        crop=[[30,130]]*3
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop);app.slice_plan()
        self.assertLess(camera.GetParallelScale(),full_scale)
        app._slice_zoom=4.;app._slice_pan[:]=[.1,-.1];app.slice_plan()
        framing=(camera.GetFocalPoint(),camera.GetParallelScale())
        crop=[[40,120],[30,130],[20,140]]
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop);app.slice_plan()
        self.assertEqual((camera.GetFocalPoint(),camera.GetParallelScale()),framing)

    def test_rotation_preserves_scale_and_crop_anchor_at_fit_and_zoomed(self):
        app=self.app();app.slice_plan()
        camera=app.slice_renderer.GetActiveCamera()
        for zoom in (None,4.):
            app._slice_zoom=zoom;app._slice_pan[:]=0 if zoom is None else [.12,-.17]
            app.slice_plan();framing=(camera.GetFocalPoint(),camera.GetParallelScale())
            for angle in (0,30,80,140,-100,-30):
                app.receive_camera_angle(angle,True,app.state.sample_context)
                _key,plan=app.slice_plan()
                self.assertEqual((camera.GetFocalPoint(),camera.GetParallelScale()),framing)
                bounds=plan['bounds'];crop_centre=bounds.mean(axis=1)
                # The crop centre's projection is always plane-coordinate (0,0).
                self.assertAlmostEqual((crop_centre-plan['centre'])@plan['right'],0.)
                self.assertAlmostEqual((crop_centre-plan['centre'])@plan['up'],0.)

    def test_drag_pan_direction_bounds_and_fit_reset(self):
        app=self.app();app.refresh_slab_slice()
        app._slice_geometry=(np.array([-2.,-1.]),np.array([400,200]),.01)
        app._slice_reference_half=np.array([2.,1.])
        app.slice_window.SetSize(800,400);app._slice_zoom=4.;app.fit_slab_slice_camera()
        camera=app.slice_renderer.GetActiveCamera();before=np.array(camera.GetFocalPoint())
        volume_camera=app.renderer.GetActiveCamera();position=volume_camera.GetPosition()
        app.slice_interactor.Initialize()
        app.slice_interactor.SetEventPosition(300,200)
        app.slice_interactor.InvokeEvent(vtk.vtkCommand.LeftButtonPressEvent)
        app.slice_interactor.SetEventPosition(400,240)
        app.slice_interactor.InvokeEvent(vtk.vtkCommand.MouseMoveEvent)
        # Dragging the image right/up moves the camera left/down.
        np.testing.assert_allclose(np.array(camera.GetFocalPoint())[:2]-before[:2],[-.25,-.1])
        app.slice_interactor.InvokeEvent(vtk.vtkCommand.LeftButtonReleaseEvent)
        self.assertFalse(app._slice_panning)
        app._slice_pan[:]=100.;app.fit_slab_slice_camera()
        np.testing.assert_allclose(app._slice_pan,app._slice_pan_limit)
        app._slice_zoom=None;app.fit_slab_slice_camera()
        np.testing.assert_allclose(app._slice_pan,0.)
        self.assertEqual(volume_camera.GetPosition(),position)

    def test_invalid_position_and_stale_context(self):
        app=self.app()
        app.receive_auto_detail(dict(enabled=True,depth=20,position=101),app.state.sample_context)
        self.assertIn('Slice position',app.state.render_error)
        app.receive_auto_detail(dict(enabled=True,depth=20,position=50),'stale')
        self.assertEqual(app.state.detail_position,0)
