"""用连续截图标志回放地域鬼王的筛选恢复。"""
import unittest
from unittest.mock import Mock, patch

from tasks.AreaBoss import script_task as boss


class AreaBossFilterTests(unittest.TestCase):
    def setUp(self):
        self.task = t = boss.ScriptTask.__new__(boss.ScriptTask)
        t.click = Mock()
        t.set_next_run = Mock()
        t.appear = lambda marker: marker is self.frame
        t.appear_then_click = Mock(side_effect=lambda marker, **kw: t.appear(marker))

    def replay(self, method, frames):
        def screenshot():
            self.frame = frames.pop(0)

        self.task.screenshot = screenshot
        with patch.object(boss, 'Timer') as timer:
            timer.return_value.start.return_value.reached.side_effect = lambda: not frames
            method()
            timer.assert_called_once_with(12)

    def test_selection_reopens_after_accidental_close(self):
        t = self.task
        for method, button, marker in (
            (t.switch_to_collect, t.C_AB_COLLECTION_BTN, t.I_AB_FILTER_TITLE_COLLECTION),
            (t.switch_to_famous, t.C_AB_FAMOUS_BTN, t.I_AB_FILTER_TITLE_FAMOUS),
            (t.switch_to_reward, t.C_AB_REWARD_BTN, t.I_AB_FILTER_TITLE_REWARD),
        ):
            with self.subTest(method=method.__name__):
                t.click.reset_mock()
                t.appear_then_click.reset_mock()
                self.replay(method, [t.I_AB_FILTER_OPENED, t.I_FILTER, t.I_AB_FILTER_OPENED, marker])
                t.appear_then_click.assert_called_once_with(t.I_FILTER, interval=3)
                self.assertEqual(t.click.call_count, 2)
                t.click.assert_called_with(button, interval=1.5)
                t.set_next_run.assert_not_called()

    def test_initial_open_has_same_limit(self):
        t = self.task
        with self.assertRaises(boss.TaskEnd):
            self.replay(t.open_filter, [t.I_FILTER] * 8)
        self.assertEqual(t.appear_then_click.call_count, 3)
        t.set_next_run.assert_called_once_with(task='AreaBoss', success=False, finish=True)

    def test_no_markers_does_not_click_category_or_wait_forever(self):
        t = self.task
        with self.assertRaises(boss.TaskEnd):
            self.replay(t.switch_to_famous, [None] * 6)
        t.click.assert_not_called()
        t.set_next_run.assert_called_once()

    def test_selected_reward_is_not_reopened(self):
        t = self.task
        self.replay(t.switch_to_reward, [t.I_AB_FILTER_TITLE_REWARD])
        t.click.assert_not_called()
        t.appear_then_click.assert_not_called()
