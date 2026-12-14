"""Physical projection reuse and explicit review/apply of registration proposals."""
import asyncio
from copy import deepcopy
import tempfile
import threading
import unittest
from unittest.mock import patch
import numpy as np

from tomoswaxs.scattering.adjustment import adjust_registration,fit_parameters
from tomoswaxs.scattering.projection import project_ct
from tomoswaxs.scattering.projection_cache import ProjectionCache,BandCache
from tomoswaxs.scattering.workflow import SaxsWorkflow
from tomoswaxs.scattering.data import MeasurementIndex
from tomoswaxs.volume.viewing import array_source
from types import SimpleNamespace
import test_scattering_data as fixtures


def physical_fixture():
    z,y,x=np.meshgrid(np.linspace(-.3,.3,41),np.linspace(-.03,.03,5),np.linspace(-.33,.33,45),indexing='ij')
    data=(np.exp(-((x-.08)/.10)**2-((z+.07)/.055)**2)+.7*np.exp(-((x+.10)/.06)**2-((z-.10)/.11)**2)).astype(np.float32)
    source=array_source(data,[.015,.015,.015],[-.33,-.03,-.3])
    positions=np.linspace(-600,600,65);turns=np.linspace(0,180,17)
    index=MeasurementIndex(np.tile(positions,len(turns)),np.zeros(len(positions)*len(turns)),np.repeat(turns,len(positions)),positions,turns)
    scan=SimpleNamespace(index=index,start_positioners={},name='Synthetic scan',path='test.h5')
    mapping=SaxsWorkflow.validate_saxs_placement(dict(model='manual',motors=[],x_origin=0.,y_origin=0.))
    return source,scan,mapping


class ProjectionReuseChecks(unittest.TestCase):
    def test_offsets_axis_reflection_and_angle_use_canonical_profiles(self):
        source,scan,m=physical_fixture();cache=ProjectionCache();cancel=threading.Event()
        volume=cache.volume(source,32,cancel)
        first=cache.project(volume,scan,m,'y',cancel)
        np.testing.assert_allclose(first,project_ct(volume,scan,m,'y',cancel),atol=.8,rtol=.015)
        changed=deepcopy(m);changed.update(reference_x_um=25.,axis_x_um=37.,axis_z_um=-23.)
        with patch.object(cache,'profile',wraps=cache.profile) as query:
            with patch('tomoswaxs.scattering.projection_cache.integrate_rays',side_effect=AssertionError('Offsets must reuse profiles')):
                output=cache.project(volume,scan,changed,'y',cancel)
            self.assertGreater(query.call_count,0)
        np.testing.assert_allclose(output,project_ct(volume,scan,changed,'y',cancel),atol=.9,rtol=.02)
        reflected=deepcopy(changed);reflected['sample_reflect_x']=True
        with patch('tomoswaxs.scattering.projection_cache.integrate_rays',side_effect=AssertionError('Reflection reuses directions')):
            output=cache.project(volume,scan,reflected,'y',cancel)
        np.testing.assert_allclose(output,project_ct(volume,scan,reflected,'y',cancel),atol=.9,rtol=.02)
        # Y accesses other heights; a repeated query then reuses those too.
        changed['reference_y_um']=7.
        cache.project(volume,scan,changed,'y',cancel)
        with patch('tomoswaxs.scattering.projection_cache.integrate_rays',side_effect=AssertionError('Reuse height planes')):
            cache.project(volume,scan,changed,'y',cancel)

    def test_cached_geometry_supports_each_input_axis_assignment(self):
        source,scan,m=physical_fixture();cache=ProjectionCache();cancel=threading.Event()
        volume=cache.volume(source,32,cancel)
        m.update(axis_x_um=83.,axis_z_um=-31.,sample_to_stage_deg=21.3,sample_reflect_x=True)
        for axis in 'xyz':
            cached=cache.project(volume,scan,m,axis,cancel)
            direct=project_ct(volume,scan,m,axis,cancel)
            relative=np.linalg.norm(cached-direct)/np.linalg.norm(direct)
            self.assertLess(relative,.025,axis)

    def test_fit_recovers_injected_geometry_and_leaves_baseline_untouched(self):
        source,scan,m=physical_fixture();cache=ProjectionCache();cancel=threading.Event();volume=cache.volume(source,32,cancel,15.)
        truth=deepcopy(m);truth.update(reference_x_um=27.,axis_x_um=34.,axis_z_um=-19.)
        target=project_ct(volume,scan,truth,'y',cancel)
        snapshot=deepcopy(m)
        result=adjust_registration([scan],m,'y',volume,cache,[(.01,.05)], [[(target,np.ones_like(target))]],list(fit_parameters(m)),70.,15.,cancel)
        self.assertEqual(m,snapshot)
        for key in fit_parameters(m):self.assertAlmostEqual(result.mapping[key],truth[key],delta=2.)
        self.assertGreater(result.scores[0]['after']['validation'],.995)
        self.assertGreater(result.scores[0]['after']['validation'],result.scores[0]['before']['validation'])

    def test_insufficient_angles_are_reported(self):
        source,scan,m=physical_fixture();scan.index.nominal_angles[:]=0
        cache=ProjectionCache();cancel=threading.Event();volume=cache.volume(source,32,cancel)
        with self.assertRaisesRegex(ValueError,'selected angles'):
            adjust_registration([scan],m,'y',volume,cache,[(.01,.05)], [[(np.ones(scan.index.shape),np.ones(scan.index.shape))]],list(fit_parameters(m)),70.,15.,cancel)

    def test_band_cache_reuses_ranges_and_honours_cancelled_reads(self):
        scan=unittest.mock.Mock();scan.band_map.return_value=(np.ones((2,3)),np.ones((2,3)))
        cache=BandCache(limit=2)
        cache.read(scan,.01,.05);cache.read(scan,.05,.2);cache.read(scan,.01,.05)
        self.assertEqual(scan.band_map.call_count,2)
        cache.clear();cache.read(scan,.01,.05)
        self.assertEqual(scan.band_map.call_count,3)


