"""Registration sources, immutable originals and queued restoration."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

import h5py
import test_registration as fixtures
import test_scattering_data as scattering_fixtures
from tomoswaxs.scattering.provenance import record_originals, tags, restore_originals
from tomoswaxs.scattering.workflow import SaxsWorkflow
from tomoswaxs.scattering.registration import initial_placement


class ProvenanceChecks(unittest.TestCase):
    def mapping(self,folder):
        scan=fixtures.RegistrationChecks().scan(folder)
        mapping=SaxsWorkflow.validate_saxs_placement(initial_placement([scan]))
        return scan,mapping

    def test_file_sources_and_supplied_overrides_are_distinguished(self):
        with tempfile.TemporaryDirectory() as folder:
            scan,mapping=self.mapping(folder)
            record_originals(mapping,[scan],'z')
            labels,edited=tags(mapping,'z')
            self.assertFalse(edited)
            self.assertEqual(labels['motor.tab_x.reference']['label'],'File')
            self.assertIn('/entry/instrument/start_positioners/tab_x',labels['motor.tab_x.reference']['tooltip'])
            self.assertEqual(labels['motor.tab_x.x']['label'],'Supplied')
            self.assertEqual(labels['x_origin']['label'],'Estimated')
            self.assertEqual(labels['y_origin']['label'],'File')
            self.assertEqual(labels['rotation_axis']['label'],'Supplied')
            del mapping['provenance']
            mapping['motors'][0]['reference']+=1
            record_originals(mapping,[scan],'z')
            self.assertEqual(tags(mapping,'z')[0]['motor.tab_x.reference']['label'],'Supplied')

    def test_legacy_provenance_is_concise_without_rewriting_originals(self):
        with tempfile.TemporaryDirectory() as folder:
            scan,mapping=self.mapping(folder)
            record_originals(mapping,[scan],'z')
            entry=mapping['provenance']['fields']['motor.tab_x.reference']
            entry['detail']=f'{folder}/Metadata CT/Radiographs.h5 :: /entry/instrument/start_positioners/tab_x'
            mapping['provenance']['fields']['axis_x_um']['detail']='Provisional CT–SWAXS rigid registration: reflected 130° comparison and fitted translation (515.4384098900632, 372.84795151360424) µm, rewritten as a rotation-axis location. Not an independent mechanical-axis measurement.'
            snapshot=deepcopy(mapping['provenance'])
            labels,_=tags(mapping,'z')
            tip=labels['motor.tab_x.reference']['tooltip']
            self.assertEqual(tip,'File: Radiographs.h5 :: /entry/instrument/start_positioners/tab_x')
            self.assertNotIn(folder,tip)
            self.assertNotIn('Original:',tip)
            self.assertEqual(labels['axis_x_um']['tooltip'],'Supplied: Provisional CT–SWAXS fit (reflected, 130°).')
            self.assertTrue(all(len(item['tooltip'])<180 for item in labels.values()))
            mapping['axis_x_um']=1
            self.assertIn('Original: 0',tags(mapping,'z')[0]['axis_x_um']['tooltip'])
            self.assertEqual(mapping['provenance'],snapshot)

    def test_originals_survive_edits_validation_json_and_reopening(self):
        with tempfile.TemporaryDirectory() as folder:
            scan,mapping=self.mapping(folder)
            record_originals(mapping,[scan],'z')
            original=deepcopy(mapping);snapshot=deepcopy(mapping['provenance'])
            mapping['axis_x_um']=123.456;mapping['motors'][0]['x']=-1
            mapping['sample_reflect_x']=True;mapping['centre_source']='User-supplied specimen centre'
            labels,edited=tags(mapping,'x')
            self.assertTrue(edited)
            for key in ('axis_x_um','motor.tab_x.x','sample_reflect_x','rotation_axis'):
                self.assertEqual(labels[key]['label'],'Edited')
                self.assertIn('Original:',labels[key]['tooltip'])
            reopened=SaxsWorkflow.validate_saxs_placement(json.loads(json.dumps(mapping)))
            record_originals(reopened,[scan],'x')
            self.assertEqual(reopened['provenance'],snapshot)
            restored,axis=restore_originals(reopened)
            self.assertEqual(axis,'z');self.assertEqual(restored,original)
            self.assertFalse(tags(restored,axis)[1])

    def test_documented_reference_values_have_their_specific_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)/'Bamboo'/'ABS';root.mkdir(parents=True)
            scan=fixtures.RegistrationChecks().scan(root)
            reference=dict(tab_x=-2.97059,tab_y=-36.7157025,swaxs_x=-.2487,swaxs_y=-5.85325,tomo_xf=1.304495,tomo_zf=-.48242)
            (root/'Metadata_CT').mkdir()
            with h5py.File(root/'Metadata_CT'/'Radiographs.h5','w') as f:
                for key,value in reference.items():f['entry/instrument/start_positioners/'+key]=value
            mapping=SaxsWorkflow.validate_saxs_placement(initial_placement([scan]))
            mapping['reference_x_um']=296.453440481
            record_originals(mapping,[scan],'z')
            labels,_=tags(mapping,'z')
            for key in ('axis_x_um','axis_z_um','centre_x_um','centre_z_um','reference_x_um','sample_to_stage_deg','sample_reflect_x'):
                self.assertEqual(labels[key]['label'],'Estimated',key)
            self.assertEqual(labels['beam_shift_x_um']['label'],'Supplied')
            self.assertIn('1454',labels['beam_shift_x_um']['tooltip'])
            self.assertIn('Radiographs.h5',labels['motor.tab_x.reference']['tooltip'])

    def test_queued_restore_updates_pose_and_persists_originals(self):
        fixtures=scattering_fixtures.WorkflowChecks();app=fixtures.app()
        self.addCleanup(fixtures.doCleanups)
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                path=scattering_fixtures.fixture(folder)
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                original=deepcopy(app._saxs_config['placement'])
                context=app.state.sample_context
                selection=dict(scan=app.state.saxs_scan,row=app.state.saxs_row,column=app.state.saxs_column)
                app.receive_saxs_selection(dict(**selection,placement=dict(axis_x_um=42,reference_x_um=17,sample_reflect_x=True)),context)
                await app._saxs_task
                app.state.rotation_axis='x' if app.state.rotation_axis!='x' else 'z'
                app.publish_registration_tags()
                self.assertTrue(app.state.saxs_registration_edited)
                app.receive_saxs_selection(dict(restore_registration=True),'obsolete-context')
                self.assertEqual(app._saxs_config['placement']['axis_x_um'],42)
                app.receive_saxs_selection(dict(restore_registration=True),context)
                await app._saxs_task
                self.assertEqual(app._saxs_config['placement'],original)
                self.assertFalse(app.state.saxs_registration_edited)
                self.assertEqual(app.state.rotation_axis,original['provenance']['fields']['rotation_axis']['original'])
                persisted=app.project.sample(app.active_sample_id)['datasets']['scattering']['placement']
                self.assertEqual(persisted,original)
                await app.attach_saxs([dict(path=str(path))],deepcopy(app._saxs_config));await app._saxs_task
                self.assertEqual(app._saxs_config['placement']['provenance'],original['provenance'])
        asyncio.run(run())
