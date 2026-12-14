"""Explicit in-memory sample for tests that exercise loaded-sample controls."""
import numpy as np
import tempfile
from pathlib import Path
from tomoswaxs.app import Demo as Application
from tomoswaxs.volume.viewing import array_source
from tomoswaxs.projects import Project


def Demo(*args,**kwargs):
    kwargs.setdefault('render_device','system')
    kwargs.setdefault('restore_project',False)
    directory=None
    if kwargs.get('project') is None:
        directory=tempfile.TemporaryDirectory(prefix='tomoswaxs-test-project-')
        kwargs['project']=Project.create(Path(directory.name)/'project','Test project')
    app=Application(*args,**kwargs)
    app._fixture_project_directory=directory
    if kwargs.get('volume') is None:
        app.active_sample_id=app.project.add_sample(None,'Test sample')
        app.volume=np.zeros((160,160,160),dtype=np.uint16)
        app.spacing=.02;app.origin=np.full(3,-1.59)
        app._empty_source=array_source(app.volume,app.spacing,app.origin)
        app.state.update(has_sample=True,has_volume=True,sample_name='Test sample')
        app.sync_volume_controls();app.set_image_data();app.reset_camera();app.sync_project();app.update_scene()
    return app
