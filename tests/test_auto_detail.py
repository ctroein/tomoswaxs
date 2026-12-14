"""Automatic regions, frozen sample geometry and asynchronous refinement."""
import asyncio
from copy import copy
import math
import time
import unittest
import uuid
import threading
from unittest.mock import patch

import numpy as np
from trame.app import get_server

from sample_fixture import Demo
from tomoswaxs.volume.detail import box_planes,region_vertices,region_centre,enclosing_crop
from tomoswaxs.projects import validate_view


class AutoDetailChecks(unittest.TestCase):
    def test_thin_frozen_slab_then_y_crop_keeps_pivot_inside_rendered_region(self):
        app=self.app();app.window.SetSize(240,160);app.zoom_camera(8)
        depth=(math.log2(.150/app.camera_view_span())+3)*100/6
        app.receive_auto_detail(dict(enabled=False,depth=depth,position=0,freeze=True),app.state.sample_context)
        frozen=app._detail_frozen.copy()
        crop=[[0,160],[0,71],[0,160]]
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop);app.refresh_slab(force=True)
        pivot=app.orbit_pivot()
        local=(np.linalg.inv(app.sample_pose_matrix())@np.r_[pivot,1])[:3]
        # The previous code retained a side cut from the old camera. This
        # reproduces a centre outside that cut even though the slab is nonempty.
        self.assertLess(np.min(frozen[:4,:3]@local+frozen[:4,3]),-.01)
        for angle in (app.camera_heading(),0,45,90,-90):
            app.receive_camera_angle(angle,True,app.state.sample_context)
            app.window.Render()
            np.testing.assert_allclose(app.orbit_pivot(),pivot,atol=1e-10)
            np.testing.assert_array_equal(app._detail_frozen,frozen)
            self.assertEqual(app.mapper.GetNumberOfClippingPlanes(),2)
            for i in range(2):
                plane=app.mapper.GetClippingPlanes().GetItemAsObject(i)
                self.assertGreaterEqual(np.dot(pivot-plane.GetOrigin(),plane.GetNormal()),-1e-9)
            bounds=np.asarray(app.crop_world_bounds(crop)).reshape(3,2)
            self.assertTrue(np.all(local>=bounds[:,0]) and np.all(local<=bounds[:,1]))

    def test_frozen_slab_loading_uses_current_frustum_after_pan(self):
        from tomoswaxs.volume.slice import slab_frame
        app=self.app();app.window.SetSize(240,160);app.zoom_camera(8)
        depth=(math.log2(.150/app.camera_view_span())+3)*100/6
        app.receive_auto_detail(dict(enabled=True,depth=depth,position=0,freeze=True),app.state.sample_context)
        frozen=app._detail_frozen.copy();centre,right,_up=slab_frame(frozen)
        shift=right*.9
        world_shift=app.sample_pose_matrix()[:3,:3]@shift
        camera=app.renderer.GetActiveCamera()
        camera.SetPosition(*(np.asarray(camera.GetPosition())+world_shift))
        camera.SetFocalPoint(*(np.asarray(camera.GetFocalPoint())+world_shift))
        app.detail_refresh()
        point=centre+shift
        self.assertLess(np.min(frozen[:4,:3]@point+frozen[:4,3]),-.01)
        planes=app.detail_region_planes()
        self.assertTrue(np.all(planes[:,:3]@point+planes[:,3]>=-1e-9))
        self.assertIsNotNone(app._detail_plan)
        index=(point-app.render_source.origin)/app.render_source.spacing+.5
        for coordinate,(lo,hi) in zip(index,app._detail_plan['required']):
            self.assertLessEqual(lo,coordinate);self.assertLessEqual(coordinate,hi)
        np.testing.assert_array_equal(app._detail_frozen,frozen)
        np.testing.assert_array_equal(planes[-2:],frozen[-2:])

    def test_clipped_box_centroid_and_empty_selection(self):
        bounds=np.array([[0,1]]*3)
        np.testing.assert_allclose(region_centre(np.empty((0,4)),bounds),[.5]*3)
        # Remove a corner tetrahedron: volume 1/6 and centroid (1/4,1/4,1/4).
        np.testing.assert_allclose(region_centre(np.array([[1.,1.,1.,-1.]]),bounds),[.55]*3)
        self.assertIsNone(region_centre(np.array([[1.,0.,0.,-2.]]),bounds))
        # Centroid remains continuous as a clipping plane crosses cube vertices.
        centres=[region_centre(np.array([[1.,1.,1.,-v]]),bounds) for v in (1-1e-6,1,1+1e-6)]
        np.testing.assert_allclose(centres,[[.55]*3]*3,atol=1e-6)

    def test_automatic_replaces_both_legacy_automatic_modes(self):
        app=self.app()
        for spec in ({},dict(enabled=False,depth=25,position=20),dict(enabled=True,depth=25,position=20)):
            app.restore_auto_detail(spec,level='auto')
            self.assertTrue(app.state.detail_enabled)
            self.assertEqual(app.state.detail_depth,spec.get('depth',100))
        app.restore_auto_detail(dict(enabled=False,depth=25,position=20),level=2)
        self.assertFalse(app.state.detail_enabled)
        self.assertEqual(app.state.detail_position,20)
        app.refresh_level_options(app.state.crop_bounds)
        self.assertEqual(app.state.render_options[0]['label'],'Automatic')
        self.assertEqual([o['value'] for o in app.state.render_options if not o['value'].isdigit()],['auto'])

    def test_level_chooser_switches_loading_policy_and_preserves_slab(self):
        app=self.app()
        async def run():
            app.receive_auto_detail(dict(enabled=False,depth=25,position=20,freeze=True),app.state.sample_context)
            planes=app._detail_frozen.copy()
            for level,enabled in [('auto',True),(2,False),('auto',True)]:
                app.receive_volume_view(dict(crop=app.state.crop_bounds,level=level,limit=64,detail_enabled=enabled),app.state.sample_context)
                await self.settled(app)
                self.assertFalse(app.state.render_error)
                self.assertEqual(app.state.detail_enabled,enabled)
                self.assertEqual(app.state.render_level,str(level))
                self.assertEqual(app.state.detail_position,20)
                np.testing.assert_allclose(app._detail_frozen,planes)
                view=app.capture_view();validate_view(view)
                self.assertEqual(view['volume']['auto_detail']['enabled'],enabled)
        asyncio.run(run())

    def app(self):
        app=Demo(get_server('detail-'+uuid.uuid4().hex,client_type='vue3'))
        self.addCleanup(app.window.Finalize)
        self.addCleanup(app.reset_auto_detail)
        source=app.render_source
        for step in (2,4,8):
            image=copy(source.images[0]);image.data=source.data[::step,::step,::step]
            image.scale={axis:float(source.spacing[i]*step) for i,axis in enumerate('xyz')}
            source.images.append(image)
        app.loaded_volume=source.preview(2)
        app.volume=app.loaded_volume.values
        app.spacing=app.loaded_volume.spacing;app.origin=app.loaded_volume.origin
        app.set_image_data();app.update_scene()
        return app

    async def settled(self,app):
        until=time.monotonic()+6
        while time.monotonic()<until:
            await asyncio.sleep(.05)
            if app._detail_timer is None and not app.state.render_loading and not app._detail_busy:return
        self.fail('Automatic rendering did not settle: '+str(app.state.render_error))

    def test_convex_region_intersection_and_empty_view(self):
        bounds=np.array([[-1,1],[-2,2],[-3,3]])
        planes=box_planes([[-.5,.5],[-1,1],[-2,2]])
        points=region_vertices(planes,bounds)
        np.testing.assert_allclose(points.min(axis=0),[-.5,-1,-2])
        np.testing.assert_allclose(points.max(axis=0),[.5,1,2])
        self.assertEqual(len(region_vertices(box_planes([[4,5],[4,5],[4,5]]),bounds)),0)

    def test_full_depth_position_moves_section_without_clipping_crop(self):
        from itertools import product
        from tomoswaxs.volume.slice import slab_frame
        app=self.app();bounds=np.asarray(app.crop_world_bounds(app.state.crop_bounds)).reshape(3,2)
        corners=np.array(list(product(*bounds)));centres=[];required=[]
        for position in (-100,0,100):
            app.receive_auto_detail(dict(enabled=True,depth=100,position=position),app.state.sample_context)
            planes=app.slab_clip_planes()
            self.assertTrue(np.all(corners @ planes[-2:,:3].T+planes[-2:,3]>=-1e-10))
            centres.append(slab_frame(app._detail_planes)[0]);required.append(app._detail_plan['required'])
        self.assertFalse(np.allclose(centres[0],centres[-1]))
        self.assertEqual(required[0],required[1]);self.assertEqual(required[1],required[2])
        with patch.object(app,'queue_render_load'):
            app.receive_auto_detail(dict(enabled=False,depth=20,position=30),app.state.sample_context)
        np.testing.assert_array_equal(app.slab_clip_planes(),app._detail_planes[-2:])

    def test_position_endpoints_follow_crop_depth_with_off_centre_focus(self):
        from itertools import product
        from tomoswaxs.volume.slice import slab_frame
        app=self.app();camera=app.renderer.GetActiveCamera()
        crop=[[10,50],[20,100],[30,120]]
        app.publish_crop(dict(crop=crop,level='auto'));app.set_crop_planes(crop)
        focal=np.asarray(camera.GetFocalPoint());direction=np.asarray(camera.GetDirectionOfProjection())
        bounds=np.asarray(app.crop_world_bounds(crop)).reshape(3,2)
        corners=np.array([(*p,1.) for p in product(*bounds)]) @ app.sample_pose_matrix().T
        depths=(corners[:,:3]-focal)@direction
        for position,expected in [(-100,depths.min()),(0,(depths.min()+depths.max())/2),(100,depths.max())]:
            app.state.detail_position=position
            centre,_,_=slab_frame(app.detail_view_planes())
            self.assertAlmostEqual((centre-focal)@direction,expected)
        np.testing.assert_allclose(camera.GetFocalPoint(),focal)

    def test_zoom_depth_freeze_and_orbit_preserve_manual_crop_and_focus(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        manual=[p[:] for p in app.state.crop_bounds];focus=camera.GetFocalPoint()
        app.receive_auto_detail(dict(enabled=True,depth=50),app.state.sample_context)
        wide=app._detail_plan['crop']
        camera.Zoom(4);app.detail_refresh()
        close=app._detail_plan['crop']
        self.assertLess(np.prod(np.diff(close,axis=1)),np.prod(np.diff(wide,axis=1)))
        app.receive_auto_detail(dict(enabled=True,depth=15),app.state.sample_context)
        thin=app._detail_plan['crop']
        self.assertLess(np.prod(np.diff(thin,axis=1)),np.prod(np.diff(close,axis=1)))
        app.receive_auto_detail(dict(enabled=True,depth=15,freeze=True),app.state.sample_context)
        frozen=app._detail_frozen.copy()
        app.receive_camera_angle(80);app.detail_refresh()
        np.testing.assert_allclose(app._detail_planes,frozen)
        np.testing.assert_array_equal(app.detail_region_planes()[-2:],frozen[-2:])
        self.assertEqual(app.state.crop_bounds,manual)
        np.testing.assert_allclose(camera.GetFocalPoint(),focus,atol=1e-10)
        view=app.capture_view();validate_view(view)
        self.assertEqual(view['volume']['auto_detail']['frozen_planes'],frozen.tolist())
        app.reset_auto_detail();app.restore_view(view);app.detail_refresh()
        np.testing.assert_allclose(app._detail_frozen,frozen)
        app.receive_auto_detail(dict(enabled=True,depth=15,freeze=False),app.state.sample_context)
        self.assertFalse(app.state.detail_frozen)
        self.assertFalse(np.allclose(app._detail_planes,frozen))
        # Empty views stay empty and can be navigated back into the sample.
        position=np.asarray(camera.GetPosition());focal=np.asarray(camera.GetFocalPoint())
        camera.SetPosition(*(position+[100,0,0]));camera.SetFocalPoint(*(focal+[100,0,0]))
        app.detail_refresh()
        self.assertIsNone(app._detail_plan)
        self.assertEqual(app.state.detail_notice,'No sample in view')
        camera.SetPosition(*position);camera.SetFocalPoint(*focal);app.detail_refresh()
        self.assertIsNotNone(app._detail_plan)

    def test_single_level_budget_fallback_can_refine_again(self):
        app=self.app();del app.render_source.images[1:]
        app.install_detail_volume(app.render_source.preview(2),render=False)
        app.state.volume_preview_mib=2
        async def run():
            app.receive_auto_detail(dict(enabled=True,depth=100),app.state.sample_context)
            await self.settled(app)
            self.assertGreater(app.loaded_volume.stride,1)
            app.renderer.GetActiveCamera().Zoom(8)
            app.receive_auto_detail(dict(enabled=True,depth=20),app.state.sample_context)
            await self.settled(app)
            self.assertEqual(app.loaded_volume.stride,1)
            self.assertFalse(app.state.render_error)
        asyncio.run(run())

    def test_refinement_fallback_disable_and_colour_mapping(self):
        app=self.app()
        async def run():
            app.state.volume_preview_mib=2
            camera=app.renderer.GetActiveCamera();camera.Zoom(6)
            before=app.capture_view();signal=app.signal
            app.receive_auto_detail(dict(enabled=True,depth=30),app.state.sample_context)
            await self.settled(app)
            self.assertFalse(app.state.render_error)
            self.assertIsNotNone(app._detail_overview)
            self.assertLess(app.loaded_volume.level,2)
            self.assertLessEqual(app.volume.nbytes,2*1024**2)
            self.assertEqual(app.capture_view()['camera'],before['camera'])
            for key in ('contrast_low','contrast_high','stage_x_um','stage_y_um','angle'):
                self.assertEqual(app.capture_view()[key],before[key])
            self.assertIs(app.signal,signal)
            camera.Azimuth(90);app.detail_refresh()
            await self.settled(app)
            self.assertTrue(app.detail_sufficient(app.loaded_volume,app._detail_plan))
            camera.Zoom(.05);app.detail_refresh()
            await self.settled(app)
            self.assertGreaterEqual(app.loaded_volume.level,1)
            app.receive_auto_detail(dict(enabled=False,depth=30),app.state.sample_context)
            await self.settled(app)
            self.assertEqual(app.mapper.GetNumberOfClippingPlanes(),2)
            self.assertEqual(app.state.detail_depth,30)
            self.assertEqual(app.loaded_volume.crop,tuple(map(tuple,app.state.crop_bounds)))
        asyncio.run(run())

    def test_fixed_level_depth_freeze_orbit_and_saved_view(self):
        from tomoswaxs.volume.slice import slab_frame
        app=self.app();app.state.render_level='2'
        app._render_spec=dict(crop=tuple(map(tuple,app.state.crop_bounds)),level=2)
        loaded=app.render_source.preview(8,level=2)
        app.install_detail_volume(loaded,render=False)
        with patch.object(app,'queue_render_load') as load:
            app.receive_auto_detail(dict(enabled=False,depth=10,position=25),app.state.sample_context)
            plane=app._detail_planes.copy();centre=slab_frame(plane)[0]
            self.assertEqual(app.mapper.GetNumberOfClippingPlanes(),2)
            self.assertIsNone(app._detail_plan)
            self.assertIs(app.loaded_volume,loaded)
            app.receive_auto_detail(dict(enabled=False,depth=10,position=-25),app.state.sample_context)
            self.assertFalse(np.allclose(slab_frame(app._detail_planes)[0],centre))
            app.receive_auto_detail(dict(enabled=False,depth=10,position=-25,freeze=True),app.state.sample_context)
            frozen=app._detail_frozen.copy()
            app.renderer.GetActiveCamera().Azimuth(40);app.detail_refresh()
            np.testing.assert_allclose(app._detail_planes,frozen)
            view=app.capture_view();validate_view(view)
            self.assertEqual(view['volume']['level'],2)
            self.assertFalse(view['volume']['auto_detail']['enabled'])
            app.reset_auto_detail();app.restore_view(view);app.detail_refresh()
            self.assertEqual(app.state.detail_position,-25)
            np.testing.assert_allclose(app._detail_planes,frozen)
            app.receive_auto_detail(dict(enabled=False,depth=10,position=-25,freeze=False),app.state.sample_context)
            self.assertFalse(np.allclose(app._detail_planes,frozen))
            self.assertEqual(app.state.render_level,'2')
            load.assert_not_called()

    def test_leaving_auto_detail_preserves_frozen_slab(self):
        app=self.app()
        async def run():
            app.receive_auto_detail(dict(enabled=True,depth=20,position=15,freeze=True),app.state.sample_context)
            frozen=app._detail_frozen.copy()
            app.receive_volume_view(dict(crop=app.state.crop_bounds,level=2,limit=64),app.state.sample_context)
            await self.settled(app)
            self.assertFalse(app.state.detail_enabled)
            self.assertIsNone(app._detail_plan)
            np.testing.assert_allclose(app._detail_planes,frozen)
            self.assertTrue(app.state.detail_frozen)
        asyncio.run(run())

    def test_progressive_levels_and_small_orbits_reuse_detail(self):
        app=self.app()
        app.install_detail_volume(app.render_source.preview(2,level=3),render=False)
        app.state.volume_preview_mib=8
        camera=app.renderer.GetActiveCamera();camera.Zoom(10)
        installed=[]
        install=app.install_detail_volume
        def record(volume,render=True):
            installed.append(volume.level)
            install(volume,render)
        app.install_detail_volume=record
        async def run():
            app.receive_auto_detail(dict(enabled=True,depth=15),app.state.sample_context)
            await self.settled(app)
            self.assertEqual(installed,[2,1,0])
            detail=app.loaded_volume
            for _ in range(8):
                camera.Azimuth(.25);app.detail_refresh()
                self.assertIs(app.loaded_volume,detail)
            await self.settled(app)
            self.assertIs(app.loaded_volume,detail,'Motion within prefetched coverage must not reload')
            self.assertTrue(app.detail_sufficient(detail,app._detail_plan))
            app.receive_auto_detail(dict(enabled=True,depth=15,freeze=True),app.state.sample_context)
            await self.settled(app)
            frozen=app._detail_frozen.copy()
            camera.Azimuth(90);app.detail_refresh()
            await self.settled(app)
            np.testing.assert_array_equal(app._detail_frozen,frozen)
            self.assertTrue(app.detail_sufficient(app.loaded_volume,app._detail_plan),
                            'Orbiting a frozen slab must load newly visible coverage')
        asyncio.run(run())

    def test_stale_refinement_cannot_install_after_sample_context_changes(self):
        app=self.app();started=threading.Event();release=threading.Event()
        original=app.render_source.preview
        def slow(*args,**kwargs):
            started.set();release.wait(3)
            return original(*args,**kwargs)
        app.render_source.preview=slow
        async def run():
            app.renderer.GetActiveCamera().Zoom(8)
            app.receive_auto_detail(dict(enabled=True,depth=15),app.state.sample_context)
            for _ in range(100):
                if started.is_set():break
                await asyncio.sleep(.01)
            self.assertTrue(started.is_set())
            old=app.loaded_volume
            app.state.sample_context='replacement'
            app.reset_auto_detail();app.cancel_render_load()
            release.set();await app._render_task
            self.assertIs(app.loaded_volume,old)
            self.assertFalse(app._detail_busy)
            self.assertEqual(app._detail_cache.nbytes,0)
        asyncio.run(run())

    def test_refinement_reuses_colour_mapping_without_recomputing_percentiles(self):
        app=self.app()
        async def run():
            app.renderer.GetActiveCamera().Zoom(8)
            with patch('tomoswaxs.volume.source.np.percentile',side_effect=AssertionError('Unexpected percentile')):
                app.receive_auto_detail(dict(enabled=True,depth=20),app.state.sample_context)
                await self.settled(app)
            self.assertFalse(app.state.render_error)
        asyncio.run(run())

    def test_late_coarse_result_does_not_replace_useful_finer_array(self):
        app=self.app();fine=app.loaded_volume
        fine.spacing=np.full(3,1e-10)
        coarse=copy(fine);coarse.spacing=fine.spacing*2
        app.state.detail_enabled=True
        app._detail_plan=dict(required=fine.crop,spacing=fine.spacing/2,budget=2)
        with patch.object(app,'install_detail_volume') as install:
            app.detail_loaded(coarse,('detail',))
            install.assert_not_called()

    def test_stale_controls_and_sample_change_discard_frozen_region(self):
        app=self.app()
        app.receive_auto_detail(dict(enabled=True,depth=20), 'old')
        self.assertFalse(app.state.detail_enabled)
        app.receive_auto_detail(dict(enabled=True,depth=20,freeze=True),app.state.sample_context)
        self.assertTrue(app.state.detail_frozen)
        app.sync_volume_controls()
        self.assertFalse(app.state.detail_enabled)
        self.assertIsNone(app._detail_frozen)
        self.assertEqual(app.mapper.GetNumberOfClippingPlanes(),0)
