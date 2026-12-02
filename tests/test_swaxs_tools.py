"""Measured curve comparisons and bounded, coverage-aware linked q maps."""
import asyncio
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import h5py
import numpy as np

import test_scattering_data as scattering_fixtures
from tomoswaxs.scattering.data import IntegratedScan,ONE

fixture=scattering_fixtures.fixture


class SwaxsToolChecks(unittest.TestCase):
    def app(self):
        fixtures=scattering_fixtures.WorkflowChecks();self.addCleanup(fixtures.doCleanups)
        return fixtures.app()

    def test_band_integral_exact_edges_missing_zero_negative_and_cancel(self):
        with tempfile.TemporaryDirectory() as root:
            path=fixture(root);scan=IntegratedScan(path)
            values,coverage=scan.band_map(.1,.3)
            expected=np.arange(12)*.3+10.15
            np.testing.assert_allclose(values.ravel(),expected)
            np.testing.assert_allclose(coverage,.5)
            values,coverage=scan.band_map(.225,.275)
            np.testing.assert_allclose(values.ravel(),(np.arange(12)*3+101.5)*.05)
            np.testing.assert_allclose(coverage,1)
            with h5py.File(path,'a') as f:
                f[ONE+'I'][0]=0;f[ONE+'I'][1]=-2;f[ONE+'I'][2,2]=np.nan
            values,_=scan.band_map(.2,.3)
            self.assertEqual(values[0,0],0)
            self.assertAlmostEqual(values[0,1],-.2)
            self.assertTrue(np.isnan(values[0,2]))
            self.assertIsNone(scan.band_map(.2,.3,cancel=lambda:True))
            for low,high in ((.1,.1),(.4,.5),(.25,.2),(np.nan,.3)):
                with self.assertRaises(ValueError):scan.band_map(low,high)

    def test_pin_current_visibility_removal_and_scope(self):
        with tempfile.TemporaryDirectory() as root:
            path=fixture(root);app=self.app()
            async def run():
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                context=app.state.sample_context
                app.pin_swaxs_curve(context)
                pin=app.state.swaxs_pins[0];curve=app.curve_figure.data[1];old_y=curve.y.copy()
                app.pin_swaxs_curve(context)
                self.assertEqual(len(app.state.swaxs_pins),1)
                app.receive_saxs_selection(dict(scan=0,row=2,column=3),context);await app._saxs_task
                np.testing.assert_array_equal(curve.y,old_y)
                self.assertIs(curve,app.curve_figure.data[1])
                self.assertFalse(np.array_equal(curve.y,app.signal[3],equal_nan=True))
                app.state.swaxs_show_current=False;app.current_curve_visibility()
                self.assertFalse(app.curve_figure.data[0].visible)
                self.assertNotEqual(app.curve_figure.data[1].visible,False)
                app.remove_swaxs_curve(pin['id'],'old-context')
                self.assertEqual(len(app.state.swaxs_pins),1)
                app.remove_swaxs_curve(pin['id'],context)
                self.assertEqual(len(app.curve_figure.data),1)
                app.pin_swaxs_curve(context);app.reset_swaxs_tools();app.update_plots()
                self.assertEqual(len(app.state.swaxs_pins),0)
                self.assertTrue(app.curve_figure.data[0].visible)
            asyncio.run(run())

    def test_map_tracks_selection_and_never_reads_cakes(self):
        with tempfile.TemporaryDirectory() as root:
            path=fixture(root);app=self.app()
            async def run():
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                scan=app.saxs_scans[0]
                with patch.object(scan,'read',side_effect=AssertionError('Map must not read cakes')):
                    app.open_swaxs_map(app.state.sample_context);await app._map_task
                self.assertEqual(app.band_figure.data[0].z.shape,(3,4))
                np.testing.assert_allclose(app.band_figure.data[0].y,[90,100,110])
                app.receive_saxs_selection(dict(scan=0,row=0,column=1),app.state.sample_context);await app._saxs_task
                np.testing.assert_allclose(app.band_figure.data[1].x,[scan.index.nominal_x_um[1]])
                np.testing.assert_allclose(app.band_figure.data[1].y,[90])
                self.assertEqual(app.state.saxs_column,1)
                app.set_swaxs_band(.22,.27,app.state.sample_context);await app._map_task
                self.assertEqual(app.curve_figure.layout.shapes[0].x0,.22)
                self.assertFalse(app.state.swaxs_map_loading)
                self.assertEqual(app.state.swaxs_map_error,'')
                app.set_swaxs_band(.3,.2,app.state.sample_context)
                self.assertIn('increasing',app.state.swaxs_map_error)
            asyncio.run(run())

    def test_registered_labels_follow_mapping_and_pin_visibility_is_explicit(self):
        with tempfile.TemporaryDirectory() as root:
            path=fixture(root);app=self.app()
            async def run():
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                context=app.state.sample_context;app.pin_swaxs_curve(context)
                pin=app.state.swaxs_pins[0];identifier=pin['id']
                self.assertNotIn('scan-',pin['label'])
                self.assertIn(path.name,pin['details'])
                self.assertAlmostEqual(float(pin['x']),app.state.beam_x,places=4)
                self.assertAlmostEqual(float(pin['y']),app.state.beam_y,places=4)
                original_y=app.curve_figure.data[1].y.copy()
                old_x,old_y=float(pin['x']),float(pin['y'])
                spec=dict(scan=app.state.saxs_scan,row=app.state.saxs_row,column=app.state.saxs_column,
                          placement={**app._saxs_config['placement'],'x_offset':100,'y_offset':50,'angle_offset':10})
                app.receive_saxs_selection(spec,context);await app._saxs_task
                pin=app.state.swaxs_pins[0]
                self.assertAlmostEqual(float(pin['x']),old_x+100,places=4)
                self.assertAlmostEqual(float(pin['y']),old_y+50,places=4)
                self.assertEqual(app.curve_figure.data[1].name,pin['label'])
                np.testing.assert_array_equal(app.curve_figure.data[1].y,original_y)
                app.set_swaxs_curve_visible(identifier,False,context)
                self.assertFalse(app.curve_figure.data[1].visible)
                app.state.swaxs_show_legend=False;app.current_curve_visibility()
                self.assertFalse(app.curve_figure.layout.showlegend)
                app.set_swaxs_curve_visible(identifier,True,context)
                self.assertTrue(app.curve_figure.data[1].visible)
                self.assertFalse(app.curve_figure.layout.showlegend)
            asyncio.run(run())

    def test_obsolete_map_read_cannot_install_in_new_sample(self):
        with tempfile.TemporaryDirectory() as root:
            path=fixture(root);app=self.app();entered=threading.Event();release=threading.Event()
            async def run():
                await app.attach_saxs([dict(path=str(path))]);await app._saxs_task
                original=app.saxs_scans[0].band_map
                def slow(*args):
                    entered.set();release.wait(3);return original(*args)
                with patch.object(app.saxs_scans[0],'band_map',side_effect=slow):
                    app.open_swaxs_map(app.state.sample_context)
                    self.assertTrue(await asyncio.to_thread(entered.wait,2))
                    app.reset_swaxs_tools();release.set();await app._map_task
                self.assertEqual(app.state.swaxs_map_scan,-1)
                self.assertEqual(app.band_figure.data[0].z.shape,(0,0))
            try:asyncio.run(run())
            finally:release.set()
