"""Removing scan references preserves files, remaining scans and selection identity."""
import asyncio
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import test_scattering_data as fixtures
from tomoswaxs.projects import Project


class SaxsRemovalChecks(unittest.TestCase):
    def app(self):
        fixture=fixtures.WorkflowChecks();self.addCleanup(fixture.doCleanups)
        return fixture.app()

    def test_remove_other_active_and_last_scan_with_persistence(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);paths=[fixtures.fixture(root,n) for n in (135,136,137)]
            app=self.app();project=Project.create(root/'project','Experiment');identifier=project.add_sample(None,'Sample')
            async def run():
                await app.open_project_path(project.path)
                await app.attach_saxs_path(root);await app._saxs_task
                app.receive_saxs_selection(dict(scan=2,row=0,column=1),app.state.sample_context);await app._saxs_task
                expected=app.signal[3].copy();app.pin_swaxs_curve(app.state.sample_context)
                old_context=app.state.sample_context
                app.remove_saxs_scan(str(paths[0]),old_context);await app._saxs_task
                self.assertEqual([s.name for s in app.saxs_scans],['scan-0136','scan-0137'])
                self.assertEqual(app.state.saxs_scan,1)
                np.testing.assert_array_equal(app.signal[3],expected)
                self.assertEqual(app.state.swaxs_pins[0]['selection'],[1,0,1])
                self.assertEqual(len(app.state.sample_sources),4)
                # The old scan-index mapping must not accept queued selections/removals.
                app.receive_saxs_selection(dict(scan=0,row=1,column=0),old_context)
                app.remove_saxs_scan(str(paths[1]),old_context)
                self.assertEqual(len(app.saxs_scans),2);self.assertEqual(app.state.saxs_scan,1)
                app.remove_saxs_scan(str(paths[2]),app.state.sample_context);await app._saxs_task
                self.assertEqual(app.saxs_scans[0].name,'scan-0136')
                self.assertEqual(app.state.saxs_scan,0);self.assertEqual(app.state.swaxs_pins,[])
                saved=Project.load(project.path).sample(identifier)['datasets']['scattering']
                self.assertEqual(len(saved['scans']),1)
                app.remove_saxs_scan(str(paths[1]),app.state.sample_context)
                self.assertFalse(app.state.saxs_available);self.assertEqual(app.signal_kind,'none')
                self.assertEqual(app.state.saxs_sources,[]);self.assertEqual(app.state.sample_sources,[])
                self.assertFalse(app.beam.GetVisibility())
                self.assertEqual(Project.load(project.path).sample(identifier)['datasets']['scattering']['kind'],'none')
                await app.open_project_path(project.path)
                self.assertEqual(app.saxs_scans,[])
                self.assertTrue(all(path.is_file() for path in paths))
                self.assertTrue(all((root/'Metadata'/f'scan-{n:04}.h5').is_file() for n in (135,136,137)))
            asyncio.run(run())

    def test_failed_manifest_save_keeps_scan_and_reports_error(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);path=fixtures.fixture(root);app=self.app()
            project=Project.create(root/'project','Experiment');project.add_sample(None,'Sample')
            async def run():
                await app.open_project_path(project.path)
                await app.attach_saxs_path(path);await app._saxs_task
                previous=deepcopy(app._saxs_config);context=app.state.sample_context
                with patch.object(app.project,'update_sample',side_effect=OSError('Read-only project')),self.assertLogs('tomoswaxs.scattering.workflow',level='ERROR'):
                    app.remove_saxs_scan(str(path),context)
                self.assertEqual(app._saxs_config,previous);self.assertEqual(len(app.saxs_scans),1)
                self.assertEqual(app.state.sample_context,context)
                self.assertIn('Read-only project',app.state.sample_settings_notice)
            asyncio.run(run())

    def test_standalone_removal_is_retained_and_scan_can_be_added_again(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);path=fixtures.fixture(root);app=self.app()
            async def run():
                await app.attach_saxs_path(path);await app._saxs_task
                ct=app.render_source
                app.remove_saxs_scan(str(path),app.state.sample_context)
                self.assertEqual(app.scattering_record()['kind'],'none')
                self.assertIs(app.render_source,ct)
                self.assertTrue(app.state.has_volume)
                await app.attach_saxs_path(path);await app._saxs_task
                self.assertTrue(app.state.saxs_available)
                self.assertEqual(len(app.saxs_scans),1)
            asyncio.run(run())
