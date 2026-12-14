"""Project-only data entry points and command-line startup."""
import asyncio
from contextlib import redirect_stderr,redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,Mock

import numpy as np
import tifffile

from tomoswaxs.app import Demo,main
from tomoswaxs.projects import Project
from tomoswaxs.volume.source import import_tiff


class RequiredProjectChecks(unittest.TestCase):
    def test_sample_entry_points_reject_welcome_state_without_reading_data(self):
        app=Demo(restore_project=False,render_device='system');self.addCleanup(app.window.Finalize)
        app.open_volume_picker()
        self.assertFalse(app.state.show_volume_picker)
        self.assertIn('project first',app.state.project_error)
        app.state.volume_selection='/missing.tiff'
        with patch('tomoswaxs.project_workflow.import_tiff') as convert,patch('tomoswaxs.project_workflow.VolumeSource') as reader:
            asyncio.run(app.load_volume_selection())
            asyncio.run(app.load_sample(Path('/missing.tiff'),None,needs_import=True))
            convert.assert_not_called();reader.assert_not_called()
        self.assertIn('project first',app.state.volume_error)
        asyncio.run(app.attach_saxs([dict(path='/missing.h5')]))
        self.assertIn('project sample',app.state.saxs_error)
        self.assertFalse(app.state.has_sample)

    def test_constructor_rejects_sample_without_project(self):
        with self.assertRaisesRegex(ValueError,'requires a project'):Demo(volume=object())

    def test_cli_rejects_projectless_open_before_reading_or_converting(self):
        for args in (['--volume','/missing.zarr'],['--import-tiff','/missing.tiff','--output','/unused.zarr']):
            with self.subTest(args=args),patch('sys.argv',['tomoswaxs',*args]),patch('tomoswaxs.app.Demo') as app,patch('tomoswaxs.app.import_tiff') as convert,redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as result:main()
                self.assertEqual(result.exception.code,2)
                app.assert_not_called();convert.assert_not_called()

    def test_import_only_remains_available_without_project(self):
        with patch('sys.argv',['tomoswaxs','--import-tiff','input.tiff','--output','output.zarr','--import-only']),patch('tomoswaxs.app.import_tiff',return_value=Path('output.zarr')) as convert,patch('tomoswaxs.app.Demo') as app:
            main();convert.assert_called_once();app.assert_not_called()

    def test_cli_project_and_volume_add_a_project_member(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'input.tiff';tifffile.imwrite(source,np.ones((8,9,10),dtype=np.uint16),photometric='minisblack')
            image=import_tiff(source,root/'image.zarr',1)
            project=Project.create(root/'project','Experiment');created=[]
            def application(**kwargs):
                app=Demo(**kwargs);created.append(app);self.addCleanup(app.window.Finalize)
                app.server.start=Mock();return app
            with patch('sys.argv',['tomoswaxs','--project',str(project.path),'--volume',str(image),'--render-device','system']),patch('tomoswaxs.app.Demo',side_effect=application),redirect_stdout(StringIO()):main()
            saved=Project.load(project.path)
            self.assertEqual(len(saved.document['samples']),1)
            self.assertEqual(saved.dataset_path(saved.document['samples'][0]),image)
            created[0].server.start.assert_called_once()
