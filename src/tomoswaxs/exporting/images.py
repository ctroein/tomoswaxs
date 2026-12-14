"""Per-request image export snapshots, independent of the live viewers."""
import asyncio
import base64
from copy import deepcopy
from dataclasses import dataclass
from io import BytesIO
import logging
import math
import struct
import threading
import uuid
import zlib

PLOT_PANELS={'iq':'curve_figure','cake':'cake_figure','qmap':'band_figure','tomography':'tomo_figure'}
PANELS={'volume':'µCT volume','slice':'Slice','iq':'SWAXS 1D','cake':'SWAXS cake','qmap':'SWAXS q-band map','tomography':'SWAXS tomography'}


@dataclass(frozen=True)
class ExportSize:
    width_mm:float
    height_mm:float
    dpi:float
    font_pt:float
    background:str
    format:str

    @classmethod
    def parse(cls,values):
        numbers=[float(values[k]) for k in ('width_mm','height_mm','dpi','font_pt')]
        if not all(math.isfinite(n) and n>0 for n in numbers):raise ValueError('Enter positive image dimensions, resolution and text size.')
        result=cls(*numbers,values['background'],values['format'])
        if result.dpi>2400:raise ValueError('Choose a resolution up to 2400 dpi.')
        if result.background not in ('current','white') or result.format not in ('png','pdf'):raise ValueError('Choose PNG or PDF and an available background.')
        w,h=result.pixels
        if min(w,h)<16 or max(w,h)>16384 or w*h>64_000_000:raise ValueError('Choose dimensions from 16 to 16384 pixels per side, up to 64 million pixels in total.')
        if not 4<=result.font_pt<=72:raise ValueError('Choose a text size from 4 to 72 points.')
        return result

    @property
    def pixels(self):return tuple(round(mm/25.4*self.dpi) for mm in (self.width_mm,self.height_mm))

    @property
    def logical(self):return tuple(mm/25.4*96 for mm in (self.width_mm,self.height_mm))


