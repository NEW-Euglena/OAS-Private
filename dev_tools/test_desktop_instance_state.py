"""验证桌面客户端启动时如何认领档案中的进程。"""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from module.device.method import desktop_impl as desktop
from module.exception import EmulatorNotRunningError, RequestHumanTakeover


class DesktopInstanceStateTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        profile = directory.name
        self.state_path = Path(profile) / 'oas_instance.json'
        self.pid = os.getpid()
        self.window = desktop.DesktopWindow()
        self.window.config = SimpleNamespace(script=SimpleNamespace(desktop=SimpleNamespace(
            enable=True, game_path=profile, profile_dir=profile)))

    def test_legacy_pid_of_unrelated_process_does_not_block_start(self):
        self.state_path.write_text(json.dumps({'pid': self.pid}), encoding='utf-8')
        with (
            patch.object(desktop, 'desktop_install_root', return_value=str(self.state_path.parent)),
            patch.object(desktop, 'desktop_game_exe', return_value='onmyoji.exe'),
            patch.object(desktop, 'desktop_prepare_profile_if_needed'),
            patch.object(desktop, 'desktop_spawn_client', return_value=None) as spawn,
        ):
            self.assertFalse(desktop.desktop_launch_instance(self.window.config))
            spawn.assert_called_once()
            self.assertEqual(self.window._desktop_locate_window(), (None, 0))

    def test_legacy_pid_of_live_client_waits_for_its_window(self):
        self.state_path.write_text(json.dumps({'pid': self.pid}), encoding='utf-8')
        with (
            patch.object(desktop, 'desktop_install_root', return_value=str(self.state_path.parent)),
            patch.object(desktop, '_desktop_pid_under_root', return_value=True),
            patch.object(desktop, 'find_desktop_window_by_pid', side_effect=EmulatorNotRunningError),
        ):
            self.assertEqual(self.window._desktop_locate_window(), (self.pid, 0))
            os.utime(self.state_path, (0, 0))
            self.assertEqual(self.window._desktop_locate_window(), (None, 0))

    def test_same_pid_with_different_creation_time_is_ignored(self):
        desktop.desktop_write_instance_state(self.state_path.parent, self.pid)
        with patch.object(desktop, 'find_desktop_window_by_pid', return_value=123):
            self.assertEqual(self.window._desktop_locate_window(), (self.pid, 123))
        state = json.loads(self.state_path.read_text(encoding='utf-8'))
        state['started_at'] -= 1
        self.state_path.write_text(json.dumps(state), encoding='utf-8')
        self.assertEqual(self.window._desktop_locate_window(), (None, 0))
        with self.assertRaises(RequestHumanTakeover):
            self.window.desktop_bind_pid(self.pid, 123, just_launched=False)


