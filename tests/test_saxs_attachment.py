"""Adding individual SWAXS files retains the existing experiment scans."""
import asyncio
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import numpy as np

import test_scattering_data as fixtures
from tomoswaxs.projects import Project


class SaxsAttachmentChecks(unittest.TestCase):
    def app(self):
        fixture=fixtures.WorkflowChecks();self.addCleanup(fixture.doCleanups)
        return fixture.app()

    def test_add_one_at_a_time_preserves_selection_registration_pins_and_project(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);first=fixtures.fixture(root);second=fixtures.fixture(root,136,-1.9)
            app=self.app();project=Project.create(root/'project','Experiment');identifier=project.add_sample(None,'Sample')
            async def run():
                await app.open_project_path(project.path)
                await app.attach_saxs_path(first);await app._saxs_task
                app.receive_saxs_selection(dict(scan=0,row=0,column=1,placement={'reference_x_um':42.}),app.state.sample_context)
                await app._saxs_task
                app.pin_swaxs_curve(app.state.sample_context)
                pinned=app.curve_figure.data[1].y.copy();pin_id=app.state.swaxs_pins[0]['id']
                app.state.swaxs_show_current=False
                await app.attach_saxs_path(second);await app._saxs_task
                self.assertEqual([s.name for s in app.saxs_scans],['scan-0135','scan-0136'])
                self.assertEqual(app._saxs_config['selection'],dict(scan=0,row=0,column=1))
                self.assertEqual(app._saxs_config['placement']['reference_x_um'],42.)
                self.assertEqual(app.state.swaxs_pins[0]['id'],pin_id)
                np.testing.assert_array_equal(app.curve_figure.data[1].y,pinned)
                self.assertFalse(app.curve_figure.data[0].visible)
                self.assertEqual(len(app.state.sample_sources),4)
                # Reopening a file or loading its whole directory is idempotent.
                await app.attach_saxs_path(first);await app._saxs_task
                await app.attach_saxs_path(root);await app._saxs_task
                self.assertEqual(len(app.saxs_scans),2)
                saved=Project.load(project.path).sample(identifier)['datasets']['scattering']
                self.assertEqual(len(saved['scans']),2)
                await app.open_project_path(project.path)
                await app._saxs_attach_task;await app._saxs_task
                self.assertEqual(len(app.saxs_scans),2)
            asyncio.run(run())

    def test_failed_addition_keeps_existing_sources_and_selection(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);first=fixtures.fixture(root);app=self.app()
            async def run():
                await app.attach_saxs_path(first);await app._saxs_task
                previous=deepcopy(app._saxs_config);scan=app.saxs_scans[0]
                with self.assertLogs('tomoswaxs.scattering.workflow',level='ERROR'):
                    await app.attach_saxs_path(root/'missing_eiger_integrated.h5')
                self.assertEqual(app._saxs_config,previous)
                self.assertIs(app.saxs_scans[0],scan)
                self.assertIn('FileNotFoundError',app.state.saxs_error)
            asyncio.run(run())
