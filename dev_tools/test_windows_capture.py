"""离线检查窗口截图和缩放查询的 GDI 资源所有权。"""
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, call, patch

from module.device import handle
from module.device.method import windows_impl as win
from module.exception import GameNotRunningError


class WindowCaptureTests(unittest.TestCase):
    def setUp(self):
        self.window = w = win.Window.__new__(win.Window)
        w.screenshot_handle_num = 17
        w.root_handle_num = 12
        w.screenshot_size = (2, 1)
        w.is_desktop_window = False
        w._restore_emulator_if_minimized = Mock()
        w.desktop_window_restore_if_minimized = Mock()
        w._desktop_assert_window_pos = Mock()
        self.gdi = g = Mock()
        for name in ('GetDC', 'GetWindowDC', 'ReleaseDC', 'GetClientRect', 'CreateDCFromHandle',
                     'CreateBitmap', 'DeleteObject', 'dpi_awareness'):
            stub = patch.object(win, name, getattr(g, name), create=True)
            stub.start()
            self.addCleanup(stub.stop)
        g.dpi_awareness.return_value = nullcontext()
        g.GetClientRect.return_value = (0, 0, 2, 1)
        g.GetDC.return_value = g.GetWindowDC.return_value = 23
        g.CreateDCFromHandle.return_value = g.source
        g.source.CreateCompatibleDC.return_value = g.memory
        g.CreateBitmap.return_value = g.bitmap
        g.bitmap.GetHandle.return_value = 41
        g.bitmap.GetBitmapBits.return_value = bytes([1, 2, 3, 0, 4, 5, 6, 0])
        g.memory.SelectObject.return_value = g.previous

    def check_cleanup(self, hwnd=17):
        g = self.gdi
        g.source.DeleteDC.assert_not_called()
        g.ReleaseDC.assert_called_once_with(hwnd, 23)
        g.memory.DeleteDC.assert_called_once()
        g.DeleteObject.assert_called_once_with(41)
        g.assert_has_calls([call.memory.SelectObject(g.previous), call.DeleteObject(41),
                            call.memory.DeleteDC(), call.ReleaseDC(hwnd, 23)])

    def test_desktop_rgb_and_cleanup(self):
        self.window.is_desktop_window = True
        image = self.window.screenshot_window_background()
        self.assertEqual(image.tolist(), [[[3, 2, 1], [6, 5, 4]]])
        self.gdi.GetWindowDC.assert_not_called()
        self.check_cleanup()

    def test_emulator_releases_refreshed_handle(self):
        def refresh():
            self.window.screenshot_handle_num = 18
            return True
        self.window.refresh_handle = refresh
        self.gdi.GetWindowDC.side_effect = [OSError('旧句柄失效'), 23]
        self.window.screenshot_window_background()
        self.assertEqual(self.gdi.GetWindowDC.call_args_list, [call(17), call(18)])
        self.check_cleanup(18)

    def test_no_release_if_acquisition_failed(self):
        self.window.refresh_handle = Mock(return_value=False)
        self.gdi.GetWindowDC.side_effect = OSError('无效句柄')
        with self.assertRaises(GameNotRunningError):
            self.window.screenshot_window_background()
        self.gdi.ReleaseDC.assert_not_called()

    def test_failed_copy_still_restores_previous_bitmap(self):
        self.gdi.memory.BitBlt.side_effect = OSError('复制失败')
        with self.assertRaises(OSError):
            self.window.screenshot_desktop_bitblt()
        self.check_cleanup()

    def test_partial_initialization_only_releases_acquired_resources(self):
        self.gdi.bitmap.CreateCompatibleBitmap.side_effect = OSError('分配失败')
        with self.assertRaises(OSError):
            self.window.screenshot_window_background()
        self.gdi.DeleteObject.assert_not_called()
        self.gdi.memory.DeleteDC.assert_called_once()
        self.gdi.ReleaseDC.assert_called_once_with(17, 23)

    def test_release_even_if_bitmap_cleanup_fails(self):
        self.gdi.DeleteObject.side_effect = OSError('释放位图失败')
        with self.assertRaises(OSError):
            self.window.screenshot_window_background()
        self.gdi.memory.DeleteDC.assert_called_once()
        self.gdi.ReleaseDC.assert_called_once_with(17, 23)

    def test_scale_query_releases_screen_dc_on_success_and_failure(self):
        with patch.object(handle, 'GetDC', return_value=23), \
                patch.object(handle, 'ReleaseDC', create=True) as release, \
                patch.object(handle, 'GetDeviceCaps', return_value=1500) as caps, \
                patch.object(handle, 'GetSystemMetrics', return_value=1000):
            self.assertEqual(handle.window_scale_rate(), 1.5)
            caps.side_effect = OSError('读取失败')
            with self.assertRaises(OSError):
                _ = self.window.window_scale_rate
            self.assertEqual(release.call_args_list, [call(0, 23), call(0, 23)])