class AdjustmentWorkflowChecks(unittest.TestCase):
    def test_preview_cancel_stale_options_apply_and_restore(self):
        from tomoswaxs.scattering.adjustment import AdjustmentResult
        case=fixtures.WorkflowChecks();app=case.app();self.addCleanup(case.doCleanups)
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                path=fixtures.fixture(folder)
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                baseline=deepcopy(app._saxs_config['placement']);context=app.state.sample_context
                pose=tuple(app.state[k] for k in ('stage_x_um','stage_y_um','angle'))
                opts=dict(scans=[0],band=dict(low=.2,high=.3),parameters=['reference_x_um'],sigma_um=20,limit_um=100)
                self.assertEqual(app.validate_registration_fit_options({**opts,'band':dict(low=-1.,high=9.)})['band'],(.1,.3))
                def proposal(scans,mapping,axis,volume,cache,bands,values,parameters,limit,sigma,cancel,progress):
                    m=deepcopy(mapping);m['reference_x_um']+=7
                    ct=np.arange(12.).reshape(3,4)
                    score=dict(training=.5,validation=.4,all=.45)
                    better=dict(training=.7,validation=.6,all=.65)
                    return AdjustmentResult(m,dict(reference_x_um=7),[dict(scan=0,band=0,before=score,after=better)],[ct],[ct+1],bands,sigma,parameters,limit,10,True,False)
                with patch('tomoswaxs.scattering.adjustment_workflow.adjust_registration',side_effect=proposal):
                    app.registration_fit_action('run',opts,context);await app._fit_task
                    self.assertEqual(app.state.registration_fit_error,'')
                    self.assertEqual(app._saxs_config['placement'],baseline)
                    self.assertEqual(app.project.sample(app.active_sample_id)['datasets']['scattering']['placement'],baseline)
                    self.assertEqual(tuple(app.state[k] for k in ('stage_x_um','stage_y_um','angle')),pose)
                    token=app.state.registration_fit_token
                    app.receive_saxs_selection(dict(apply_registration_fit=token,fit_options={**opts,'sigma_um':21}),context)
                    self.assertIn('Options changed',app.state.registration_fit_error)
                    self.assertEqual(app._saxs_config['placement'],baseline)
                    app.receive_saxs_selection(dict(apply_registration_fit=token,fit_options=opts),'old-context')
                    self.assertEqual(app._saxs_config['placement'],baseline)
                    app.registration_fit_action('close',{},context)
                    self.assertEqual(app._saxs_config['placement'],baseline)
                    app.registration_fit_action('run',opts,context);await app._fit_task
                    token=app.state.registration_fit_token
                    app.receive_saxs_selection(dict(scan=0,row=0,column=1,placement=dict(reference_x_um=1)),context);await app._saxs_task
                    app.receive_saxs_selection(dict(apply_registration_fit=token,fit_options=opts),context)
                    self.assertIn('Estimate a registration',app.state.registration_fit_error)
                    self.assertEqual(app._saxs_config['placement']['reference_x_um'],1)
                    app.registration_fit_action('run',opts,context);await app._fit_task
                    token=app.state.registration_fit_token
                    app.receive_saxs_selection(dict(apply_registration_fit=token,fit_options=opts),context);await app._saxs_task
                    result=app._saxs_config['placement']
                    self.assertEqual(result['reference_x_um'],8)
                    self.assertEqual(result['provenance'],baseline['provenance'])
                    self.assertIn('Estimated: CT–SWAXS profile fit',app.state.saxs_registration_tags['reference_x_um']['tooltip'])
                    self.assertEqual(app.project.sample(app.active_sample_id)['datasets']['scattering']['placement'],result)
                    app.receive_saxs_selection(dict(restore_registration=True),context);await app._saxs_task
                    self.assertEqual(app._saxs_config['placement'],baseline)
        asyncio.run(run())

    def test_background_result_discarded_after_close(self):
        from tomoswaxs.scattering.projection import Cancellation
        from tomoswaxs.volume.source import ImportCancelled
        case=fixtures.WorkflowChecks();app=case.app();self.addCleanup(case.doCleanups)
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                path=fixtures.fixture(folder)
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                before=deepcopy(app._saxs_config['placement']);entered=threading.Event();release=threading.Event()
                def blocked(*args):
                    entered.set();release.wait(5)
                    raise ImportCancelled('Closed')
                opts=dict(scans=[0],band=dict(low=.2,high=.3),parameters=['reference_x_um'],sigma_um=20,limit_um=100)
                with patch.object(app._band_cache,'read',side_effect=blocked):
                    app.registration_fit_action('run',opts,app.state.sample_context)
                    await asyncio.to_thread(entered.wait,3)
                    app.cancel_registration_adjustment();release.set();await app._fit_task
                self.assertFalse(app.state.registration_fit_ready)
                self.assertFalse(app.state.registration_fit_busy)
                self.assertIsNone(app._fit_result)
                self.assertEqual(app._saxs_config['placement'],before)
        asyncio.run(run())
