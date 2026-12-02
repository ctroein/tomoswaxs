"""Independent, bounded depth-diagram overview and stable projection geometry."""
import asyncio
import re
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import xml.etree.ElementTree as ET
from itertools import product

import numpy as np

from tomoswaxs.volume.diagram_data import DiagramData,MAX_POINTS,object_cloud,overview_level
from tomoswaxs.volume.diagram import depth_diagram,hull
from tomoswaxs.volume.detail import region_vertices
import test_slice_controls as fixtures


class Source:
    def __init__(self,origin=0):
        self.calls=[];self.origin=origin;self.entered=None;self.release=None

    def level_options(self,budget):return [dict(level=i,fits=i>=3) for i in range(6)]

    def preview(self,budget,cancel,crop,level,*,contrast):
        self.calls.append((budget,crop,level))
        if self.entered:self.entered.set();self.release.wait(3)
        values=np.zeros((16,16,16),dtype=np.uint16)
        values[2:6,2:6,2:6]=20000;values[10:14,10:14,10:14]=40000
        return SimpleNamespace(values=values,origin=np.full(3,float(self.origin)),spacing=np.ones(3),level=level)


class DiagramDataChecks(unittest.TestCase):
    def app(self,source):
        return SimpleNamespace(render_source=source,state=SimpleNamespace(has_volume=True,volume_loading=False,
            sample_context='sample',contrast_low=0,contrast_high=65535,depth_diagram_error='',flush=lambda:None))

    def test_coarse_read_is_full_sample_once_and_contrast_reuses_it(self):
        source=Source();app=self.app(source);data=DiagramData(app);self.addCleanup(data.close)
        async def run():
            with patch('tomoswaxs.volume.diagram.depth_diagram',return_value='ready'):
                data.request();await data._task
                count=len(data.cloud[0]);cloud=data.cloud
                self.assertEqual(source.calls,[(16,None,4)])
                for _ in range(10):data.request()
                self.assertIs(data.cloud,cloud)
                app.state.contrast_high=200000
                data.request();await data._task
                self.assertEqual(len(source.calls),1)
                self.assertLess(len(data.cloud[0]),count)
                self.assertEqual(app.state.depth_diagram_svg,'ready')
        asyncio.run(run())

    def test_old_sample_read_cannot_install_after_source_change(self):
        old=Source();old.entered=threading.Event();old.release=threading.Event()
        new=Source(100);app=self.app(old);data=DiagramData(app);self.addCleanup(data.close)
        async def run():
            with patch('tomoswaxs.volume.diagram.depth_diagram',return_value='ready') as draw:
                data.request()
                self.assertTrue(await asyncio.to_thread(old.entered.wait,2))
                data.close();app.render_source=new;app.state.sample_context='new'
                data.request();old.release.set();await data._task
                self.assertIs(data._source,new)
                self.assertTrue(np.all(data.cloud[0]>=100))
                self.assertEqual(draw.call_count,1)
        try:asyncio.run(run())
        finally:old.release.set()

    def test_overview_failures_are_reported_without_repeated_reads(self):
        source=Source();app=self.app(source);data=DiagramData(app);self.addCleanup(data.close)
        async def run():
            with patch.object(source,'preview',side_effect=OSError('Disk unavailable')) as read,self.assertLogs('tomoswaxs.volume.diagram_data',level='ERROR'):
                data.request();await data._task;data.request()
                self.assertEqual(read.call_count,1)
                self.assertIn('Disk unavailable',app.state.depth_diagram_error)
        asyncio.run(run())

    def test_cloud_is_bounded_and_keeps_isolated_material(self):
        values=np.full((64,64,64),50000,dtype=np.uint16)
        volume=SimpleNamespace(values=values,origin=np.zeros(3),spacing=np.ones(3))
        points,support=object_cloud(volume,9000,threading.Event())
        self.assertLessEqual(len(points),MAX_POINTS)
        self.assertTrue(np.all(support>=.5))
        values.fill(0);values[-1,-1,-1]=50000
        points,_=object_cloud(volume,9000,threading.Event())
        np.testing.assert_array_equal(points,[[63,63,63]])
        source=Source();source.level_options=lambda budget:[dict(level=i,fits=i==5) for i in range(6)]
        self.assertEqual(overview_level(source),5)


