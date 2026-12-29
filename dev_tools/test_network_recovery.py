"""网络提示与调度恢复的离线回放，所有截图、登录、重启和通知均为模拟。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from dev_tools import test_error_restart
from module.exception import NetworkRecoveryRequired, RequestHumanTakeover, TaskEnd
from tasks.base_task import BaseTask
from tasks.GlobalGame.config_emergency import Emergency


class NetworkFrameTests(unittest.TestCase):
    def make_task(self, frames, policy='wait_10s'):
        task = BaseTask.__new__(BaseTask)
        task.config = SimpleNamespace(global_game=SimpleNamespace(emergency=Emergency(when_network_abnormal=policy)))
        task.device = Mock()
        task.device.screenshot.side_effect = lambda: setattr(task.device, 'image', frames.pop(0))
        task.prepare_appear_cache = Mock()
        task.appear = lambda rule: task.device.image is rule
        task._burst = Mock(return_value=False)
        return task

    def test_short_disconnect_recovers_before_invitation(self):
        task = self.make_task([BaseTask.I_NETWORK_ABNORMAL, '有邀请', '恢复'])
        task._burst.side_effect = [True, False]
        self.assertEqual(task.screenshot(), '恢复')
        self.assertEqual(task._burst.call_count, 2)
        self.assertEqual(task.device.screenshot.call_count, 3)
        task.device.sleep.assert_called_once()

    def test_explicit_disconnect_while_waiting(self):
        task = self.make_task([BaseTask.I_NETWORK_ABNORMAL, BaseTask.I_NETWORK_ERROR])
        with self.assertRaises(NetworkRecoveryRequired) as cm:
            task.screenshot()
        self.assertTrue(cm.exception.reconnect)
        task._burst.assert_not_called()

    def test_existing_wait_setting_recovers_after_ten_seconds(self):
        task = self.make_task([BaseTask.I_NETWORK_ABNORMAL] * 2 + ['恢复'])
        with patch('tasks.base_task.monotonic', side_effect=[0, 0, 11, 11.17]), \
                patch('tasks.base_task.logger.info') as info:
            self.assertEqual(task.screenshot(), '恢复')
        self.assertIn('11.17', str(info.call_args))
        self.assertEqual(task.device.sleep.call_count, 2)

    def test_network_wait_times_out_at_twenty_seconds(self):
        task = self.make_task([BaseTask.I_NETWORK_ABNORMAL] * 3)
        with patch('tasks.base_task.monotonic', side_effect=[0, 0, 19.9, 20]), \
                self.assertRaises(NetworkRecoveryRequired) as cm:
            task.screenshot()
        self.assertFalse(cm.exception.reconnect)
        self.assertEqual(task.device.sleep.call_count, 2)
        self.assertAlmostEqual(task.device.sleep.call_args.args[0], 0.1)

    def test_immediate_restart_policy_does_not_wait(self):
        task = self.make_task([BaseTask.I_NETWORK_ABNORMAL], policy='restart')
        with self.assertRaises(NetworkRecoveryRequired) as cm:
            task.screenshot()
        self.assertFalse(cm.exception.reconnect)
        task.device.sleep.assert_not_called()


class NetworkSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.script = s = test_error_restart.ErrorRestartTests().make_script()
        s._network_reconnect_count = 0
        login_class = patch('tasks.Component.Login.service.LoginService')
        self.login = login_class.start().return_value
        self.addCleanup(login_class.stop)
        self.login.app_handle_login.return_value = True
        self.login.appear.side_effect = lambda rule: rule in self.frame
        self.error = NetworkRecoveryRequired(reconnect=True)

    def frames(self, *values):
        frames = iter(values)
        self.script.device.screenshot.side_effect = lambda: setattr(self, 'frame', next(frames))

    def test_reconnect_only_accepts_disconnect_confirmation(self):
        login = self.login
        self.frames([login.I_CLIENT_CLEAR], [login.I_NETWORK_ERROR, login.I_CLIENT_CLEAR], [login.I_LOGIN_8])
        self.assertTrue(self.script._handle_task_exception(self.error, 'Pets'))
        login.appear_then_click.assert_called_once_with(login.I_CLIENT_CLEAR, interval=1)
        login.app_handle_login.assert_called_once()
        self.assertTrue(self.script.recovery_pending)
        self.assertEqual(self.script._error_restart_count, 0)
        self.script.config.task_call.assert_not_called()
        self.script.device.stuck_record_clear.assert_called_once()
        self.script.device.click_record_clear.assert_called_once()

    def test_spontaneous_return_to_main_requires_two_markers(self):
        login = self.login
        self.frames([login.I_CHECK_MAIN], [login.I_CHECK_MAIN, login.I_MAIN_GOTO_SHIKIGAMI_RECORDS])
        self.assertTrue(self.script._recover_network('Pets'))
        self.assertEqual(self.script.device.screenshot.call_count, 2)
        login.app_handle_login.assert_not_called()
        login.appear_then_click.assert_not_called()

    def test_timeout_limits_clicks_and_uses_restart_budget(self):
        self.frames(*[[self.login.I_NETWORK_ERROR]] * 4)
        with patch('script.time.monotonic', side_effect=[0, 1, 2, 3, 4, 30]):
            self.assertTrue(self.script._handle_task_exception(self.error, 'Pets'))
        self.assertEqual(self.login.appear_then_click.call_count, 3)
        self.assertTrue(self.script._error_restart_pending)
        self.script.config.task_call.assert_called_once_with('Restart', force_call=False)

    def test_interrupted_login_cannot_recurse(self):
        self.frames([self.login.I_LOGIN_8])
        self.login.app_handle_login.side_effect = NetworkRecoveryRequired()
        self.script._handle_task_exception(self.error, 'Pets')
        self.assertEqual(self.script._error_restart_count, 1)
        self.login.app_handle_login.assert_called_once()

    def test_restart_interruption_is_not_success(self):
        self.assertFalse(self.script._handle_task_exception(self.error, 'Restart'))
        self.assertTrue(self.script._error_restart_pending)
        self.script.device.screenshot.assert_not_called()

    def test_repeated_disconnect_limit_resets_after_task(self):
        s = self.script
        s._network_reconnect_count = 3
        self.assertFalse(s._recover_network('Pets'))
        s.device.screenshot.assert_not_called()
        s._handle_task_exception(TaskEnd(), 'Pets')
        self.assertEqual(s._network_reconnect_count, 0)

    def test_respects_human_takeover(self):
        self.frames([self.login.I_LOGIN_8])
        self.login.app_handle_login.side_effect = RequestHumanTakeover('登录需要确认')
        with self.assertRaises(SystemExit):
            self.script._handle_task_exception(self.error, 'Pets')
        self.script.config.task_call.assert_not_called()
