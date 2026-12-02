"""Choose SWAXS browsing locations from the active sample's source files."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from tomoswaxs.scattering.workflow import SaxsWorkflow


class SaxsPickerChecks(unittest.TestCase):
    def test_selected_swaxs_then_original_ct_then_current_ct(self):
        with TemporaryDirectory() as root:
            root=Path(root)
            for name in ('original','converted','scan-a','scan-b'):(root/name).mkdir()
            app=SimpleNamespace(_saxs_config=None,project=None,
                state=SimpleNamespace(saxs_scan=1,volume_directory=str(root)),
                volume_source=SimpleNamespace(path=root/'converted/image.ome.zarr',import_source=str(root/'original/recon.h5')))
            choose=lambda:SaxsWorkflow.saxs_picker_directory(app)
            self.assertEqual(choose(),root/'original')
            app._saxs_config={'scans':[{'path':str(root/'scan-a/a.h5')},{'path':str(root/'scan-b/b.h5')}]}
            self.assertEqual(choose(),root/'scan-b')
            (root/'scan-b').rmdir()
            self.assertEqual(choose(),root/'scan-a')
            app._saxs_config=None;(root/'original').rmdir()
            self.assertEqual(choose(),root/'converted')

    def test_remote_ct_and_logical_symlink_path(self):
        with TemporaryDirectory() as root:
            root=Path(root);(root/'actual').mkdir();(root/'linked').symlink_to(root/'actual',target_is_directory=True)
            app=SimpleNamespace(_saxs_config={'scans':[{'path':str(root/'linked/scan.h5')}]},
                project=SimpleNamespace(root=root),state=SimpleNamespace(saxs_scan=0,volume_directory='/'),
                volume_source=SimpleNamespace(path='https://example.org/image.ome.zarr'))
            self.assertEqual(SaxsWorkflow.saxs_picker_directory(app),root/'linked')
            app._saxs_config=None
            self.assertEqual(SaxsWorkflow.saxs_picker_directory(app),root)
