"""Scalar reconstruction convention, registered CT sections and worker lifecycle."""
import asyncio
from copy import deepcopy
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch
import numpy as np
from trame.app import get_server
from sample_fixture import Demo
from tomoswaxs.scattering.tomography import reconstruct,ct_plane,beam_path
from tomoswaxs.scattering.registration import angles,migrate_registration,image_to_sample,sample_to_stage,measurement_ray
from tomoswaxs.volume.viewing import array_source
from tomoswaxs.volume.cache import DecodedChunkCache


def scan_fixture():
    x=np.linspace(-1000,1000,201);theta=np.linspace(0,180,51)
    t=np.deg2rad(theta);centre=150*np.cos(t)-100*np.sin(t)
    signal=.1+np.exp(-.5*((x[None,:]-centre[:,None])/35)**2)
    index=SimpleNamespace(nominal_x_um=x,nominal_angles=theta,y_um=np.full(signal.size,40.),shape=signal.shape,
                          frame=lambda row,col:row*len(x)+col)
    scan=SimpleNamespace(name='scan-test',index=index,path=Path('/unused/scan.h5'),q=np.array([.01,.1,.2]),q_unit='1/angstrom',
                         start_positioners={},band_map=lambda lo,hi,cancel:(signal*(hi-lo),np.ones(signal.shape)))
    mapping=dict(model='manual',motors=[],x_origin=0.,y_origin=0.,x_offset=0.,y_offset=0.,
                 x_sign=1.,y_sign=1.,angle_offset=0.,angle_sign=1.,camera_x=0.,camera_y=0.,
                 ct_turn=0.,ct_reflect=False,ct_x=0.,ct_z=0.)
    return scan,migrate_registration(mapping),signal


