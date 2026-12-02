"""Image sizing, vector PDF, isolated VTK views and snapshot lifecycle."""
import asyncio
import base64
from copy import deepcopy
from io import BytesIO
import re
import threading
import unittest
from unittest.mock import patch

import numpy as np
import vtk
from PIL import Image

import test_slice_controls as fixtures
from tomoswaxs.exporting.images import ExportSize,png_resolution,plot_image,raster_pdf
from tomoswaxs.exporting.scene import SceneSnapshot,clone_prop
from tomoswaxs.volume.viewing import array_source


def options(**changes):
    return dict(width_mm=80,height_mm=60,dpi=96,font_pt=10,format='png',background='white',**changes)


class ImageExportChecks(unittest.TestCase):
    def app(self):
        fixture=fixtures.SliceControlChecks();self.addCleanup(fixture.doCleanups)
        app=fixture.app()
        values=np.zeros((48,48,48),dtype=np.uint16);values[8:40,12:36,10:38]=50000
        app.volume=values;app.origin=np.full(3,-.47);app.spacing=np.full(3,.02)
        app._empty_source=array_source(values,app.spacing,app.origin)
        app.sync_volume_controls();app.set_image_data();app.reset_camera();app.update_scene()
        return app

    def test_sizes_and_png_physical_resolution(self):
        size=ExportSize.parse(options());self.assertEqual(size.pixels,(302,227))
        buf=BytesIO();Image.new('RGB',(16,20)).save(buf,format='PNG')
        data=png_resolution(buf.getvalue(),300);image=Image.open(BytesIO(data))
        self.assertAlmostEqual(image.info['dpi'][0],300,places=1)
        self.assertEqual(png_resolution(data,600).count(b'pHYs'),1)
        for field,value in [('width_mm',float('nan')),('height_mm',0),('width_mm',1e7),('format','jpg')]:
            bad=options();bad[field]=value
            with self.assertRaises(ValueError):ExportSize.parse(bad)

    def test_plot_png_size_and_vector_pdf_keep_visibility_and_input(self):
        figure=dict(data=[dict(type='scatter',x=np.array([1.,2.,3.]),y=np.array([1.,4.,2.]),visible=True),
                          dict(type='scatter',x=[1,2],y=[20,30],visible=False)],layout={})
        layout=dict(layout=dict(xaxis=dict(range=[1,3]),font=dict(size=13.333),showlegend=False,
                                paper_bgcolor='white',plot_bgcolor='white'),styles=[])
        original=deepcopy(layout)
        opts=options();opts['dpi']=150
        data=plot_image(figure,layout,ExportSize.parse(opts))
        image=Image.open(BytesIO(data));self.assertEqual(image.size,(472,354))
        self.assertAlmostEqual(image.info['dpi'][0],150,places=1)
        opts['format']='pdf';pdf=plot_image(figure,layout,ExportSize.parse(opts))
        self.assertTrue(pdf.startswith(b'%PDF'))
        self.assertNotIn(b'/Subtype /Image',pdf,'Line plots should remain vector PDF content')
        self.assertEqual(layout,original)
        self.assertFalse(figure['data'][1]['visible'])

    def test_offscreen_volume_and_slice_leave_live_view_unchanged(self):
        app=self.app();app.slice_plan()
        app.state.volume_preview_mib=16
        size=ExportSize.parse(options())
        camera=app.renderer.GetActiveCamera()
        before=(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp(),app.window.GetSize(),app.renderer.GetBackground(),app.mapper.GetInput())
        for panel in ('volume','slice'):
            snapshot=SceneSnapshot(app,panel)
            async def render():return await asyncio.to_thread(snapshot.render,(302,227),size,threading.Event())
            data=asyncio.run(render());image=Image.open(BytesIO(data))
            self.assertEqual(image.size,(302,227))
            pixels=np.asarray(image)
            self.assertTrue(np.all(pixels[0,0]==255))
            self.assertGreater(np.count_nonzero(np.min(pixels,axis=2)<230),500)
            pdf=raster_pdf(data,size,panel);self.assertTrue(pdf.startswith(b'%PDF'))
            box=re.search(rb'/MediaBox\s*\[([^]]+)\]',pdf).group(1).split()
            self.assertAlmostEqual(float(box[2]),80/25.4*72,places=3)
        after=(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp(),app.window.GetSize(),app.renderer.GetBackground(),app.mapper.GetInput())
        self.assertEqual(before,after)

    def test_snapshot_colour_mapping_is_frozen_and_close_discards_snapshot(self):
        app=self.app();context=app.state.sample_context
        packet=app.open_image_export('volume',{},context);self.assertNotIn('error',packet)
        token=packet['token'];scene=app._image_exports[token]['scene']
        colour=scene.volume.GetProperty().GetRGBTransferFunction().GetColor(50000)
        app.colors.RemoveAllPoints();app.colors.AddRGBPoint(0,1,0,0)
        self.assertEqual(scene.volume.GetProperty().GetRGBTransferFunction().GetColor(50000),colour)
        app.close_image_export(token);self.assertNotIn(token,app._image_exports)
        self.assertIn('error',asyncio.run(app.render_image_export(token,options())))
        self.assertIn('error',app.open_image_export('volume',{},'old-context'))

    def test_requested_pixel_pitch_selects_detail_within_budget(self):
        app=self.app();app.state.volume_preview_mib=16
        scene=SceneSnapshot(app,'volume')
        levels=[dict(level=i,spacing=(.02*2**i,)*3,fits=True) for i in range(5)]
        with patch.object(scene.source,'level_options',return_value=levels) as choices:
            low=scene.volume_plan((32,32));high=scene.volume_plan((4096,4096))
        self.assertGreater(low[1],high[1])
        self.assertEqual(choices.call_args.args[0],16)
        app.slice_plan();plane=SceneSnapshot(app,'slice')
        coarse=plane.plane_plan((32,32));fine=plane.plane_plan((4096,4096))
        self.assertGreater(coarse['spacing'],fine['spacing'])
        self.assertLessEqual(np.prod(fine['shape'])*4,16*1024**2)

    def test_equipment_caption_properties_are_isolated(self):
        label=vtk.vtkCaptionActor2D();label.SetCaption('Detector');label.SetAttachmentPoint(1,2,3)
        label.GetTextActor().SetTextScaleModeToNone()
        label.GetCaptionTextProperty().SetColor(.9,.95,1);label.GetCaptionTextProperty().SetFontSize(15)
        copied=clone_prop(label)
        self.assertEqual(copied.GetCaption(),'Detector')
        self.assertEqual(copied.GetAttachmentPoint(),(1,2,3))
        self.assertEqual(copied.GetTextActor().GetTextScaleMode(),label.GetTextActor().GetTextScaleMode())
        copied.GetCaptionTextProperty().SetColor(0,0,0);copied.GetCaptionTextProperty().SetFontSize(30)
        self.assertEqual(label.GetCaptionTextProperty().GetColor(),(.9,.95,1))
        self.assertEqual(label.GetCaptionTextProperty().GetFontSize(),15)
