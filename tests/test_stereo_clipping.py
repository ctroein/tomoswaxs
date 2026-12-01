"""Foreground clipping preserves stereo strength and navigation geometry."""
import unittest

import numpy as np

from tomoswaxs.camera import stereo_projection
from tomoswaxs.volume_viewing import array_source
import test_volume_shader as rendering_fixture


class StereoClippingChecks(unittest.TestCase):
    def test_clip_depth_solves_foreground_disparity_in_both_projections(self):
        for parallel in (False,True):
            spec=dict(parallel=parallel,scale=.15,width=400,height=300,view_angle=60)
            reduced=stereo_projection(5,.4,(.1,.7),**spec)
            clipped=stereo_projection(5,.4,(.1,.7),foreground='clip',**spec)
            self.assertLess(reduced['angle'],5)
            self.assertAlmostEqual(clipped['angle'],5)
            self.assertGreater(clipped['clip_near'],.1)
            z=clipped['clip_near'];baseline=clipped['baseline']
            disparity=(300/(2*.15)*baseline*(1-z/.4) if parallel else
                       300/(2*np.tan(np.deg2rad(30)))*baseline*(1/z-1/.4))
            self.assertAlmostEqual(disparity,8)
            self.assertEqual(reduced['clip_near'],0)
        weak=stereo_projection(.1,.4,(.1,.7),foreground='clip',parallel=True,scale=1,width=400,height=300,view_angle=60)
        self.assertEqual(weak['clip_near'],0)

    def test_rendered_clip_removes_near_volume_and_restores_it_when_switched_back(self):
        fixture=rendering_fixture.VolumeRayChecks();self.addCleanup(fixture.doCleanups)
        app=fixture.app()
        z,y,x=np.indices(app.volume.shape)*.01-.595
        app.volume=np.uint16((((x+.06)**2+y*y+(z-.26)**2<.025**2) |
                              ((x-.06)**2+y*y+(z+.23)**2<.025**2))*50000)
        app._empty_source=array_source(app.volume,app.spacing,app.origin)
        app.sync_volume_controls();app.set_image_data();app.update_scene()
        for parallel in (False,True):
            with self.subTest(parallel=parallel):
                camera=fixture.camera(app,parallel,.4)
                camera.SetViewAngle(60);camera.SetParallelScale(.15)
                app.receive_stereo(dict(enabled=True,strength=5.,swap=False,foreground='reduce'))
                reduced=fixture.picture(app)
                self.assertGreater(reduced[:,:175].sum(),1000)
                self.assertLess(camera.GetEyeAngle(),5)
                view=app.capture_view();pivot=app.orbit_pivot().copy()
                slab=app.slab_clip_planes().copy();plane=app.centre_plane_frame()
                clipping=camera.GetClippingRange()
                app.receive_stereo(dict(enabled=True,strength=5.,swap=False,foreground='clip'))
                clipped=fixture.picture(app)
                self.assertAlmostEqual(camera.GetEyeAngle(),5)
                self.assertLess(clipped[:,:175].sum(),reduced[:,:175].sum()*.01)
                self.assertGreater(clipped[:,200:].sum(),1000)
                self.assertGreater(app._stereo_render_camera.GetClippingRange()[0],clipping[0])
                self.assertEqual(camera.GetClippingRange(),clipping)
                self.assertEqual(app.capture_view(),view)
                np.testing.assert_allclose(app.orbit_pivot(),pivot,atol=1e-12)
                np.testing.assert_allclose(app.slab_clip_planes(),slab,atol=1e-12)
                for actual,expected in zip(app.centre_plane_frame(),plane):
                    np.testing.assert_allclose(actual,expected,atol=1e-12)
                app.receive_stereo(dict(enabled=True,strength=5.,swap=False,foreground='reduce'))
                np.testing.assert_allclose(fixture.picture(app),reduced,atol=1)
                app.receive_stereo(dict(enabled=False,strength=5.,swap=False,foreground='clip'))
                self.assertGreater(fixture.picture(app)[:,:175].sum(),1000)
                self.assertEqual(camera.GetClippingRange(),clipping)

    def test_invalid_mode_cannot_partially_apply_stereo_state(self):
        fixture=rendering_fixture.VolumeRayChecks();self.addCleanup(fixture.doCleanups)
        app=fixture.app()
        app.receive_stereo(dict(enabled=True,strength=4.,swap=True,foreground='invalid'))
        self.assertFalse(app.state.stereo_enabled)
        self.assertEqual(app.state.stereo_strength,2)
        self.assertFalse(app.state.stereo_swap)
        self.assertEqual(app.state.stereo_foreground,'reduce')
        self.assertIn('Choose',app.state.stereo_notice)