class TomographyChecks(unittest.TestCase):
    def test_asymmetric_analytic_rays_recover_physical_position_and_linked_ray(self):
        scan,m,values=scan_fixture()
        image=reconstruct(scan,m,(values,np.ones_like(values)),threading.Event())
        row,col=np.unravel_index(image.values.argmax(),image.values.shape)
        self.assertAlmostEqual(image.grid[col],150.,delta=10.)
        self.assertAlmostEqual(image.grid[row],-100.,delta=10.)
        self.assertLess(image.total_cv,.001)
        for row in (0,10,25,40):
            column=int(np.argmin(abs(scan.index.nominal_x_um-(150*np.cos(np.deg2rad(row*3.6))-100*np.sin(np.deg2rad(row*3.6))))))
            points=beam_path(scan,m,row,column,image.grid)
            t=np.deg2rad(scan.index.nominal_angles[row])
            np.testing.assert_allclose(np.array([np.cos(t),np.sin(t)])@points,scan.index.nominal_x_um[column],atol=1e-10)
        flipped=reconstruct(scan,{**m,'x_sign':-1.},(values,np.ones_like(values)),threading.Event())
        row,col=np.unravel_index(flipped.values.argmax(),flipped.values.shape)
        self.assertAlmostEqual(flipped.grid[col],-150.,delta=10.)
        self.assertAlmostEqual(flipped.grid[row],100.,delta=10.)
        with self.assertRaisesRegex(ValueError,'coverage'):
            reconstruct(scan,m,(values,np.zeros_like(values)),threading.Event())

    def test_rotated_reflected_reconstruction_recovers_sample_coordinates(self):
        scan,m,values=scan_fixture();m.update(sample_to_stage_deg=-130.,sample_reflect_x=True)
        image=reconstruct(scan,m,(values,np.ones_like(values)),threading.Event())
        row,col=np.unravel_index(image.values.argmax(),image.values.shape)
        expected=sample_to_stage(m).T @ np.array([150.,0.,-100.])
        np.testing.assert_allclose([image.grid[col],image.grid[row]],expected[[0,2]],atol=10.)

    def test_ct_overlay_uses_sample_axes_not_acquisition_orientation(self):
        scan,m,_=scan_fixture();m.update(sample_to_stage_deg=-130.,sample_reflect_x=True,axis_x_um=7.,axis_z_um=-4.)
        pitch=.01;origin=np.full(3,-.32);z,y,x=np.indices((65,65,65))
        values=2*(origin[0]+x*pitch)+3*(origin[1]+y*pitch)+5*(origin[2]+z*pitch)
        source=array_source(values,pitch,origin);grid=np.linspace(-80,80,17)
        image=SimpleNamespace(grid=grid);cache=DecodedChunkCache();cache.resize(8*1024**2)
        try:plane=ct_plane(source,'z',m,scan,image,cache,threading.Event())
        finally:cache.close()
        X,Z=np.meshgrid(grid/1000,grid/1000)
        expected=2*(X+.007)-3*(Z-.004)+5*.04
        np.testing.assert_allclose(plane,expected,atol=2e-7)

    def app(self):
        app=Demo(get_server('tomo-'+uuid.uuid4().hex,client_type='vue3'))
        self.addCleanup(app.window.Finalize)
        self.addCleanup(app._tomo_cancel.set)
        return app

    def test_shared_volume_ray_and_acquired_controls_are_separate(self):
        app=self.app();scan,m,_=scan_fixture();m.update(sample_to_stage_deg=-130.,sample_reflect_x=True,axis_x_um=2.,axis_z_um=-3.,angle_sign=-1.)
        app.saxs_scans=[scan];app._saxs_config=dict(kind='formax-integrated',scans=[],placement=m,selection=dict(scan=0,row=0,column=0),link_ct=True)
        app.sync_saxs_marks()
        np.testing.assert_array_equal(app.state.saxs_axes[0]['x'],scan.index.nominal_x_um)
        np.testing.assert_array_equal(app.state.saxs_axes[0]['angle'],scan.index.nominal_angles)
        # The axis is two/three µm from the CT midpoint, independent of registration orientation.
        axis_image=np.array([.002,0.,-.003,1.])
        for row in (0,10,25):
            app.apply_saxs_pose(scan,row,80)
            matrix=app.sample_pose_matrix()
            np.testing.assert_allclose(matrix@axis_image,np.r_[app.stage_lab_position(),1.],atol=1e-12)
            np.testing.assert_allclose(matrix[:3,:3].T@matrix[:3,:3],np.eye(3),atol=1e-12)
            self.assertAlmostEqual(np.linalg.det(matrix[:3,:3]),-1.)
            origin,direction=measurement_ray(scan,m,row,80)
            lab=app.sample_to_lab_matrix()
            np.testing.assert_allclose((lab@np.r_[origin,1.])[:3],0.,atol=1e-12)
            np.testing.assert_allclose(lab[:3,:3]@direction,[0,0,1.],atol=1e-12)
            np.testing.assert_allclose(app.beam.GetPosition()[:2],0,atol=0)

    def test_tomography_caches_band_reads_and_rejects_stale_requests(self):
        app=self.app();scan,m,signal=scan_fixture();calls=[];started=threading.Event();release=threading.Event()
        def read(low,high,cancel):
            calls.append((low,high))
            if len(calls)==1:started.set();release.wait(3)
            return signal*(high-low),np.ones_like(signal)
        scan.band_map=read
        app.saxs_scans=[scan];app._saxs_config=dict(kind='formax-integrated',scans=[],placement=m,selection=dict(scan=0,row=0,column=0),link_ct=True)
        app.state.update(saxs_available=True,saxs_scan=0,saxs_row=0,saxs_column=100)
        async def run():
            context=app.state.sample_context
            app.tomography_options(dict(enabled=True),context)
            for _ in range(100):
                if started.is_set():break
                await asyncio.sleep(.01)
            self.assertTrue(started.is_set())
            app.tomography_options(dict(low=.05,high=.15),context);release.set()
            await app._tomo_task
            self.assertEqual(calls,[(.015,.05),(.05,.15)])
            self.assertEqual(app.state.tomo_error,'');self.assertFalse(app.state.tomo_loading)
            before=app._tomo_data;app.state.saxs_column=110
            with patch.object(app.tomo_plot,'update') as update:
                app.request_tomography();update.assert_not_called()
            self.assertEqual(len(app.state.tomo_ray[0]),2)
            self.assertIs(app._tomo_data,before);self.assertEqual(len(calls),2)
            with patch.object(app.tomo_plot,'update') as update:
                app.tomography_options(dict(show_beam=False),context)
                update.assert_not_called()
            self.assertFalse(app.state.tomo_ray_visible)
            self.assertFalse(app._saxs_config['tomography']['show_beam'])
            self.assertTrue(app.state.beam_visible,'The plot checkbox controls its own overlay')
            self.assertEqual(len(calls),2)
            app.tomography_options(dict(display='swaxs'),context)
            self.assertEqual(app._saxs_config['tomography']['low'],.05)
            self.assertEqual(len(calls),2)
            app.tomography_options(dict(low=.2,high=.1),context)
            self.assertIn('lower q limit',app.state.tomo_error)
            app.tomography_options(dict(enabled=False),context);self.assertFalse(app._tomo_enabled)
            app.state.update(tomo_low=.015,tomo_high=.05,tomo_display='overlay')
            app.tomography_options(dict(enabled=True),context);await app._tomo_task
            self.assertEqual(app.state.tomo_low,.05)
            self.assertEqual(app.state.tomo_high,.15)
            self.assertEqual(app.state.tomo_display,'swaxs')
            self.assertFalse(app.state.tomo_show_beam)
            self.assertEqual(len(calls),2)
            app.tomography_options(dict(low=.05,high=9.),context);await app._tomo_task
            self.assertEqual((app.state.tomo_low,app.state.tomo_high),(.05,.2))
            self.assertEqual(app.state.tomo_error,'')
        asyncio.run(run())

    def test_migration_makes_implied_axis_explicit_and_preserves_provenance(self):
        _,m,_=scan_fixture()
        m.pop('sample_frame_version');m.update(model='stack',reference_source='/supplied/Bamboo/ABS/Metadata_CT/Radiographs.h5',
            ct_x=515.,ct_z=373.,ct_turn=130.,ct_reflect=True,
            motors=[dict(name='swaxs_x',reference=-.2487),dict(name='swaxs_y',reference=-5.85325)])
        d=migrate_registration(m)
        self.assertEqual(d['sample_to_stage_deg'],-130.);self.assertTrue(d['sample_reflect_x'])
        # Independent check: the old shifted CT origin is now -Q times the explicit axis.
        np.testing.assert_allclose(-sample_to_stage(d) @ [d['axis_x_um'],0.,d['axis_z_um']],[515.,0.,373.],atol=1e-10)
        self.assertEqual(d['legacy_placement']['ct_x'],515.)
        self.assertEqual(d['registration_status'],'provisional')
        self.assertNotIn('ct_x',d)
        self.assertEqual(migrate_registration(d),d)