class DesktopProcessProtectionTests(unittest.TestCase):
    def test_creation_time_matches_windows_handle(self):
        # 只查询当前测试进程，所有终止操作均在其他用例中模拟。
        started = desktop.desktop_pid_create_time(os.getpid())
        self.assertGreater(started, 0)
        self.assertEqual(desktop.desktop_pid_create_time(os.getpid()), started)

    def test_termination_checks_identity_on_the_same_handle(self):
        for expected, readable, allowed in ((None, True, False), (42, True, False),
                                            (2**32 + 42, False, False), (2**32 + 42, True, True)):
            with self.subTest(expected=expected, readable=readable):
                kernel = Mock()
                kernel.OpenProcess.return_value = 123
                kernel.TerminateProcess.return_value = True

                def read_times(handle, creation, *args):
                    self.assertEqual(handle, 123)
                    creation._obj.dwHighDateTime = 1
                    creation._obj.dwLowDateTime = 42
                    return readable

                kernel.GetProcessTimes.side_effect = read_times
                with patch.object(desktop, '_process_api', kernel):
                    self.assertEqual(desktop._terminate_verified_pid(321, expected), allowed)
                if allowed:
                    kernel.TerminateProcess.assert_called_once_with(123, 0)
                else:
                    kernel.TerminateProcess.assert_not_called()
                if expected:
                    kernel.CloseHandle.assert_called_once_with(123)

    def test_bound_pid_and_launcher_use_separate_creation_times(self):
        window = desktop.DesktopWindow()
        window.config = SimpleNamespace(script=SimpleNamespace(desktop=SimpleNamespace(profile_dir='')))
        with (patch.object(desktop, 'desktop_pid_create_time', return_value=80),
              patch.object(desktop, 'desktop_keep_screen_on'),
              patch.object(window, '_desktop_clear_handle_cache')):
            window.desktop_bind_pid(321)
        window._desktop_spawned_pids = {123: 40, 321: 80}
        with (patch.object(desktop, '_terminate_verified_pid', return_value=True) as terminate,
              patch.object(desktop, 'desktop_pid_alive', return_value=True),
              patch.object(window, '_desktop_wait_pid_gone', return_value=True),
              patch.object(window, '_desktop_wait_closed', return_value=True)):
            window.desktop_force_kill()
            terminate.assert_called_once_with(321, 80)
            terminate.reset_mock()
            self.assertTrue(window._desktop_kill_spawned_leftovers(321))
            terminate.assert_called_once_with(123, 40)

    def test_profile_never_adopts_unverified_window(self):
        with (patch.object(desktop, 'list_desktop_windows', return_value=[]),
              patch.object(desktop, 'desktop_profile_env', return_value={'USERPROFILE': 'fake'}),
              patch.object(desktop.subprocess, 'Popen', return_value=SimpleNamespace(pid=123)),
              patch.object(desktop, 'desktop_pid_create_time', return_value=100),
              patch.object(desktop, '_desktop_attach_job', return_value=0)):
            self.assertEqual(desktop.desktop_spawn_client('fake', 'root', Path('profile'), timeout=0),
                             (0, {123: 100}))

    def test_job_membership_and_verified_identity_reach_binding(self):
        bound = Mock()
        windows = [{'pid': 99, 'hwnd': 1}, {'pid': 222, 'hwnd': 2}]
        with (patch.object(desktop, 'list_desktop_windows', side_effect=[[], windows, windows, windows, windows]),
              patch.object(desktop, 'desktop_profile_env', return_value={'USERPROFILE': 'fake'}),
              patch.object(desktop.subprocess, 'Popen', return_value=SimpleNamespace(pid=123)),
              patch.object(desktop, 'desktop_pid_create_time', side_effect={123: 10, 222: 20}.get),
              patch.object(desktop, '_desktop_attach_job', return_value=77),
              patch.object(desktop, '_desktop_job_member_pids', side_effect=[set(), set(), {123, 222}, {123, 222}]),
              patch.object(desktop, '_desktop_pid_under_root', return_value=True),
              patch.object(desktop, '_desktop_best_window', return_value=2),
              patch.object(desktop.ctypes, 'windll') as api,
              patch.object(desktop.time, 'sleep')):
            result = desktop.desktop_spawn_client('fake', 'root', Path('profile'), on_bound=bound)
        self.assertEqual(result, (222, {123: 10, 222: 20}))
        bound.assert_called_once_with(222, 2, started=20)
        api.kernel32.CloseHandle.assert_called_once()

    def test_button_and_worker_share_launch_lock_and_recheck_profile(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            settings = SimpleNamespace(enable=True, game_path=folder, profile_dir=str(root / 'ios'))
            window = desktop.DesktopWindow()
            window.config = SimpleNamespace(script=SimpleNamespace(desktop=settings))
            entered, competing, release = Event(), Event(), Event()
            acquire = desktop.FileLock.acquire

            def acquire_lock(lock):
                if entered.is_set():
                    competing.set()
                return acquire(lock, timeout=5)

            def spawn(*args, **kwargs):
                entered.set()
                self.assertTrue(release.wait(5))
                return os.getpid(), {}

            with (patch.object(desktop.Path, 'cwd', return_value=root),
                  patch.object(desktop.FileLock, 'acquire', acquire_lock),
                  patch.object(desktop, 'desktop_install_root', return_value=folder),
                  patch.object(desktop, 'desktop_game_exe', return_value='fake'),
                  patch.object(desktop, 'desktop_prepare_profile_if_needed'),
                  patch.object(desktop, 'desktop_spawn_client', side_effect=spawn) as start,
                  patch.object(desktop, 'find_desktop_window_by_pid', return_value=888),
                  patch.object(window, 'desktop_bind_pid') as bind,
                  ThreadPoolExecutor(2) as pool):
                button = pool.submit(desktop.desktop_launch_instance, window.config)
                self.assertTrue(entered.wait(5))
                worker = pool.submit(window.launch_desktop_client)
                try:
                    self.assertTrue(competing.wait(5))
                    self.assertFalse(worker.done())
                finally:
                    release.set()
                self.assertTrue(button.result())
                self.assertTrue(worker.result())
                start.assert_called_once()
                bind.assert_called_once_with(os.getpid(), 888, just_launched=False)

    def test_retry_requires_cleanup_and_includes_last_attempt(self):
        window = desktop.DesktopWindow()
        window.config = SimpleNamespace(script=SimpleNamespace(desktop=SimpleNamespace(
            enable=True, game_path='fake', profile_dir='')))
        with (TemporaryDirectory() as folder,
              patch.object(desktop.Path, 'cwd', return_value=Path(folder)),
              patch.object(desktop, 'desktop_install_root', return_value=folder),
              patch.object(desktop, 'desktop_game_exe', return_value='fake'),
              patch.object(window, '_desktop_locate_window', return_value=(None, 0)),
              patch.object(desktop, 'desktop_spawn_client', side_effect=[
                  (0, {123: 42}), (0, {456: 43}), (0, {789: 44})]) as spawn,
              patch.object(window, '_desktop_kill_pids', return_value=False) as cleanup):
            self.assertFalse(window.launch_desktop_client())
            spawn.assert_called_once()
            cleanup.assert_called_once_with({123: 42})
            cleanup.reset_mock()
            cleanup.return_value = True
            self.assertFalse(window.launch_desktop_client())
            self.assertEqual(cleanup.call_args_list, [call({456: 43}), call({789: 44})])


if __name__ == '__main__':
    unittest.main()
