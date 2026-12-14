"""Camera orbiting changes the view, with no measured-pose or SAXS updates."""
import unittest,uuid
from unittest.mock import patch
import numpy as np
from trame.app import get_server
from sample_fixture import Demo


class CameraChecks(unittest.TestCase):
    def region(self,app):
        from tomoswaxs.volume.detail import region_vertices
        planes=(app._detail_frozen[-2:] if app._detail_frozen is not None
                else app.depth_slab_planes(report_depth=False))
        if app.state.detail_depth>=100:planes=np.empty((0,4))
        points=region_vertices(planes,app.crop_world_bounds(app.state.crop_bounds))
        return np.unique(np.round(points,12),axis=0)

    def test_many_finished_angle_edits_and_playback_return_after_full_turns(self):
        app=self.app();cam=app.renderer.GetActiveCamera();cam.Zoom(3)
        crop=[[20,135],[40,150],[10,110]]
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop)
        for depth,frozen in [(100,False),(12,False),(12,True)]:
            for finished in (True,False):
                with self.subTest(depth=depth,frozen=frozen,finished=finished),patch.object(app.view,'update'),patch.object(app,'schedule_project_save'):
                    app.receive_auto_detail(dict(enabled=False,depth=depth,position=25,freeze=frozen),app.state.sample_context)
                    app.receive_camera_angle(17.123,True,app.state.sample_context)
                    before=np.array([cam.GetPosition(),cam.GetFocalPoint(),cam.GetViewUp()])
                    screen=self.screen_point(app,app.orbit_pivot())[:2]
                    angle,scale=cam.GetViewAngle(),cam.GetParallelScale()
                    for turn in range(3):
                        for offset in range(5,361,5):
                            app.receive_camera_angle(17.123+offset,finished,app.state.sample_context)
                            app.refresh_slab();app.update_scene()
                            np.testing.assert_allclose(self.screen_point(app,app.orbit_pivot())[:2],screen,atol=1e-8)
                        np.testing.assert_allclose([cam.GetPosition(),cam.GetFocalPoint(),cam.GetViewUp()],before,atol=1e-9)
                    self.assertEqual(cam.GetViewAngle(),angle);self.assertEqual(cam.GetParallelScale(),scale)

    def test_angle_result_is_independent_of_intermediate_edits(self):
        app=self.app();cam=app.renderer.GetActiveCamera()
        app.receive_auto_detail(dict(enabled=False,depth=5,position=35),app.state.sample_context)
        with patch.object(app.view,'update'):
            app.receive_camera_angle(30.123,True,app.state.sample_context)
            at30=np.array([cam.GetPosition(),cam.GetFocalPoint(),cam.GetViewUp()])
            for angle in (179.999,-179.999,-90.123,70.321,30.123):
                app.receive_camera_angle(angle,True,app.state.sample_context)
            np.testing.assert_allclose([cam.GetPosition(),cam.GetFocalPoint(),cam.GetViewUp()],at30,atol=1e-10)

    def test_equipment_animation_full_turns_preserve_camera_and_upright(self):
        app=self.app();cam=app.renderer.GetActiveCamera()
        for level in ('area','station'):
            with self.subTest(level=level),patch.object(app.view,'update'):
                app.select_beamline_level(level)
                start=app.camera_heading()
                before=np.array([cam.GetPosition(),cam.GetFocalPoint(),cam.GetViewUp()])
                pivot=app.orbit_pivot()
                for offset in range(10,721,10):
                    app.receive_camera_angle(start+offset,True,app.state.sample_context)
                    np.testing.assert_array_equal(app.orbit_pivot(),pivot)
                    self.assertGreater(cam.GetViewUp()[1],0)
                    if offset%360==0:
                        np.testing.assert_allclose([cam.GetPosition(),cam.GetFocalPoint(),cam.GetViewUp()],before,atol=1e-8)

    def test_freezing_selects_slab_centre_without_moving_camera(self):
        app=self.app()
        app.receive_auto_detail(dict(enabled=False,depth=0,position=40,freeze=False),app.state.sample_context)
        pivot=app.orbit_pivot()
        camera=app.capture_view()['camera']
        np.testing.assert_allclose(pivot,app.visible_crop_centre(),atol=1e-10)
        app.receive_auto_detail(dict(enabled=False,depth=0,position=40,freeze=True),app.state.sample_context)
        from tomoswaxs.volume.detail import region_centre
        local=region_centre(app._detail_frozen[-2:],app.crop_world_bounds(app.state.crop_bounds))
        np.testing.assert_allclose(app.orbit_pivot(),(app.sample_pose_matrix()@np.r_[local,1.])[:3],atol=1e-10)
        self.assertFalse(np.allclose(app.orbit_pivot(),pivot))
        self.assertEqual(app.capture_view()['camera'],camera)

    def test_pivot_excludes_frustum_and_depth_edits_preserve_camera(self):
        app=self.app();cam=app.renderer.GetActiveCamera();cam.Zoom(8)
        for depth,position,freeze in [(0,40,False),(0,40,True),(100,40,False)]:
            before=(cam.GetPosition(),cam.GetFocalPoint(),cam.GetViewUp())
            app.receive_auto_detail(dict(enabled=False,depth=depth,position=position,freeze=freeze),app.state.sample_context)
            self.assertEqual((cam.GetPosition(),cam.GetFocalPoint(),cam.GetViewUp()),before)
            from tomoswaxs.volume.detail import region_centre
            local=(app.crop_world_bounds(app.state.crop_bounds).reshape(3,2).mean(axis=1) if depth>=100 or not freeze else
                   region_centre(app._detail_frozen[-2:] if freeze else app.depth_slab_planes(report_depth=False),app.crop_world_bounds(app.state.crop_bounds)))
            expected=(app.sample_pose_matrix()@np.r_[local,1.])[:3]
            np.testing.assert_allclose(app.orbit_pivot(),expected,atol=1e-10)
            pivot=app.orbit_pivot()
            # Pan completely off the sample and alter the frustum aspect ratio.
            for get,put in [(cam.GetPosition,cam.SetPosition),(cam.GetFocalPoint,cam.SetFocalPoint)]:put(*(np.asarray(get())+100))
            app.window.SetSize(400,1000)
            np.testing.assert_allclose(app.orbit_pivot(),pivot,atol=1e-10)
            app.update_scene()
            np.testing.assert_allclose(app.orbit_pivot(),pivot,atol=1e-10)
        np.testing.assert_allclose(app.orbit_pivot(),app.visible_crop_centre(),atol=1e-12)

    def test_native_thin_slab_orbit_preserves_derived_centre_screen_position(self):
        app=self.app();app.renderer.GetActiveCamera().Zoom(3)
        app.receive_auto_detail(dict(enabled=False,depth=5,position=45),app.state.sample_context)
        screen=self.screen_point(app,app.orbit_pivot())[:2]
        for end in [(450,340),(430,370),(500,300)]:
            app.interactor.SetEventInformation(400,300,0,0);app.interactor.LeftButtonPressEvent()
            app.interactor.SetEventInformation(*end,0,0);app.interactor.MouseMoveEvent();app.interactor.LeftButtonReleaseEvent()
            np.testing.assert_allclose(self.screen_point(app,app.orbit_pivot())[:2],screen,atol=1e-8)

    def test_empty_frozen_intersection_uses_crop_centre_and_full_reset_is_natural(self):
        app=self.app();app.reset_camera(True)
        app.renderer.GetActiveCamera().Zoom(20)
        app.receive_auto_detail(dict(enabled=False,depth=0,position=-80,freeze=True),app.state.sample_context)
        crop=[[0,160],[0,160],[0,20]]
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop)
        self.assertEqual(len(self.region(app)),0)
        np.testing.assert_allclose(app.orbit_pivot(),app.visible_crop_centre(),atol=1e-12)
        # Restoring full depth/crop must derive the volume centre without a reset-camera call.
        app.receive_auto_detail(dict(enabled=False,depth=100,position=-80,freeze=False),app.state.sample_context)
        crop=[[0,160]]*3
        app.publish_crop(dict(crop=crop));app.set_crop_planes(crop)
        np.testing.assert_allclose(app.orbit_pivot(),app.visible_crop_centre(),atol=1e-12)

    def test_pivot_depends_on_current_geometry_not_previous_selections(self):
        app=self.app();target=app.capture_view()
        app.receive_auto_detail(dict(enabled=False,depth=5,position=50),app.state.sample_context)
        app.receive_camera_angle(100,True,app.state.sample_context)
        app.restore_view(target)
        np.testing.assert_allclose(app.orbit_pivot(),app.visible_crop_centre(),atol=1e-12)
        self.assertNotIn('orbit_pivot',app.capture_view()['camera'])
        target['camera']['orbit_pivot']=[1234,5678,9012]
        app.restore_view(target)
        np.testing.assert_allclose(app.orbit_pivot(),app.visible_crop_centre(),atol=1e-12)

    def app(self):
        app=Demo(get_server('camera-'+uuid.uuid4().hex,client_type='vue3'))
        self.addCleanup(app.window.Finalize)
        return app

    def test_camera_angle_preserves_sample_and_scattering(self):
        app=self.app();before=app.capture_view();signal=app.signal
        matrix=np.array([[app.sample.GetMatrix().GetElement(i,j) for j in range(4)] for i in range(4)])
        distance=app.renderer.GetActiveCamera().GetDistance()
        with patch.object(app,'saxs_from_pose') as saxs,patch.object(app,'update_plots') as plots:
            app.receive_camera_angle(90,True,app.state.sample_context)
            saxs.assert_not_called();plots.assert_not_called()
        self.assertEqual(app.state.camera_angle,90)
        after=app.capture_view()
        for key in ('stage_x_um','stage_y_um','angle'):self.assertEqual(after[key],before[key])
        self.assertIs(app.signal,signal)
        np.testing.assert_array_equal(matrix,[[app.sample.GetMatrix().GetElement(i,j) for j in range(4)] for i in range(4)])
        self.assertAlmostEqual(app.renderer.GetActiveCamera().GetDistance(),distance)

    def screen_point(self,app,point):
        app.renderer.SetWorldPoint(*point,1.);app.renderer.WorldToDisplay()
        return np.asarray(app.renderer.GetDisplayPoint())

    def test_crop_keeps_framing_and_new_pivot_stationary_on_screen(self):
        app=self.app();cam=app.renderer.GetActiveCamera()
        before=app.capture_view()['camera']
        crop=[[10,40],[20,60],[30,80]]
        app.publish_crop(dict(crop=crop,level='auto'));app.set_crop_planes(crop)
        centre=app.visible_crop_centre()
        np.testing.assert_allclose(app.orbit_pivot(),centre)
        for key,getter in [('position',cam.GetPosition),('focal_point',cam.GetFocalPoint),('view_up',cam.GetViewUp)]:
            np.testing.assert_allclose(getter(),before[key])
        self.assertFalse(np.allclose(cam.GetFocalPoint(),centre))
        screen=self.screen_point(app,centre)
        distance=np.linalg.norm(np.asarray(cam.GetPosition())-centre)
        for angle in (0,90,180,-90):
            app.receive_camera_angle(angle,False,app.state.sample_context)
            np.testing.assert_allclose(self.screen_point(app,centre)[:2],screen[:2],atol=1e-8)
            self.assertAlmostEqual(np.linalg.norm(np.asarray(cam.GetPosition())-centre),distance)
        for yaw,pitch in [(20,10),(-45,-30),(90,40)]:
            app.orbit_camera(yaw,pitch)
            np.testing.assert_allclose(self.screen_point(app,centre)[:2],screen[:2],atol=1e-8)
        saved=app.capture_view();app.reset_camera();app.restore_view(saved)
        np.testing.assert_allclose(app.orbit_pivot(),centre)
        app.reset_camera()
        np.testing.assert_allclose(cam.GetFocalPoint(),centre,atol=1e-12)

    def test_mouse_events_use_crop_pivot_and_preserve_modifier_controls(self):
        app=self.app();cam=app.renderer.GetActiveCamera()
        crop=[[10,80],[20,100],[30,90]]
        app.publish_crop(dict(crop=crop,level='auto'));app.set_crop_planes(crop)
        pivot=app.orbit_pivot();screen=self.screen_point(app,pivot)
        app.interactor.SetEventInformation(400,300,0,0)
        app.interactor.LeftButtonPressEvent()
        app.interactor.SetEventInformation(450,340,0,0)
        app.interactor.MouseMoveEvent();app.interactor.LeftButtonReleaseEvent()
        np.testing.assert_allclose(self.screen_point(app,pivot)[:2],screen[:2],atol=1e-8)
        self.assertNotEqual(cam.GetPosition(),tuple(app.capture_view()['camera']['focal_point']))
        before=cam.GetFocalPoint()
        app.interactor.SetEventInformation(400,300,0,1);app.interactor.LeftButtonPressEvent()
        app.interactor.SetEventInformation(420,320,0,1);app.interactor.MouseMoveEvent();app.interactor.LeftButtonReleaseEvent()
        self.assertNotEqual(before,cam.GetFocalPoint(),'Shift-drag still pans')
        before=cam.GetViewUp();screen=self.screen_point(app,pivot)
        app.interactor.SetEventInformation(700,300,1,0);app.interactor.LeftButtonPressEvent()
        app.interactor.SetEventInformation(650,400,1,0);app.interactor.MouseMoveEvent();app.interactor.LeftButtonReleaseEvent()
        self.assertNotEqual(before,cam.GetViewUp(),'Ctrl-drag still rolls sample view')
        np.testing.assert_allclose(self.screen_point(app,pivot)[:2],screen[:2],atol=1e-8)

    def test_ctrl_drag_direction_matches_vtk_trackball_roll(self):
        import vtk
        app=self.app();camera=app.renderer.GetActiveCamera()
        app.window.SetSize(400,400)
        camera.SetPosition(0,0,10);camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,1,0)
        def drag():
            app.interactor.SetEventInformation(300,200,1,0);app.interactor.LeftButtonPressEvent()
            app.interactor.SetEventInformation(200,300,1,0);app.interactor.MouseMoveEvent();app.interactor.LeftButtonReleaseEvent()
        # First use VTK's unmodified spin handler as the reference.
        native=vtk.vtkInteractorStyleTrackballCamera()
        app.interactor.SetInteractorStyle(native);drag()
        expected=np.asarray(camera.GetViewUp()).copy()
        camera.SetPosition(0,0,10);camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,1,0)
        app.interactor.SetInteractorStyle(app.camera_style);drag()
        np.testing.assert_allclose(camera.GetViewUp(),expected,atol=1e-12)

    def test_upright_equipment_orbit_limits_elevation_and_keeps_context_pivot(self):
        app=self.app();cam=app.renderer.GetActiveCamera()
        for level in ('area','station'):
            app.select_beamline_level(level);pivot=app.orbit_pivot();screen=self.screen_point(app,pivot)
            for yaw,pitch in [(40,25),(60,200),(-30,-400),(10,60)]:
                app.orbit_camera(yaw,pitch)
                normal=-np.asarray(cam.GetDirectionOfProjection())
                up=np.asarray(cam.GetViewUp())
                self.assertGreater(up[1],0.)
                self.assertAlmostEqual(np.dot(np.cross(up,normal),[0,1,0]),0.,places=9)
                self.assertLessEqual(abs(np.degrees(np.arcsin(normal[1]))),89.000001)
                np.testing.assert_allclose(self.screen_point(app,pivot)[:2],screen[:2],atol=1e-7)
            app.interactor.SetEventInformation(400,300,0,0);app.interactor.LeftButtonPressEvent()
            app.interactor.SetEventInformation(700,1000,0,0);app.interactor.MouseMoveEvent();app.interactor.LeftButtonReleaseEvent()
            self.assertGreater(cam.GetViewUp()[1],0)
            np.testing.assert_allclose(self.screen_point(app,pivot)[:2],screen[:2],atol=1e-7)
            np.testing.assert_allclose(app.orbit_pivot(),pivot)
            before=cam.GetViewUp()
            app.interactor.SetEventInformation(700,300,1,0);app.interactor.LeftButtonPressEvent()
            app.interactor.SetEventInformation(650,400,1,0);app.interactor.MouseMoveEvent();app.interactor.LeftButtonReleaseEvent()
            np.testing.assert_allclose(cam.GetViewUp(),before)
        legacy=app.capture_view()
        app.restore_view(legacy)
        np.testing.assert_allclose(app.orbit_pivot(),legacy['camera']['focal_point'])

    def test_invalid_or_old_camera_requests_do_not_move_the_camera(self):
        app=self.app();before=app.capture_view()['camera']
        for value,context in [(90,'old'),(float('nan'),app.state.sample_context),('',app.state.sample_context)]:
            app.receive_camera_angle(value,True,context)
        self.assertEqual(app.capture_view()['camera'],before)
        app.renderer.GetActiveCamera().Azimuth(30)
        app.sync_camera_angle()
        self.assertNotEqual(app.state.camera_angle,0)

    def test_beam_view_is_a_single_context_checked_alignment(self):
        app=self.app();app.receive_camera_angle(80)
        before=app.capture_view()
        app.receive_beam_view('old')
        self.assertEqual(app.capture_view(),before)
        app.receive_beam_view(app.state.sample_context)
        cam=app.renderer.GetActiveCamera()
        np.testing.assert_allclose(cam.GetDirectionOfProjection(),[0,0,-1])
        self.assertEqual(app.state.camera_angle,0)
        for key in ('stage_x_um','stage_y_um','angle'):
            self.assertEqual(app.capture_view()[key],before[key])
        app.receive_camera_angle(45)
        self.assertAlmostEqual(app.state.camera_angle,45)

    def test_beam_view_projects_offset_beam_end_on(self):
        app=self.app()
        with app.state:
            app.state.stage_x_um=500.
            app.state.stage_y_um=-300.
            app.state.angle=60.
        crop=[[10,100],[20,130],[30,150]]
        app.publish_crop(dict(crop=crop,level='auto'))
        app.set_crop_planes(crop)
        app.receive_beam_view(app.state.sample_context)
        cam=app.renderer.GetActiveCamera()
        np.testing.assert_allclose(cam.GetDirectionOfProjection(),[0,0,-1],atol=1e-12)
        pixels=[]
        for z in (-app.beam_length/2,app.beam_length/2):
            app.renderer.SetWorldPoint(.5,-.3,z,1)
            app.renderer.WorldToDisplay()
            pixels.append(app.renderer.GetDisplayPoint()[:2])
        np.testing.assert_allclose(pixels[0],pixels[1],atol=1e-6,
            err_msg='Both ends of an offset beam must project to the same screen point')
        app.renderer.SetWorldPoint(*app.visible_crop_centre(),1)
        app.renderer.WorldToDisplay()
        np.testing.assert_allclose(app.renderer.GetDisplayPoint()[:2],np.array(app.window.GetSize())/2,atol=1e-6)

    def test_beam_view_stays_end_on_when_measurement_moves(self):
        app=self.app()
        app.receive_beam_view(app.state.sample_context)
        cam=app.renderer.GetActiveCamera()
        self.assertTrue(cam.GetParallelProjection())
        for angle,x in [(36,600.),(72,700.),(180,-400.)]:
            app.receive_pose(dict(stage_x_um=x,stage_y_um=-300.,angle=angle),True,app.state.sample_context)
            pixels=[]
            for z in (-app.beam_length/2,app.beam_length/2):
                app.renderer.SetWorldPoint(x/1000,-.3,z,1)
                app.renderer.WorldToDisplay()
                pixels.append(app.renderer.GetDisplayPoint()[:2])
            np.testing.assert_allclose(pixels[0],pixels[1],atol=1e-6)
        app.reset_camera()
        self.assertFalse(cam.GetParallelProjection())

    def test_camera_presets_ignore_beam_extent_and_keep_sample_inside_during_orbit(self):
        app=self.app()
        for beam_view in (False,True):
            app.reset_camera(beam_view)
            camera=app.renderer.GetActiveCamera()
            span=app.camera_view_span()
            app.beam.SetPosition(50,50,0);app.beam.SetScale(1,1,100)
            app.reset_camera(beam_view)
            self.assertAlmostEqual(app.camera_view_span(),span)
            width,height=app.window.GetSize()
            points=app.camera_sample_points()
            for angle in range(-180,180,30):
                app.receive_camera_angle(angle,False,app.state.sample_context)
                for point in points:
                    app.renderer.SetWorldPoint(*point,1);app.renderer.WorldToDisplay()
                    x,y,_=app.renderer.GetDisplayPoint()
                    self.assertTrue(0<=x<=width and 0<=y<=height,(beam_view,angle,x,y))
            for elevation in (-60,-30,30,60):
                app.reset_camera(beam_view)
                camera.Elevation(elevation);camera.OrthogonalizeViewUp()
                for point in points:
                    app.renderer.SetWorldPoint(*point,1);app.renderer.WorldToDisplay()
                    x,y,_=app.renderer.GetDisplayPoint()
                    self.assertTrue(0<=x<=width and 0<=y<=height,(beam_view,elevation,x,y))

    def test_transparent_margins_do_not_set_preset_zoom(self):
        app=self.app()
        app.volume=np.zeros_like(app.volume)
        app.volume[60:100,60:100,60:100]=50000
        app.set_image_data()
        cached=app._camera_data_key
        for beam_view in (False,True):
            app._camera_data_key=cached
            app.reset_camera(beam_view)
            compact=app.camera_view_span()
            app._camera_data_key=None
            app.reset_camera(beam_view)
            self.assertLess(compact,app.camera_view_span()/2)
