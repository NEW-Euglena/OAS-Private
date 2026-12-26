'''回放寄养分组切换，历史报错图仅从本机读取。'''
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from dev_tools.replay_screenshots import ImageRuntime, Replay, read_image
from dev_tools.test_screenshot_replay import frame
from tasks.KekkaiUtilize.script_task import ScriptTask, SelectFriendList, page_guild_realm_utilize


SAME = SelectFriendList.SAME_SERVER
CROSS = SelectFriendList.DIFFERENT_SERVER


class GroupReplayTests(unittest.TestCase):
    def setUp(self):
        self.task = t = ScriptTask.__new__(ScriptTask)
        t.device = Mock()
        t.click = Mock(return_value=True)
        t.goto_page = Mock(return_value=True)
        t.swipe = Mock()
        t.runtime = ImageRuntime()
        self.addCleanup(t.runtime.shutdown)
        t.appear = lambda rule: Replay.appear(t, rule)
        self.local = frame(t.I_UTILIZE_FRIEND_GROUP, t.I_U_ENTER_REALM)
        self.cross = frame(t.I_UTILIZE_ZONES_GROUP, t.I_U_ENTER_REALM)
        self.chat = frame(t.I_CHECK_FRIENDS)

    def play(self, *images):
        t = self.task
        frames = iter(images)
        t.screenshot = lambda: setattr(t.device, 'image', next(frames))
        with patch('tasks.KekkaiUtilize.script_task.time.sleep'):
            return t.switch_friend_list(CROSS)

    def test_historical_chat_and_list(self):
        chat = next(Path('log/error').glob('*_1797906011264/*.png'), None)
        local = next(Path('log/error').glob('*_1798199070816/*.png'), None)
        if not chat or not local:
            self.skipTest('本机没有这两份历史报错图')
        normal = read_image(local)

        def click(*args, **kwargs):
            self.assertIs(self.task.device.image, normal)
            return True

        self.task.click.side_effect = click
        self.assertTrue(self.play(read_image(chat), normal, self.cross))
        self.task.goto_page.assert_called_once_with(page_guild_realm_utilize, skip_first_screenshot=False)
        self.task.click.assert_called_once_with(self.task.I_UTILIZE_ZONES_GROUP, interval=1)
        self.task.device.click.assert_not_called()

    def test_navigation_failure_stops_switch(self):
        self.task.goto_page.return_value = False
        self.assertFalse(self.play(self.chat))
        self.task.click.assert_not_called()

    def test_chat_cannot_trigger_tab_clicks(self):
        self.assertFalse(self.play(self.chat, self.chat))
        self.task.goto_page.assert_called_once()
        self.task.click.assert_not_called()
        self.task.device.click.assert_not_called()

    def test_switch_has_click_limit(self):
        with patch('tasks.KekkaiUtilize.script_task.Timer') as timer:
            timer.return_value.start.return_value.reached.side_effect = [False] * 5 + [True]
            self.assertFalse(self.play(*([self.local] * 5)))
        self.assertEqual(self.task.click.call_count, 3)

    def test_loading_frame_then_target_needs_no_click(self):
        self.assertTrue(self.play(frame(), self.cross))
        self.task.click.assert_not_called()

    def test_failed_reset_stops_before_swipe_or_scan(self):
        t = self.task
        t.switch_friend_list = Mock(return_value=False)
        t._select_optimal_resource_card = Mock(return_value=False)
        t._record_utilize_failure = Mock(return_value=False)
        self.assertFalse(t.run_utilize(SAME, None, 7))
        t.swipe.assert_not_called()
        t._select_optimal_resource_card.assert_not_called()
        t._record_utilize_failure.assert_called_once()
