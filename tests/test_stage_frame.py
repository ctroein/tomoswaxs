"""Fixed laboratory beam, acquired motor coordinates and physical stage kinematics."""
import asyncio
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
import uuid

import numpy as np
from trame.app import get_server
from sample_fixture import Demo
from test_scattering_data import fixture
from tomoswaxs.scattering.registration import stack_rows,MOTORS
from tomoswaxs.projects import migrate_sample_frame,validate_saved_views
from tomoswaxs.exporting.scene import SceneSnapshot


class StageFrameChecks(unittest.TestCase):
    def app(self):
        app=Demo(get_server('stage-'+uuid.uuid4().hex,client_type='vue3'))
        self.addCleanup(app.window.Finalize)
        return app

    def test_fixed_beam_and_axis_while_translation_and_rotation_move_the_sample(self):
        app=self.app()
        with tempfile.TemporaryDirectory() as root:
            path=fixture(root)
            async def run():
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                mapping={**app._saxs_config['placement'],'x_origin':0.,'y_origin':-2000.}
                app.receive_saxs_selection(dict(scan=0,row=0,column=0,placement=mapping),app.state.sample_context)
                await app._saxs_task
                start=app.sample_pose_matrix().copy()
                table=app.beamline.parts['table top'];fixed=tuple(table.GetMatrix().GetElement(i,j) for i in range(4) for j in range(4))
                for row in (1,2,0):
                    app.apply_saxs_pose(app.saxs_scans[0],row,0)
                    np.testing.assert_allclose(app.sample_pose_matrix()[:3,3],start[:3,3],atol=1e-12)
                    np.testing.assert_allclose(app.beam.GetPosition()[:2],0,atol=0)
                    np.testing.assert_allclose((app.sample_pose_matrix() @ [0,.03,0,1])[:3],start[:3,3]+[0,.03,0],atol=1e-12)
                app.apply_saxs_pose(app.saxs_scans[0],0,3)
                np.testing.assert_allclose(app.sample_pose_matrix()[:3,3]-start[:3,3],[-.015,0,0],atol=1e-12)
                np.testing.assert_allclose(app.beam.GetPosition()[:2],0,atol=0)
                self.assertEqual(tuple(table.GetMatrix().GetElement(i,j) for i in range(4) for j in range(4)),fixed)
                np.testing.assert_array_equal(app.state.saxs_axes[0]['x'],[-10,-5,0,5])
                self.assertIn('Y -2000 µm',app.state.saxs_sources[0]['label'])
                np.testing.assert_allclose(SceneSnapshot(app,'volume').pose,app.sample_pose_matrix())
                crop=((20,120),(30,130),(40,140));app.update_crop_widget(crop=crop)
                self.assertEqual(app.widget_crop(),crop)
                # Picking a translated sample must not apply the displacement
                # again when the release repeats the final pointer position.
                app.reset_camera(True);app.window.Render()
                point=np.array([.03,-.02,0.])
                app.renderer.SetWorldPoint(*point,1);app.renderer.WorldToDisplay()
                x,y,_=app.renderer.GetDisplayPoint();width,height=app.window.GetSize()
                before=np.array([app.state.stage_x_um,app.state.stage_y_um],dtype=float)
                app.receive_beam_position(x/width,1-y/height,False,True)
                app.receive_beam_position(x/width,1-y/height,True,True)
                np.testing.assert_allclose([app.state.stage_x_um,app.state.stage_y_um],before-point[:2]*1000,atol=.1)
                np.testing.assert_allclose(app.beam.GetPosition()[:2],0,atol=0)
            asyncio.run(run())

    def test_fine_stages_rotate_rigidly_about_the_same_fixed_axis(self):
        app=self.app()
        with tempfile.TemporaryDirectory() as root:
            async def run():
                await app.attach_saxs([dict(path=str(fixture(root)))]);await app._saxs_task
                scan=app.saxs_scans[0];scan.start_positioners.update(dict.fromkeys(MOTORS,0.))
                scan.start_positioners.update(tomo_xf=.01,tomo_zf=-.02)
                m={**app._saxs_config['placement'],'model':'stack','motors':stack_rows({}),
                   'reference_x_um':0.,'reference_y_um':2000.,'sample_to_stage_deg':17.,'angle_sign':-1.}
                app._saxs_config['placement']=app.validate_saxs_placement(m)
                # This material point lies on the mechanical axis after the fine-stage offset.
                from tomoswaxs.orientation import sample_rotation
                point=sample_rotation('y',-17.) @ np.array([-.02,0,.01])
                for row in (0,1,2):
                    app.apply_saxs_pose(scan,row,2)
                    np.testing.assert_allclose(app.stage_lab_position(),0,atol=1e-12)
                    np.testing.assert_allclose((app.sample_pose_matrix() @ np.r_[point,1.])[:3],0,atol=1e-12)
                    holder=app.beamline.parts['sample holder'].GetCenter()
                    np.testing.assert_allclose([holder[0],holder[2]],app.sample_pose_matrix()[[0,2],3],atol=1e-12)
            asyncio.run(run())

    def test_explicit_y_selection_survives_renderer_refresh_while_loading(self):
        app=self.app()
        with tempfile.TemporaryDirectory() as root:
            async def run():
                paths=[fixture(root,135,-2.),fixture(root,136,-1.9)]
                await app.attach_saxs([dict(path=str(p)) for p in paths]);await app._saxs_task
                app.request_saxs_frame(1,1,1)
                app.update_scene()
                self.assertEqual(app._saxs_requested_selection,(1,1,1))
                await app._saxs_task
                self.assertEqual(app.state.saxs_scan,1)
            asyncio.run(run())

    def test_legacy_views_rebase_once_and_drop_the_angular_fit(self):
        camera=dict(position=[1.,2.,3.],focal_point=[0.,0.,0.],view_up=[0.,1.,0.],
                    view_angle=30.,parallel_scale=1.,parallel_projection=False,zoom_out_limit=10.)
        view=dict(beam_x=700.,beam_y=20.,angle=90.,camera=camera)
        sample=dict(datasets=dict(scattering=dict(kind='formax-integrated',placement=dict(model='stack',pivot_x=500.,pivot_z=300.))),
                    view=deepcopy(view),saved_views=[dict(id='one',name='one',view=deepcopy(view))])
        migrate_sample_frame(sample)
        self.assertAlmostEqual(sample['view']['stage_x_um'],-400.)
        np.testing.assert_allclose(sample['view']['camera']['focal_point'],[-.4,-.02,0.])
        self.assertNotIn('pivot_x',sample['datasets']['scattering']['placement'])
        validate_saved_views(sample['saved_views'])
        before=deepcopy(sample);migrate_sample_frame(sample);self.assertEqual(sample,before)

    def test_ct_axis_survives_removal_of_the_last_swaxs_scan(self):
        from tomoswaxs.projects import Project
        app=self.app()
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);path=fixture(root)
            project=Project.create(root/'project','Axis persistence');identifier=project.add_sample(None,'Measured')
            async def run():
                await app.open_project_path(project.path)
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                mapping={**app._saxs_config['placement'],'axis_x_um':-45.,'axis_z_um':634.,'centre_x_um':3.,'centre_z_um':-7.}
                app.receive_saxs_selection(dict(scan=0,row=0,column=1,placement=mapping),app.state.sample_context)
                await app._saxs_task
                app.remove_saxs_scan(str(app.saxs_scans[0].path),app.state.sample_context)
                self.assertFalse(app.state.saxs_available)
                np.testing.assert_allclose(app.image_to_sample_matrix()[:3,3],[.045,0.,-.634])
                await app.open_project_path(project.path)
                self.assertFalse(app.state.saxs_available)
                np.testing.assert_allclose(app.image_to_sample_matrix()[:3,3],[.045,0.,-.634])
                self.assertEqual(app.project.sample(identifier)['settings']['sample_frame'],dict(axis_x_um=-45.,axis_z_um=634.,centre_x_um=3.,centre_z_um=-7.))
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                self.assertEqual(app._saxs_config['placement']['centre_x_um'],3.)
                self.assertEqual(app._saxs_config['placement']['centre_z_um'],-7.)
            asyncio.run(run())