class DiagramGeometryChecks(unittest.TestCase):
    def app(self):
        fixture=fixtures.SliceControlChecks();self.addCleanup(fixture.doCleanups)
        app=fixture.app();camera=app.renderer.GetActiveCamera()
        camera.SetPosition(0,0,8);camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,1,0)
        app._diagram_data.cloud=(np.array([[0,.8,0.]]),np.full(3,.02));app._diagram_data.level=4
        return app

    def points(self,svg,kind):
        root=ET.fromstring(svg[:svg.index('</svg>')+6])
        element=root.find(f'.//*[@class="{kind}"]')
        return np.array([[float(v) for v in pair.split(',')] for pair in element.get('points').split()])

    def test_scale_does_not_refit_as_crop_projection_rotates(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        first=self.points(depth_diagram(app),'depth-crop')
        camera.Azimuth(45)
        second=self.points(depth_diagram(app),'depth-crop')
        self.assertAlmostEqual(np.ptp(second[:,0])/np.ptp(first[:,0]),np.sqrt(2),places=3)
        before=depth_diagram(app);app.zoom_camera(2)
        self.assertEqual(depth_diagram(app),before)

    def test_section_line_tracks_actual_plane_at_full_depth_and_when_frozen(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        for full,freeze in ((False,False),(True,False),(False,True)):
            app.receive_auto_detail(dict(enabled=False,depth=100 if full else 25,
                thickness_um=None if full else 300,position=35,freeze=freeze),app.state.sample_context)
            if freeze:camera.Elevation(30)
            svg=depth_diagram(app);root=ET.fromstring(svg[:svg.index('</svg>')+6])
            line=root.find('.//*[@class="depth-section"]/line')
            self.assertIsNotNone(line)
            endpoints=np.array([[float(line.get(f'x{i}')),float(line.get(f'y{i}'))] for i in (1,2)])
            anchor=app.centre_plane_frame()[0]
            world=(app.sample_pose_matrix()@np.r_[anchor,1])[:3]-app.visible_crop_centre()
            direction=np.array(camera.GetDirectionOfProjection());up=np.array(camera.GetViewUp())
            up-=direction*(up@direction);up/=np.linalg.norm(up)
            bounds=np.asarray(app.crop_world_bounds(app.state.crop_bounds)).reshape(3,2)
            radius=np.linalg.norm(np.ptp(bounds,axis=1))/2
            point=np.array([140+world@direction/radius*130,28-world@up/radius*20])
            delta=endpoints[1]-endpoints[0]
            distance=abs(np.linalg.det(np.array([delta,point-endpoints[0]])))/np.linalg.norm(delta)
            self.assertLess(distance,.02)

    def test_frozen_parallel_crossing_does_not_flip_silhouette(self):
        app=self.app();camera=app.renderer.GetActiveCamera()
        app.receive_auto_detail(dict(enabled=False,depth=25,thickness_um=300,position=0,freeze=True),app.state.sample_context)
        paths=[]
        for epsilon in (-1e-5,1e-5):
            camera.SetPosition(0,epsilon,8)
            svg=depth_diagram(app)
            root=ET.fromstring(svg[:svg.index('</svg>')+6])
            paths.append(root.find('.//*[@class="depth-object"]').get('d'))
        rows=[re.findall(r'M\d+ (\d+)h',path) for path in paths]
        self.assertEqual(rows[0],rows[1])
        self.assertTrue(all(int(y)<28 for y in rows[0]))

    def test_preview_replacement_does_not_change_object_or_framing(self):
        app=self.app();before=depth_diagram(app)
        app.volume=np.ascontiguousarray(app.volume[::4,::4,::4]);app.spacing=np.broadcast_to(app.spacing,3)*4
        app.set_image_data()
        self.assertEqual(depth_diagram(app),before)
        self.assertIn('depth-object',before)
        self.assertNotIn('depth-cut-caption',before)


class DiagramOutlineChecks(unittest.TestCase):
    def clip(self,polygon,depth,sign):
        result=[]
        for a,b in zip(polygon,np.roll(polygon,-1,axis=0)):
            da,db=sign*(a[0]-depth),sign*(b[0]-depth)
            if da>=0:result.append(a)
            if (da>=0)!=(db>=0):result.append(a+(b-a)*da/(da-db))
        return np.asarray(result)

    def area(self,polygon):
        return abs(np.sum(polygon[:,0]*np.roll(polygon[:,1],-1)-polygon[:,1]*np.roll(polygon[:,0],-1)))/2

    def test_live_slice_matches_crop_cut_at_near_and_far_over_rotations(self):
        rng=np.random.default_rng(42)
        directions=rng.normal(size=(100,3))
        for scale in (.001,1,1000):
            bounds=np.array([[-1.,1.],[-1.2,1.2],[-.8,.8]])*scale
            corners=np.array(list(product(*bounds)))
            for direction in directions:
                direction=direction/np.linalg.norm(direction)
                up=np.array([0.,1.,0.]);up-=direction*(up@direction);up/=np.linalg.norm(up)
                basis=np.column_stack([direction,up])
                near,far=-.4*scale,-.1*scale
                crop=np.asarray(hull(corners@basis))
                expected=self.clip(self.clip(crop,near,1),far,-1)
                planes=np.array([np.r_[direction,-near],np.r_[-direction,far]])
                actual=np.asarray(hull(region_vertices(planes,bounds)@basis))
                self.assertAlmostEqual(self.area(actual)/scale**2,self.area(expected)/scale**2,places=9)
                # Every resulting corner is inside the expected clipped crop.
                for a,b in zip(expected,np.roll(expected,-1,axis=0)):
                    edge=b-a;relative=actual-a
                    self.assertTrue(np.all(edge[0]*relative[:,1]-edge[1]*relative[:,0]>=-1e-8*scale**2))

    def test_roundoff_on_an_edge_does_not_remove_its_extreme_corners(self):
        points=np.array([[-.4,-1.1],[-.4-1e-16,-.15],[-.4,1.4],[-.1-1e-16,-1.3],[-.1,1.5],[-.1+1e-16,0.]])
        result=np.asarray(hull(points))
        self.assertAlmostEqual(self.area(result),.795,places=10)

    def test_generated_svg_slice_is_the_crop_outline_cut_at_its_depth_limits(self):
        fixture=fixtures.SliceControlChecks();self.addCleanup(fixture.doCleanups)
        app=fixture.app();camera=app.renderer.GetActiveCamera()
        app.receive_auto_detail(dict(enabled=False,depth=25,thickness_um=300,position=-60,freeze=False),app.state.sample_context)
        rng=np.random.default_rng(42)
        for direction in rng.normal(size=(50,3)):
            direction/=np.linalg.norm(direction)
            camera.SetPosition(*(-direction*8));camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,1,0)
            svg=depth_diagram(app);root=ET.fromstring(svg[:svg.index('</svg>')+6])
            def points(kind):
                pairs=root.find(f'.//*[@class="{kind}"]').get('points').split()
                return np.array([[float(v) for v in pair.split(',')] for pair in pairs])
            crop,slice_=points('depth-crop'),points('depth-slab')
            expected=self.clip(self.clip(crop,slice_[:,0].min(),1),slice_[:,0].max(),-1)
            # SVG coordinates are rounded to 0.01 units. The former bug lost
            # whole corners, far beyond this serialization tolerance.
            self.assertAlmostEqual(self.area(slice_),self.area(expected),delta=.5)
