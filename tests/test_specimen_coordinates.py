"""Specimen-relative coordinates share the physical pose and preserve acquired frames."""
from types import SimpleNamespace
import unittest
import numpy as np
from tomoswaxs.orientation import sample_rotation
from tomoswaxs.scattering.registration import (migrate_registration,stack_rows,measurement_pose,
    image_to_sample,measurement_x_grid,transverse_positions)
from tomoswaxs.scattering.map_coordinates import map_grid


class SpecimenCoordinateChecks(unittest.TestCase):
    def test_relative_x_equals_beam_minus_transformed_specimen_centre(self):
        x=np.array([-100.,0.,100.]);theta=np.array([0.,45.,90.,180.])
        index=SimpleNamespace(nominal_x_um=x,nominal_angles=theta,y_um=np.full(12,30.),shape=(4,3),frame=lambda r,c:r*3+c)
        scan=SimpleNamespace(index=index,start_positioners=dict(tab_x=0.,tab_y=0.,swaxs_x=0.,swaxs_y=0.,tomo_xf=.01,tomo_zf=-.02))
        mapping=migrate_registration(dict(model='stack',motors=stack_rows({}),x_offset=10.,y_offset=0.,camera_x=0.,camera_y=0.))
        mapping.update(axis_x_um=-45.,axis_z_um=635.,centre_x_um=7.,centre_z_um=-12.,
                       sample_to_stage_deg=-130.,sample_reflect_x=True,angle_sign=-1.)
        coordinates=measurement_x_grid(scan,mapping,'sample')
        aligned=np.array([7.,0.,-12.])/1000
        image=sample_rotation('z').T@aligned
        sample=image_to_sample(mapping,'z')@np.r_[image,1.]
        for row in range(4):
            for col in range(3):
                lab=measurement_pose(scan,mapping,row,col)@sample
                self.assertAlmostEqual(coordinates[row,col],-lab[0]*1000,places=10)
        np.testing.assert_array_equal(measurement_x_grid(scan,mapping,'motor'),np.tile(x,(4,1)))
        lower,_=transverse_positions(scan,mapping)
        np.testing.assert_array_equal(measurement_x_grid(scan,mapping,'stage'),-lower.reshape(4,3))
        self.assertGreater(float(np.ptp(coordinates[:,1])),500.)

    def test_map_row_shifts_preserve_values_coverage_and_original_indices(self):
        coordinates=np.array([[-5.,0.,5.],[0.,5.,10.]])
        values=np.array([[10.,11.,12.],[20.,21.,22.]])
        coverage=np.array([[1.,.5,0.],[1.,1.,1.]])
        x,shown,covered,columns=map_grid(coordinates,values,coverage)
        np.testing.assert_array_equal(x,[-5,0,5,10])
        np.testing.assert_allclose(shown,[[10,11,12,np.nan],[np.nan,20,21,22]],equal_nan=True)
        self.assertEqual(columns,[[0,1,2,-1],[-1,0,1,2]])
        self.assertEqual(covered[0,1],.5);self.assertEqual(covered[0,2],0.)
        x,shown,_,columns=map_grid(coordinates[:,::-1],values[:,::-1],coverage[:,::-1])
        self.assertEqual(columns,[[2,1,0,-1],[-1,2,1,0]])
        np.testing.assert_allclose(shown,[[10,11,12,np.nan],[np.nan,20,21,22]],equal_nan=True)

    def test_common_grid_reuses_original_buffers_and_rejects_collapsed_mapping(self):
        coordinates=np.array([[5.,0.,-5.],[5.,0.,-5.]])
        values=np.ones((2,3));coverage=values.copy()
        _,shown,covered,columns=map_grid(coordinates,values,coverage)
        self.assertIs(shown,values);self.assertIs(covered,coverage);self.assertEqual(columns,[])
        with self.assertRaisesRegex(ValueError,'monotonically'):
            map_grid(np.zeros((2,3)),values,coverage)
