"""Crop presentation follows signed image-to-laboratory axis assignment."""
import unittest

import numpy as np

import test_volume_viewing as fixtures
from tomoswaxs.orientation import sample_rotation
from tomoswaxs.volume.viewing import array_source


class CropAxisChecks(unittest.TestCase):
    def test_signed_axes_dimensions_and_bounds_follow_assignment_without_rotation(self):
        fixture=fixtures.CropChecks();self.addCleanup(fixture.doCleanups)
        app=fixture.app()
        app.render_source=array_source(np.zeros((8,10,12),dtype=np.uint8),[.002,.003,.004],[-.01,-.02,-.03])
        crop=[[1,11],[2,9],[3,7]]
        app._render_spec=dict(crop=crop,level=0)
        app.publish_crop(app._render_spec)
        edges=np.asarray(app.crop_world_bounds(crop)).reshape(3,2)*1000
        for assignment in 'xyz':
            app.state.rotation_axis=assignment;app.sync_crop_axes()
            expected=sample_rotation(assignment)
            for row,vector in zip(app.state.crop_axis_controls,expected):
                i='xyz'.index(row['axis']);sign=row['sign']
                self.assertEqual(sign,vector[i]);self.assertEqual(abs(sign),1)
                n=app.state[f'crop_max_{row["axis"]}']
                origin=app.state.crop_origin_um[i];spacing=app.state.crop_spacing_um[i]
                displayed=(crop[i] if sign>0 else [n-crop[i][1],n-crop[i][0]])
                low=origin if sign>0 else -origin-n*spacing
                np.testing.assert_allclose(low+np.asarray(displayed)*spacing,np.sort(edges[i]*sign))
            self.assertEqual(app.volume_view_state()['crop'],crop)
            axes=app.state.crop_axis_controls
            for angle in (0,90,-37):
                app.state.angle=angle;app.sync_crop_axes()
                self.assertEqual(app.state.crop_axis_controls,axes)
        self.assertEqual(app.state.crop_axis_controls,[dict(label='X',axis='x',sign=1),
            dict(label='Y',axis='z',sign=1),dict(label='Z',axis='y',sign=-1)])
        self.assertEqual(app.state.render_target,'10×4×7 voxels')
