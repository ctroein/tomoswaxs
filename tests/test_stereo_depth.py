"""Sparse opacity support and geometric clipping used by the stereo limiter."""
import unittest

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk

from tomoswaxs.volume.detail import box_planes
from tomoswaxs.stereo_depth import MaterialDepths, opacity_mask, opacity_signature


class MaterialDepthChecks(unittest.TestCase):
    def test_exact_zero_negative_values_and_faint_opacity(self):
        transfer=vtk.vtkPiecewiseFunction()
        transfer.AddPoint(-10,0);transfer.AddPoint(-5,0);transfer.AddPoint(0,1e-12)
        values=np.array([-20.,-10.,-5.,-4.999,0.,10.,np.nan])
        np.testing.assert_array_equal(opacity_mask(values,opacity_signature(transfer)),
                                      [False,False,False,True,True,True,False])
        transfer.ClampingOff()
        self.assertFalse(opacity_mask(values,opacity_signature(transfer))[-2])

    def test_empty_space_inside_occupied_block_cannot_set_depth(self):
        values=np.zeros((10,10,10),dtype=np.uint16)
        values[1,1,1]=100;values[7,7,7]=100
        image=vtk.vtkImageData();image.SetDimensions(10,10,10)
        image.GetPointData().SetScalars(numpy_to_vtk(values.ravel(),deep=True))
        transfer=vtk.vtkPiecewiseFunction();transfer.AddPoint(0,0);transfer.AddPoint(100,.1)
        material=MaterialDepths(image,opacity_signature(transfer))
        crop=[0,9,0,9,0,9]
        planes=box_planes([6,9,0,9,0,9])
        depths=material.depth_range(planes,crop,np.zeros(3),np.array([0.,0.,1.]))
        np.testing.assert_allclose(depths,[6,8],atol=1e-9)
        # A nearby plane intersects the block but neither voxel's support.
        self.assertIsNone(material.depth_range(box_planes([3,5,0,9,0,9]),crop,np.zeros(3),np.array([0.,0.,1.])))
        # Crop and depth-plane changes must invalidate the last query.
        np.testing.assert_allclose(material.depth_range(planes,[0,9,0,9,6.5,7.5],np.zeros(3),np.array([0.,0.,1.])),[6.5,7.5],atol=1e-9)
