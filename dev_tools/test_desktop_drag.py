"""桌面拖动仅投递到模拟窗口，检查轨迹、按压时长和异常释放。"""
import unittest
from unittest.mock import Mock, call, patch

from module.device import press_and_drag as drag
from module.device.method import windows_impl as win


class DesktopDragTests(unittest.TestCase):
    def setUp(self):
        self.device = d = Mock(is_desktop_window=True, root_handle_num=123)
        d.config.script.device.control_method = 'window_message'
        d.desktop_message_coord.side_effect = lambda x, y: (x * 2, y * 2)
        for name in ('PostMessage', 'SendMessage', 'time'):
            stub = patch.object(win, name)
            setattr(self, name, stub.start())
            self.addCleanup(stub.stop)

    def test_desktop_uses_motion_steps_with_requested_hold(self):
        d = self.device
        with patch.object(drag, '_randomized_points', return_value=((10, 20), (70, 90))):
            drag.press_and_drag(d, (10, 20), (70, 90), hold_duration=0.3)
        d.swipe_adb.assert_not_called()
        start, steps, hold, release = d.press_and_drag_window_message.call_args.args
        self.assertEqual(start, (10, 20))
        self.assertEqual(steps[-1][0], [70, 90])
        self.assertAlmostEqual(hold, 0.3)
        self.assertGreater(release, 0)
        d._invalidate_image_batch_cache.assert_called_once()

    def test_hold_before_motion_and_release_at_last_point(self):
        d = self.device
        win.Window.press_and_drag_window_message(d, (1, 2), [((4, 6), 0.1)], 0.4, 0.05)
        d.move_desktop_window_message.assert_called_once_with(1, 2)
        self.assertEqual(self.PostMessage.call_args_list, [
            call(123, win.WM_LBUTTONDOWN, win.MK_LBUTTON, win.MAKELONG(2, 4)),
            call(123, win.WM_MOUSEMOVE, win.MK_LBUTTON, win.MAKELONG(8, 12)),
            call(123, win.WM_LBUTTONUP, 0, win.MAKELONG(8, 12)),
        ])
        self.assertEqual(self.time.sleep.call_args_list, [call(0.4), call(0.1), call(0.05)])
        self.SendMessage.assert_called_once_with(123, win.WM_CAPTURECHANGED, 0, 0)
        self.assertEqual(d._desktop_cursor, (4, 6))

    def test_interrupted_move_releases_at_last_successful_position(self):
        self.PostMessage.side_effect = [None, None, RuntimeError('中断'), None]
        with self.assertRaisesRegex(RuntimeError, '中断'):
            win.Window.press_and_drag_window_message(
                self.device, (1, 2), [((4, 6), 0.1), ((7, 8), 0.1)], 0.4, 0.05)
        self.assertEqual(self.PostMessage.call_args, call(123, win.WM_LBUTTONUP, 0, win.MAKELONG(8, 12)))
        self.SendMessage.assert_called_once()

    def test_emulator_retains_existing_dispatch(self):
        d = self.device
        d.is_desktop_window = False
        d.config.script.device.control_method = 'minitouch'
        with patch.object(drag, '_press_and_drag_minitouch') as touch:
            drag.press_and_drag(d, (10, 20), (70, 90))
        touch.assert_called_once()
        d.press_and_drag_window_message.assert_not_called()
