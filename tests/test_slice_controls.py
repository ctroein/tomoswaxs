"""Physical thickness, stable live orbit and the effective-depth diagram."""
import unittest
import uuid
from unittest.mock import patch

import numpy as np
from trame.app import get_server

from sample_fixture import Demo
from tomoswaxs.volume.diagram import depth_diagram
from tomoswaxs.projects import validate_view


class SliceControlChecks(unittest.TestCase):
    def app(self):
        app=Demo(get_server('slice-controls-'+uuid.uuid4().hex,client_type='vue3'))
        self.addCleanup(app.window.Finalize);self.addCleanup(app.reset_auto_detail)
        app.window.SetSize(400,300)
        return app

    def set_slice(self,app,thickness=300,position=-60,freeze=False):
        app.receive_auto_detail(dict(enabled=False,depth=25,thickness_um=thickness,position=position,freeze=freeze),app.state.sample_context)
        self.assertFalse(app.state.render_error)

    def test_numeric_thickness_survives_zoom_lens_changes_and_persistence(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        for parallel in (False,True):
            app.reset_camera(parallel);self.set_slice(app)
            planes=app.depth_slab_planes(report_depth=False).copy()
            self.assertAlmostEqual(planes[-2,3]+planes[-1,3],.3)
            for factor in (2,.5,3):
                app.zoom_camera(factor);app.refresh_slab(force=True)
                self.assertEqual(app.state.detail_thickness_um,300)
                np.testing.assert_allclose(app.depth_slab_planes(report_depth=False),planes,atol=1e-12)
            camera.Zoom(2)
            np.testing.assert_allclose(app.depth_slab_planes(report_depth=False),planes,atol=1e-12)
            view=app.capture_view();validate_view(view)
            self.assertEqual(view['volume']['auto_detail']['thickness_um'],300)
            app.reset_auto_detail();app.restore_view(view)
            np.testing.assert_allclose(app.depth_slab_planes(report_depth=False),planes,atol=1e-12)
            self.assertEqual(app.state.detail_thickness_um,300)

    def test_live_slab_orbits_about_crop_centre_and_frozen_pivot_stays_fixed(self):
        app=self.app();self.set_slice(app)
        camera=app.renderer.GetActiveCamera();centre=app.visible_crop_centre()
        camera.OrthogonalizeViewUp()
        initial=np.array([camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp()])
        heading=app.camera_heading()
        with patch.object(app.view,'update'):
            for angle in range(10,361,10):
                app.receive_camera_angle(heading+angle,True,app.state.sample_context)
                np.testing.assert_allclose(app.orbit_pivot(),centre,atol=1e-12)
            np.testing.assert_allclose([camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp()],initial,atol=1e-10)
            self.set_slice(app,freeze=True)
            pivot=app.orbit_pivot().copy()
            self.assertGreater(np.linalg.norm(pivot-centre),.1)
            for angle in (30,80,170,-90):
                app.receive_camera_angle(angle,True,app.state.sample_context)
                np.testing.assert_allclose(app.orbit_pivot(),pivot,atol=1e-12)
            self.set_slice(app,freeze=False)
            np.testing.assert_allclose(app.orbit_pivot(),centre,atol=1e-12)

    def test_legacy_thickness_is_converted_using_restored_camera_once(self):
        app=self.app();camera=app.renderer.GetActiveCamera();camera.Zoom(3)
        view=app.capture_view()
        view['volume']['auto_detail']=dict(enabled=False,depth=20,position=0,position_reference='crop',frozen_planes=None)
        expected=max(app.thickness_limits_um()[0],app.camera_view_span()*2**(-3+6*.2)*1000)
        app.restore_view(view)
        self.assertAlmostEqual(app.state.detail_thickness_um,expected)
        app.zoom_camera(2)
        self.assertAlmostEqual(app.physical_slice_thickness_um(),expected)
        new=app.capture_view();validate_view(new);app.restore_view(new)
        self.assertAlmostEqual(app.state.detail_thickness_um,expected)
        for bad in (-1,float('nan'),float('inf')):
            new['volume']['auto_detail']['thickness_um']=bad
            with self.assertRaises(ValueError):validate_view(new)

    def test_diagram_shows_frozen_tilt_and_separate_stereo_near_plane(self):
        app=self.app();app.volume.fill(50000);app.set_image_data()
        camera=app.renderer.GetActiveCamera()
        camera.SetPosition(0,0,2);camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,1,0)
        camera.SetClippingRange(.001,10)
        self.set_slice(app,thickness=300,position=0,freeze=True)
        camera.Azimuth(40)
        app.receive_stereo(dict(enabled=True,strength=5,swap=False,foreground='clip'))
        before=app._detail_frozen.copy();pivot=app.orbit_pivot().copy()
        svg=depth_diagram(app)
        for item in ('depth-crop','depth-slab','depth-pivot','Frozen slice','Stereo near plane:','depth-cut-line'):
            self.assertIn(item,svg)
        self.assertNotIn('clipped',app.state.stereo_status.lower())
        app.zoom_camera(1.5)
        self.assertNotEqual(depth_diagram(app),svg)
        np.testing.assert_array_equal(app._detail_frozen,before)
        np.testing.assert_allclose(app.orbit_pivot(),pivot,atol=1e-12)
        app.receive_stereo(dict(enabled=False,strength=5,swap=False,foreground='clip'))
        self.assertNotIn('Stereo near plane:',depth_diagram(app))