def png_resolution(data,dpi):
    """Set PNG physical size without decompressing or resampling the image."""
    if data[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError('The renderer did not produce a PNG image.')
    ppm=round(dpi/0.0254);payload=b'pHYs'+struct.pack('>IIB',ppm,ppm,1)
    chunk=struct.pack('>I',9)+payload+struct.pack('>I',zlib.crc32(payload)&0xffffffff)
    result=data[:8];offset=8
    while offset<len(data):
        length=struct.unpack('>I',data[offset:offset+4])[0];end=offset+length+12
        kind=data[offset+4:offset+8]
        if kind!=b'pHYs':result+=data[offset:end]
        if kind==b'IHDR':result+=chunk
        offset=end
    return result


def raster_pdf(png,size,title):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    out=BytesIO();w,h=(mm*72/25.4 for mm in (size.width_mm,size.height_mm))
    canvas=Canvas(out,pagesize=(w,h),pageCompression=1)
    canvas.setTitle(title);canvas.drawImage(ImageReader(BytesIO(png)),0,0,width=w,height=h,mask='auto')
    canvas.showPage();canvas.save();return out.getvalue()


def plot_image(figure,layout,size,preview=False):
    import plotly.io as pio
    copy=deepcopy(figure)
    copy['layout']=deepcopy(layout['layout'])
    for trace,style in zip(copy['data'],layout.get('styles',[])):
        for key in ('line','marker','colorbar','textfont','legendgrouptitle'):
            if key in style:trace[key]=deepcopy(style[key])
    copy['layout'].update(width=size.logical[0],height=size.logical[1],autosize=False)
    fmt='png' if preview else size.format
    scale=(1000/max(size.logical) if preview else size.dpi/96) if fmt=='png' else 1
    data=pio.to_image(copy,format=fmt,width=size.logical[0],height=size.logical[1],scale=scale,validate=False)
    if fmt=='png' and not preview:
        from PIL import Image
        image=Image.open(BytesIO(data))
        if image.size!=size.pixels:
            out=BytesIO();image.resize(size.pixels,Image.Resampling.LANCZOS).save(out,format='PNG');data=out.getvalue()
    return png_resolution(data,size.dpi) if fmt=='png' else data


class ImageExports:
    def init_image_exports(self):
        self._image_exports={}
        self.server.controller.trigger('nim_export_open')(self.open_image_export)
        self.server.controller.trigger('nim_export_render')(self.render_image_export)
        self.server.controller.trigger('nim_export_close')(self.close_image_export)
        self.server.controller.on_server_exited.add(self.close_image_exports)

    def open_image_export(self,panel,view,context):
        if context!=self.state.sample_context:return dict(error='The sample changed. Open Export image again.')
        try:
            if panel not in PANELS:raise ValueError('This panel has no image export.')
            if self.state.volume_loading:raise ValueError('Wait for the sample to finish loading.')
            if panel in PLOT_PANELS:
                if not self.state.saxs_available:raise ValueError('Load SWAXS data before exporting this plot.')
                snapshot=deepcopy(getattr(self,PLOT_PANELS[panel]).to_plotly_json())
                if len(view.get('visible',[]))!=len(snapshot['data']):raise ValueError('The curves changed. Open Export image again.')
                for trace,visible in zip(snapshot['data'],view['visible']):
                    if visible in (True,False,'legendonly'):trace['visible']=visible
                snapshot['layout']=deepcopy(view['layout'])
                scene=None
            else:
                if not self.state.has_volume and not (panel=='volume' and self.state.beamline_visible):raise ValueError('Open a sample before exporting this view.')
                from .scene import SceneSnapshot
                scene=SceneSnapshot(self,panel)
                snapshot=None
            # Bound retained snapshots, including dialogs abandoned by a client.
            while len(self._image_exports)>=3:self.close_image_export(next(iter(self._image_exports)))
            token=uuid.uuid4().hex
            self._image_exports[token]=dict(panel=panel,figure=snapshot,scene=scene,cancel=threading.Event(),lock=asyncio.Lock())
            return dict(token=token,title=PANELS[panel],sample=self.state.sample_name)
        except Exception as error:
            logging.getLogger(__name__).exception('Could not snapshot panel for export')
            return dict(error=str(error))

    async def render_image_export(self,token,options,layout=None,preview=True):
        job=self._image_exports.get(token)
        if job is None:return dict(error='The export has closed. Open Export image again.')
        try:
            size=ExportSize.parse(options)
            async with job['lock']:
                if job['cancel'].is_set():return dict(error='Export closed.')
                if job['figure'] is not None:
                    # Styling/layout comes from the captured browser view; dense
                    # measured arrays remain on the host throughout export.
                    data=await asyncio.to_thread(plot_image,job['figure'],layout,size,preview)
                else:
                    dimensions=size.pixels
                    if preview:
                        factor=min(1.,1000/max(dimensions))
                        dimensions=tuple(max(1,round(n*factor)) for n in dimensions)
                    png=await asyncio.to_thread(job['scene'].render,dimensions,size,job['cancel'])
                    data=png if preview or size.format=='png' else await asyncio.to_thread(raster_pdf,png,size,PANELS[job['panel']])
                if job['cancel'].is_set():return dict(error='Export closed.')
                mime='image/png' if preview or size.format=='png' else 'application/pdf'
                return dict(data=base64.b64encode(data).decode('ascii'),mime=mime)
        except Exception as error:
            if job['cancel'].is_set():return dict(error='Export closed.')
            logging.getLogger(__name__).exception('Image export failed')
            return dict(error=str(error))

    def close_image_export(self,token):
        job=self._image_exports.pop(token,None)
        if job:job['cancel'].set()

    def close_image_exports(self,*_,**__):
        for token in list(self._image_exports):self.close_image_export(token)
