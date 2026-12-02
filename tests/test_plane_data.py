import asyncio
from copy import copy
import threading
import unittest
import uuid
from unittest.mock import patch

import dask.array as da
import numpy as np
from trame.app import get_server

from sample_fixture import Demo
from tomoswaxs.volume import plane as plane_data
from tomoswaxs.volume.viewing import array_source
from tomoswaxs.volume.cache import DecodedChunkCache
from tomoswaxs.volume.plane import PlaneTiles,read_plane,plane_level,resident_plane
from tomoswaxs.volume.source import ImportCancelled


class PlaneChecks(unittest.TestCase):
    def test_tile_cache_is_bounded_and_rejects_late_old_context_results(self):
        tile=np.ones((64,64),dtype=np.float32);tiles=PlaneTiles(2*tile.nbytes)
        epoch=tiles.epoch
        for index in range(3):tiles.put(index,tile,epoch)
        self.assertIsNone(tiles.get(0));self.assertEqual(tiles.nbytes,2*tile.nbytes)
        tiles.clear();tiles.put('late',tile,epoch)
        self.assertEqual(tiles.nbytes,0)

    def test_partial_preview_preserves_fine_pixels_even_without_resident_coverage(self):
        app=self.app();key,plan=app.slice_plan()
        fine=np.full(plan['shape'][::-1],123.,dtype=np.float32)
        coverage=np.zeros(fine.shape,dtype=bool);coverage[:,:fine.shape[1]//2]=True
        with patch('tomoswaxs.volume.slice.resident_plane',return_value=(plan,np.full_like(fine,np.nan))):
            self.assertTrue(app.preview_slab_plane(key,plan,(fine,coverage)))
        np.testing.assert_array_equal(app._slice_values[coverage],fine[coverage])
        self.assertTrue(np.isnan(app._slice_values[~coverage]).all())
        self.assertTrue(app.state.slice_preview)

    def test_plane_tiles_retain_overlap_and_only_sample_new_tiles(self):
        z,y,x=np.indices((40,60,80),dtype=np.float32)
        source=array_source(x+2*y+3*z,.02,[-.8,-.6,-.4])
        plan=dict(level=0,context='sample',centre=np.zeros(3),right=np.array([.8,0,.6]),up=np.array([0,1,0]),
                  low=np.array([-.5,-.5]),spacing=.01,shape=(101,101),bounds=np.array([[-.81,.79],[-.61,.59],[-.41,.39]]))
        cache=DecodedChunkCache();cache.resize(8*1024**2);self.addCleanup(cache.close)
        tiles=PlaneTiles();cancel=threading.Event()
        first=read_plane(source,plan,cache,cancel,8*1024**2,tiles=tiles)
        np.testing.assert_allclose(first,read_plane(source,plan,cache,cancel,8*1024**2),atol=.0001)
        panned={**plan,'low':plan['low']+[.02,0]}
        # The same plane grid retains exact values under a two-pixel pan.
        with patch('tomoswaxs.volume.plane._sample_plane',side_effect=AssertionError('Unnecessary resampling')):
            second=read_plane(source,panned,cache,cancel,8*1024**2,tiles=tiles)
        np.testing.assert_array_equal(second[:,:-2],first[:,2:])
        panned={**plan,'low':plan['low']+[1.,0]}
        original=plane_data._sample_plane
        with patch('tomoswaxs.volume.plane._sample_plane',wraps=original) as sample:
            second=read_plane(source,panned,cache,cancel,8*1024**2,tiles=tiles)
            self.assertEqual(sample.call_count,4,'Only newly exposed tile columns are sampled')
        np.testing.assert_allclose(second,read_plane(source,panned,cache,cancel,8*1024**2),atol=.0001)
        self.assertFalse(tiles.assemble(source,{**plan,'context':'another sample'})[1].any())
        tiles.clear();self.assertFalse(tiles.assemble(source,plan)[1].any())

    def test_panning_inside_cached_tiles_keeps_final_image_without_a_read(self):
        app=self.app();app._slice_zoom=4.;app.slice_window.SetSize(200,160)
        async def run():
            app.refresh_slab_slice();await app._slice_task
            before=app._slice_values.copy()
            app._slice_pan[0]+=.04
            with patch('tomoswaxs.volume.slice.read_plane',side_effect=AssertionError('Unnecessary read')):
                app.refresh_slab_slice()
            self.assertFalse(app.state.slice_preview)
            self.assertFalse(app.state.slice_loading)
            self.assertEqual(app._slice_current[0],app._slice_desired)
            self.assertEqual(before.shape,app._slice_values.shape)
        asyncio.run(run())

    def test_resident_preview_is_the_requested_oblique_plane(self):
        z,y,x=np.indices((30,40,50),dtype=np.float32)
        values=x+2*y+3*z
        plan=dict(level=0,centre=np.array([14,1,25]),right=np.array([.8,0,.6]),up=np.array([0,1,0]),
                  low=np.array([-1.,-2.]),spacing=.05,shape=(41,51),bounds=np.array([[10,19.8],[-4,7.7],[20,31.6]]))
        preview,result=resident_plane(values,[.2,.3,.4],[10,-4,20],plan)
        yy,xx=np.indices(result.shape)
        points=plan['centre'][:,None,None]+plan['right'][:,None,None]*(plan['low'][0]+xx*preview['spacing'])+plan['up'][:,None,None]*(plan['low'][1]+yy*preview['spacing'])
        indices=(points-np.array([10,-4,20])[:,None,None])/np.array([.2,.3,.4])[:,None,None]
        np.testing.assert_allclose(result,indices[0]+2*indices[1]+3*indices[2],atol=.0001)
        plan['centre']=np.array([100.,100.,100.])
        self.assertTrue(np.isnan(resident_plane(values,[.2,.3,.4],[10,-4,20],plan)[1]).all())

    def test_oblique_interpolation_with_translated_anisotropic_voxels(self):
        z,y,x=np.indices((30,40,50),dtype=np.float32)
        source=array_source(x+2*y+3*z,[.2,.3,.4],[10,-4,20])
        cache=DecodedChunkCache();cache.resize(2*1024**2)
        plan=dict(level=0,centre=np.array([14,1,25]),right=np.array([.8,0,.6]),up=np.array([0,1,0]),
                  low=np.array([-1.,-2.]),spacing=.05,shape=(41,51),bounds=np.array([[10,19.8],[-4,7.7],[20,31.6]]))
        values=read_plane(source,plan,cache,threading.Event(),2*1024**2)
        yy,xx=np.indices(values.shape)
        points=plan['centre'][:,None,None]+plan['right'][:,None,None]*(plan['low'][0]+xx*.05)+plan['up'][:,None,None]*(plan['low'][1]+yy*.05)
        coordinates=(points-source.origin[:,None,None])/source.spacing[:,None,None]
        expected=coordinates[0]+2*coordinates[1]+3*coordinates[2]
        np.testing.assert_allclose(values,expected,rtol=1e-6)
        cancelled=threading.Event();cancelled.set()
        with self.assertRaises(ImportCancelled):read_plane(source,plan,cache,cancelled,1024**2)

    def test_sparse_single_scale_sampling_keeps_temporary_arrays_bounded(self):
        source=array_source(np.zeros((2,2,2),dtype=np.float32),1,np.full(3,-127.5))
        source.data=source.images[0].data=da.zeros((256,256,256),chunks=(32,32,32),dtype=np.float32)
        source.shape=source.data.shape
        cache=DecodedChunkCache();cache.resize(1024**2)
        plan=dict(level=0,centre=np.zeros(3),right=np.array([2**-.5,0,2**-.5]),up=np.array([0,1,0]),
                  low=np.array([-126.,-126.]),spacing=4.,shape=(64,64),bounds=np.array([[-128,128]]*3))
        sizes=[];original=cache.read
        def read(data,selection,*args,**kwargs):
            sizes.append(np.prod([s.stop-s.start for s in selection])*4)
            return original(data,selection,*args,**kwargs)
        with patch.object(cache,'read',side_effect=read):values=read_plane(source,plan,cache,threading.Event(),1024**2)
        self.assertGreater(len(sizes),1)
        self.assertLessEqual(max(sizes),1024**2)
        np.testing.assert_allclose(values[np.isfinite(values)],0)

    def app(self):
        app=Demo(get_server('independent-plane-'+uuid.uuid4().hex,client_type='vue3'))
        self.addCleanup(app.window.Finalize);self.addCleanup(app.close_slab_slice);self.addCleanup(app.reset_auto_detail)
        source=app.render_source
        for step in (2,4,8):
            image=copy(source.images[0]);image.data=source.data[::step,::step,::step]
            image.scale={axis:float(source.spacing[i]*step) for i,axis in enumerate('xyz')};source.images.append(image)
        return app

    def test_section_zoom_selects_level_without_replacing_3d_array(self):
        app=self.app();volume=app.render_source.preview(1,level=3)
        app.install_detail_volume(volume,render=False);before=app.volume
        app.slice_window.SetSize(80,60)
        async def run():
            app.refresh_slab_slice();active=app._slice_task
            app.refresh_slab_slice()
            self.assertIs(app._slice_task,active)
            self.assertFalse(app._slice_cancel and app._slice_cancel.is_set())
            await active
            coarse=app.state.slice_level;self.assertGreater(coarse,0)
            app._slice_zoom=4.;app.refresh_slab_slice();await app._slice_task
            self.assertEqual(app.state.slice_level,0)
            self.assertIs(app.volume,before);self.assertEqual(app.loaded_volume.level,3)
            self.assertFalse(app.state.slice_error)
        asyncio.run(run())

    def test_preview_precedes_fine_read_and_final_replaces_it(self):
        app=self.app();app.slice_window.SetSize(640,480)
        loaded=app.render_source.preview(1,level=3)
        app.install_detail_volume(loaded,render=False)
        started=threading.Event();release=threading.Event();original=read_plane
        def delayed(*args,**kwargs):
            started.set();release.wait(5);return original(*args,**kwargs)
        async def run():
            with patch('tomoswaxs.volume.slice.read_plane',side_effect=delayed):
                self.assertTrue(app.refresh_slab_slice())
                self.assertTrue(app.state.slice_preview);self.assertEqual(app.state.slice_level,3)
                camera=app.slice_renderer.GetActiveCamera();framing=(camera.GetFocalPoint(),camera.GetParallelScale())
                self.assertEqual(app.state.slice_target_level,0)
                self.assertTrue(app.slice_actor.GetVisibility())
                await asyncio.to_thread(started.wait,3)
                self.assertTrue(app.state.slice_preview)
                release.set();await app._slice_task
            self.assertFalse(app.state.slice_preview);self.assertEqual(app.state.slice_level,0)
            self.assertEqual((camera.GetFocalPoint(),camera.GetParallelScale()),framing)
            self.assertIs(app.loaded_volume,loaded)
        try:asyncio.run(run())
        finally:release.set()

    def test_partial_3d_preview_is_replaced_from_full_plane_without_reframing(self):
        app=self.app();app.slice_window.SetSize(640,480)
        loaded=app.render_source.preview(1,crop=((65,95),)*3,level=0)
        app.install_detail_volume(loaded,render=False)
        async def run():
            app.refresh_slab_slice()
            preview_coverage=np.isfinite(app._slice_values).mean()
            camera=app.slice_renderer.GetActiveCamera()
            framing=(camera.GetFocalPoint(),camera.GetParallelScale())
            self.assertLess(preview_coverage,.1)
            await app._slice_task
            self.assertGreater(np.isfinite(app._slice_values).mean(),.3)
            self.assertEqual((camera.GetFocalPoint(),camera.GetParallelScale()),framing)
            self.assertIs(app.loaded_volume,loaded)
            self.assertFalse(app.state.slice_preview)
        asyncio.run(run())

    def test_missing_resident_coverage_gets_coarse_disk_preview(self):
        app=self.app();app.slice_window.SetSize(640,480)
        levels=[];original=read_plane
        def record(source,plan,*args,**kwargs):
            levels.append(plan['level']);return original(source,plan,*args,**kwargs)
        async def run():
            with patch('tomoswaxs.volume.slice.resident_plane',return_value=({},np.full((2,2),np.nan))),patch('tomoswaxs.volume.slice.read_plane',side_effect=record):
                app.refresh_slab_slice();await app._slice_task
            self.assertEqual(levels,[3,0]);self.assertFalse(app.state.slice_preview)
        asyncio.run(run())

    def test_server_exit_accepts_state_keywords(self):
        self.app().close_slab_slice(trame__scripts=['example.js'])

    def test_read_errors_remain_visible_after_render_notifications(self):
        app=self.app()
        async def run():
            with patch('tomoswaxs.volume.slice.read_plane',side_effect=OSError('Disk unavailable')),self.assertLogs('tomoswaxs.volume.slice',level='ERROR'):
                app.refresh_slab_slice();await app._slice_task
            self.assertIn('Disk unavailable',app.state.slice_error)
            app.update_slab_slice()
            self.assertIn('Disk unavailable',app.state.slice_error)
        asyncio.run(run())
