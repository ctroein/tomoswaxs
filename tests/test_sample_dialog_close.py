"""Manage samples discards name drafts on every dialog dismissal."""
from pathlib import Path
import tempfile
import unittest
import uuid

from trame.app import get_server

from tomoswaxs.projects import Project
from tomoswaxs.sample_management import SampleManagement


class SampleDialogCloseChecks(unittest.TestCase):
    def app(self):
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        app=SampleManagement();app.server=get_server('sample-dismiss-'+uuid.uuid4().hex,client_type='vue3');app.state=app.server.state
        app.project=Project.create(Path(directory.name)/'project','Experiment')
        app.active_sample_id=app.project.add_sample(None,'Active sample')
        selected=app.project.add_sample(None,'Selected sample')
        app.volume_source=None;app.saxs_scans=[]
        app.state.update(volume_loading=False,managed_sample_choice=selected,managed_sample_name='',show_samples=True)
        app.sync_sample_manager();app.sync_project=app.sync_sample_manager
        return app,selected

    def test_close_discards_without_renaming_and_preserves_selection(self):
        app,selected=self.app()
        app.state.managed_sample_name='Unconfirmed edit'
        app.close_samples_dialog()
        self.assertEqual(app.state.managed_sample_name,'Selected sample')
        self.assertEqual(app.project.sample(selected)['name'],'Selected sample')
        self.assertEqual(app.state.managed_sample_choice,selected)
        self.assertFalse(app.state.show_samples)

    def test_model_dismissal_discards_only_edits_after_last_explicit_rename(self):
        app,selected=self.app()
        app.state.managed_sample_name='Committed name';app.rename_managed_sample()
        app.state.managed_sample_name='Later draft'
        app.close_samples_dialog(True)
        self.assertEqual(app.state.managed_sample_name,'Later draft')
        app.close_samples_dialog(False)
        self.assertEqual(app.state.managed_sample_name,'Committed name')
        self.assertEqual(app.project.sample(selected)['name'],'Committed name')

    def test_close_after_project_is_gone_clears_the_draft(self):
        app,_=self.app();app.project=None;app.state.managed_sample_name='Unconfirmed'
        app.close_samples_dialog(False)
        self.assertEqual(app.state.managed_sample_name,'')
        self.assertFalse(app.state.show_samples)
