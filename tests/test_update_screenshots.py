"""Documentation replacement and capture-process ownership checks."""
import contextlib
import importlib.util
from io import StringIO
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch,MagicMock


SPEC=importlib.util.spec_from_file_location('update_screenshots',Path(__file__).parents[1]/'tools/update_screenshots.py')
tool=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(tool)


class ScreenshotToolChecks(unittest.TestCase):
    def test_presets_and_layouts_cover_the_existing_documentation_scenes(self):
        config=tool.load_presets(tool.PRESETS)
        self.assertEqual(config['viewport'],[1280,960])
        for name in tool.NAMES:
            layout=tool.scene_layout(config['scenes'][name]['layout'],1280,960)
            def leaves(node):
                return node['data']['views'] if node['type']=='leaf' else sum((leaves(n) for n in node['data']),[])
            ids=leaves(layout['grid']['root'])
            self.assertEqual(set(ids),set(layout['panels']))
            self.assertEqual(len(ids),len(set(ids)))
            self.assertEqual('slice' in ids,name=='slice')
            self.assertEqual('cake' in ids,name not in ('slice','endstation'))
            self.assertEqual('iq' in ids,name!='endstation')
        self.assertEqual(len(config['scenes']['swaxs']['pinned_x_um']),2)
        self.assertEqual(config['scenes']['export']['dialog'],'export')
        self.assertEqual(config['scenes']['sample-settings']['dialog'],'sample-settings')
        self.assertEqual(config['scenes']['endstation']['equipment'],'station')
        self.assertTrue(config['scenes']['stereo']['stereo'])
        self.assertEqual(config['scenes']['stereo']['stereo_foreground'],'clip')
        self.assertEqual(config['scenes']['stereo']['layout'],'closeup')
        self.assertEqual(config['scenes']['stereo']['camera_roll'],90)
        self.assertEqual(config['scenes']['stereo']['stereo_strength'],4)

    def test_replacement_updates_links_and_only_removes_known_predecessors(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);images=root/'docs/screenshots';images.mkdir(parents=True)
            output=root/'candidates';output.mkdir()
            for name in tool.NAMES:
                (output/tool.FILENAMES[name]).write_bytes(('new-'+name).encode())
                (images/f'20261201_{name}.png').write_bytes(b'old')
            (images/'unrelated.png').write_bytes(b'keep')
            (root/'README.md').write_text('![Overview](docs/screenshots/20261201_mainscreen.png)')
            index=root/'docs/screenshots.md'
            index.write_text('\n'.join(f'![{n}](screenshots/20261201_{n}.png)' for n in tool.NAMES))
            with patch.object(tool,'ROOT',root):tool.replace_docs(output)
            self.assertIn('docs/screenshots/01_mainscreen.png',(root/'README.md').read_text())
            for name in tool.NAMES:
                self.assertIn('screenshots/'+tool.FILENAMES[name],index.read_text())
                self.assertEqual((images/tool.FILENAMES[name]).read_bytes(),('new-'+name).encode())
                self.assertFalse((images/f'20261201_{name}.png').exists())
            self.assertEqual((images/'unrelated.png').read_bytes(),b'keep')

    def test_incomplete_candidates_leave_documentation_intact(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'docs').mkdir();(root/'README.md').write_text('unchanged')
            (root/'docs/screenshots.md').write_text('unchanged too');output=root/'candidate';output.mkdir()
            (output/tool.FILENAMES['mainscreen']).write_bytes(b'one scene only')
            with patch.object(tool,'ROOT',root),self.assertRaises(FileNotFoundError):tool.replace_docs(output)
            self.assertEqual((root/'README.md').read_text(),'unchanged')
            self.assertFalse((root/'docs/screenshots').exists())

    def test_owned_child_is_stopped_on_startup_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);process=MagicMock()
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            scans=[dict(path=str(root/'scan.h5'),metadata=str(root/'metadata.h5'))]
            with patch.object(tool,'input_paths',return_value=(root/'ct.ome.zarr',scans)),patch.object(tool.subprocess,'Popen',return_value=process),patch.object(tool,'wait_server',side_effect=RuntimeError('test startup failure')):
                with self.assertRaisesRegex(RuntimeError,'startup failure'):
                    tool.main(['--output',str(root/'captures'),'--port',str(port)])
            process.terminate.assert_called_once();process.wait.assert_called_once_with(timeout=15)

    def test_interactive_port_is_rejected_before_starting_any_process(self):
        with patch.object(tool.subprocess,'Popen') as start,contextlib.redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):tool.main(['--port','8080'])
        start.assert_not_called()
