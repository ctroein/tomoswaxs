"""CT ray geometry, composite colours and map lifecycle."""
import asyncio
import base64
from io import BytesIO
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import test_scattering_data as fixtures
from tomoswaxs.scattering.projection import project_ct,composite_image,display_range,geometry_key,projection_support
from tomoswaxs.scattering.registration import image_to_sample,measurement_pose,stack_rows,MOTORS
from tomoswaxs.scattering.workflow import SaxsWorkflow
from tomoswaxs.scattering.data import MeasurementIndex
from tomoswaxs.volume.source import ImportCancelled


class CtMapChecks(unittest.TestCase):
    def inputs(self):
        x=np.array([-2500.,0.,2500.]);turns=np.array([0.,90.,180.])
        index=MeasurementIndex(np.tile(x,3),np.zeros(9),np.repeat(turns,3),x,turns)
        scan=SimpleNamespace(index=index,start_positioners={})
        mapping=SaxsWorkflow.validate_saxs_placement(dict(model='manual',motors=[],x_origin=0.,y_origin=0.))
        volume=SimpleNamespace(values=np.ones((20,10,40),np.float32),spacing=np.full(3,.1),origin=np.array([-1.95,-.45,-.95]))
        return volume,scan,mapping

    def test_coverage_includes_zero_intensity_and_excludes_rays_outside_ct(self):
        volume,scan,mapping=self.inputs()
        volume.values[:]=0
        support=projection_support(volume,scan,mapping,'y')
        np.testing.assert_array_equal(support,np.tile([False,True,False],(3,1)))

    def test_shared_x_range_uses_all_angles_and_preserves_zero(self):
        from tomoswaxs.scattering.map_coordinates import shared_x_range
        x=np.arange(5.)
        measured=np.array([[np.nan,0,0,0,np.nan],[0,0,0,0,0]])
        ct=np.array([[0,0,0,0,0],[0,0,0,np.nan,np.nan]])
        self.assertEqual(shared_x_range(x,measured,ct),[.5,2.5])
        self.assertIsNone(shared_x_range(x,np.full((2,5),np.nan)))

    def test_constant_volume_integrates_path_lengths_in_micrometres(self):
        volume,scan,m=self.inputs()
        projected=project_ct(volume,scan,m,'y',threading.Event())
        np.testing.assert_allclose(projected[:,1],[2000,4000,2000],rtol=1e-6)
        np.testing.assert_array_equal(projected[:,[0,2]],0.)

    def test_eccentric_reflected_registered_rays_match_full_pose_transform(self):
        volume,scan,m=self.inputs()
        m.update(model='stack',motors=stack_rows(dict.fromkeys(MOTORS,0.)))
        scan.start_positioners=dict.fromkeys(MOTORS,0.);scan.start_positioners.update(tomo_xf=.15,tomo_zf=-.08,tab_x=.1)
        m.update(axis_x_um=430.,axis_z_um=-270.,sample_reflect_x=True,sample_to_stage_deg=37.,reference_x_um=310.)
        result=project_ct(volume,scan,m,'z',threading.Event())
        np.testing.assert_array_equal(projection_support(volume,scan,m,'z'),result>0)
        low=volume.origin-volume.spacing/2;high=low+np.array(volume.values.shape[::-1])*volume.spacing
        for row in range(3):
            for col in range(3):
                inv=np.linalg.inv(measurement_pose(scan,m,row,col)@image_to_sample(m,'z'))
                p,d=inv[:3,3],inv[:3,2];lo,hi=-np.inf,np.inf
                for axis in range(3):
                    if abs(d[axis])<1e-12:
                        if not low[axis]<=p[axis]<=high[axis]:hi=-np.inf
                    else:
                        a,b=sorted(((low[axis]-p[axis])/d[axis],(high[axis]-p[axis])/d[axis]));lo=max(lo,a);hi=min(hi,b)
                self.assertAlmostEqual(float(result[row,col]),max(0.,hi-lo)*1000,places=3)

    def test_missing_voxels_and_cancellation(self):
        volume,scan,m=self.inputs();volume.values[:]=np.nan
        self.assertTrue(np.isnan(project_ct(volume,scan,m,'y',threading.Event())[0,1]))
        cancel=threading.Event();cancel.set()
        with self.assertRaises(ImportCancelled):project_ct(volume,scan,m,'y',cancel)
        key=geometry_key(m);m['provenance']={'anything':1};m['centre_x_um']=100
        self.assertEqual(geometry_key(m),key,'Display reference and provenance do not change physical rays')

    def test_rgb_image_zero_overlap_missing_and_axis_direction(self):
        swaxs=np.array([[0.,1.],[0.,1.],[np.nan,1.]])
        ct=np.array([[0.,0.],[1.,1.],[1.,1.]])
        image=composite_image(swaxs,ct,np.array([0.,5.]),np.array([90.,100.,110.]),(0,1),(0,1))
        png=Image.open(BytesIO(base64.b64decode(image['source'].split(',')[1]))).resize((2,3),Image.Resampling.NEAREST)
        rgb=np.asarray(png)[::-1]
        np.testing.assert_array_equal(rgb[0],[[0,0,0],[0,255,0]])
        np.testing.assert_array_equal(rgb[1],[[255,0,255],[255,255,255]])
        self.assertTrue(np.all(rgb[2,0]>0),'Missing cells differ from zero')
        self.assertEqual(image['x'],-2.5);self.assertEqual(image['sizey'],30)
        self.assertEqual(display_range(np.zeros((3,4))),(0.,1.))

    def test_x_zoom_is_optional_and_reuses_all_data(self):
        case=fixtures.WorkflowChecks();app=case.app();self.addCleanup(case.doCleanups)
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                path=fixtures.fixture(folder,y=-.01)
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                context=app.state.sample_context
                app.open_swaxs_map(context);await app._map_task
                self.assertFalse(app.state.swaxs_map_zoom)
                self.assertTrue(app.band_figure.layout.xaxis.autorange)
                generation=app.state.swaxs_map_generation
                with patch.object(app._band_cache,'read',side_effect=AssertionError('Zoom must reuse bands')),patch.object(app._projection_cache,'project',side_effect=AssertionError('Zoom needs no CT projections')):
                    app.set_swaxs_map_zoom(True,context)
                    self.assertTrue(app.state.swaxs_map_zoom)
                    self.assertFalse(app.band_figure.layout.xaxis.autorange)
                    self.assertEqual(len(app.band_figure.layout.xaxis.range),2)
                    app.set_swaxs_map_zoom(False,context)
                    self.assertTrue(app.band_figure.layout.xaxis.autorange)
                    self.assertIsNone(app.band_figure.layout.xaxis.range)
                self.assertEqual(generation,app.state.swaxs_map_generation)
        asyncio.run(run())

    def test_scan_switch_publishes_matching_generation_and_clears_loading(self):
        case=fixtures.WorkflowChecks();app=case.app();self.addCleanup(case.doCleanups)
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                paths=[fixtures.fixture(folder,135,-.01),fixtures.fixture(folder,136,.01)]
                await app.attach_saxs([dict(path=str(p)) for p in paths]);await app._saxs_task
                app.open_swaxs_map(app.state.sample_context);await app._map_task
                old=app.state.swaxs_map_generation
                self.assertEqual(app.band_figure.layout.meta,dict(map_generation=old,map_scan=0))
                entered=threading.Event();release=threading.Event();read=app._band_cache.read
                def slow(*args):
                    entered.set()
                    if not release.wait(5):raise TimeoutError('Test read was not released')
                    return read(*args)
                with patch.object(app._band_cache,'read',side_effect=slow):
                    app.state.saxs_scan=1;app.request_swaxs_map()
                    try:
                        while not entered.is_set():await asyncio.sleep(.001)
                        self.assertTrue(app.state.swaxs_map_loading)
                        self.assertGreater(app.state.swaxs_map_generation,old)
                        self.assertEqual(app.state.swaxs_map_scan,0)
                        # Duplicate open requests must not clear the loading flag.
                        app.open_swaxs_map(app.state.sample_context)
                        self.assertTrue(app.state.swaxs_map_loading)
                    finally:release.set()
                    await app._map_task
                self.assertFalse(app.state.swaxs_map_loading)
                self.assertEqual(app.state.swaxs_map_scan,1)
                self.assertEqual(app.band_figure.layout.meta,dict(map_generation=app.state.swaxs_map_generation,map_scan=1))
                with patch.object(app._band_cache,'read',side_effect=OSError('Read failed')):
                    app.state.saxs_scan=0;app.request_swaxs_map()
                    with self.assertLogs('tomoswaxs.scattering.tools',level='ERROR'):
                        await app._map_task
                self.assertFalse(app.state.swaxs_map_loading)
                self.assertIn('Read failed',app.state.swaxs_map_error)
                self.assertEqual(app.band_figure.layout.meta['map_scan'],1)
                self.assertNotEqual(app.state.swaxs_map_generation,app.band_figure.layout.meta['map_generation'])
        asyncio.run(run())

    def test_modes_reuse_independent_band_and_ct_caches(self):
        case=fixtures.WorkflowChecks();app=case.app();self.addCleanup(case.doCleanups)
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                path=fixtures.fixture(folder)
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                scan=app.saxs_scans[0];context=app.state.sample_context
                app.set_swaxs_map_display('ct',context)
                ct=np.arange(12,dtype=np.float32).reshape(3,4)
                with patch.object(app._projection_cache,'project',return_value=ct) as project:
                    with patch.object(scan,'band_map',side_effect=AssertionError('CT mode does not read SWAXS bands')):
                        app.open_swaxs_map(context);await app._map_task
                    self.assertEqual(app.state.swaxs_map_error,'')
                    np.testing.assert_array_equal(app.band_figure.data[0].z,ct)
                    self.assertEqual(project.call_count,1)
                    app.set_swaxs_map_display('both',context);await app._map_task
                    self.assertEqual(project.call_count,1)
                    self.assertEqual(len(app.band_figure.layout.images),1)
                    self.assertEqual(app.band_figure.data[0].customdata.shape,(3,4,3))
                    with patch.object(scan,'band_map',side_effect=AssertionError('Display/coordinate changes reuse bands')):
                        app.set_swaxs_map_display('swaxs',context);await app._map_task
                        self.assertEqual(len(app.band_figure.layout.images),0)
                        self.assertEqual(app.band_figure.data[0].opacity,1)
                        app.set_swaxs_map_display('both',context);await app._map_task
                        app.set_swaxs_map_coordinates('motor',context)
                        self.assertEqual(project.call_count,1)
                        app._saxs_config['placement']['reference_x_um']+=1
                        app.request_swaxs_map();await app._map_task
                        self.assertEqual(project.call_count,2)
                        app._saxs_config['placement']['beam_shift_x_um']+=5 # inactive in manual-origin mode
                        app.request_swaxs_map();await app._map_task
                        self.assertEqual(project.call_count,2)
                    self.assertEqual(app.state.swaxs_map_error,'')
        asyncio.run(run())
