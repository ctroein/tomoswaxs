"""The 2D section and slab use one plane in image coordinates."""
import unittest
import uuid

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy
from trame.app import get_server

from sample_fixture import Demo
from tomoswaxs.slab_slice import slab_frame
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
        axes=np.array([[app.slice_reslice.GetResliceAxes().GetElement(i,j) for j in range(4)] for i in range(4)])
        app.renderer.GetActiveCamera().Azimuth(50);app.detail_refresh();app.refresh_slab_slice()
        np.testing.assert_allclose(slab_frame(app._detail_planes)[0],shifted)
        np.testing.assert_allclose(np.array([[app.slice_reslice.GetResliceAxes().GetElement(i,j) for j in range(4)] for i in range(4)]),axes)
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
        reslice=app.slice_reslice;output=reslice.GetOutput()
        rgba=vtk_to_numpy(output.GetPointData().GetScalars()).reshape(output.GetDimensions()[1],output.GetDimensions()[0],4)
        j,i=np.array(rgba.shape[:2])//2
        axes=reslice.GetResliceAxes()
        matrix=np.array([[axes.GetElement(a,b) for b in range(4)] for a in range(4)])
        local=np.array([output.GetOrigin()[0]+i*output.GetSpacing()[0],output.GetOrigin()[1]+j*output.GetSpacing()[1],0,1])
        point=(matrix@local)[:3]
        indices=(point-app.origin)/app.spacing
        expected=np.dot(indices,[1,2,3])/1000*255
        self.assertEqual(rgba[j,i,3],255)
        self.assertAlmostEqual(float(rgba[j,i,0]),expected,delta=1.1)
        self.assertLessEqual(max(output.GetDimensions()),770)
        app.state.has_volume=False;app.refresh_slab_slice()
        self.assertFalse(app.slice_actor.GetVisibility())

    def test_fit_zoom_limits_resize_and_new_pixel_counts(self):
        app=self.app();app.refresh_slab_slice()
        app._slice_geometry=(np.array([-2.,-1.]),np.array([400,200]),.01)
        app.slice_window.SetSize(1000,800);app.fit_slab_slice_camera()
        camera=app.slice_renderer.GetActiveCamera()
        self.assertAlmostEqual(camera.GetParallelScale(),1.6)
        np.testing.assert_allclose(camera.GetFocalPoint(),[-.005,-.005,0.],atol=1e-12)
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
        self.assertAlmostEqual(camera.GetParallelScale(),1.25)
        app._slice_geometry=(np.zeros(2),np.array([300,250]),.01)
        app.fit_slab_slice_camera()
        self.assertIsNone(app._slice_zoom)
        self.assertAlmostEqual(camera.GetParallelScale(),1.25)

    def test_fit_uses_loaded_array_coverage_without_unloaded_padding(self):
        app=self.app()
        # The manual crop spans 160³, but only a small central array is resident.
        app.volume=np.full((20,20,20),50000,dtype=np.uint16)
        app.origin=np.full(3,-.19);app.spacing=np.full(3,.02)
        app.refresh_slab_slice()
        self.assertTrue(app.slice_actor.GetVisibility())
        self.assertLess(max(app.slice_reslice.GetOutput().GetDimensions()),40)

    def test_drag_pan_direction_bounds_and_fit_reset(self):
        app=self.app();app.refresh_slab_slice()
        app._slice_geometry=(np.array([-2.,-1.]),np.array([400,200]),.01)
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
        np.testing.assert_allclose(app._slice_pan,[1.,.5])
        app._slice_zoom=None;app.fit_slab_slice_camera()
        np.testing.assert_allclose(app._slice_pan,0.)
        self.assertEqual(volume_camera.GetPosition(),position)

    def test_invalid_position_and_stale_context(self):
        app=self.app()
        app.receive_auto_detail(dict(enabled=True,depth=20,position=101),app.state.sample_context)
        self.assertIn('Depth centre',app.state.render_error)
        app.receive_auto_detail(dict(enabled=True,depth=20,position=50),'stale')
        self.assertEqual(app.state.detail_position,0)
