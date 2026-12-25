"""按模拟时钟回放寮突进场，不操作实际窗口。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tasks.RyouToppa import script_task as raid


class RyouEntryTests(unittest.TestCase):
    def setUp(self):
        self.task = t = raid.ScriptTask.__new__(raid.ScriptTask)
        t.check_area = Mock(return_value=True)
        t.device = Mock()
        t.config = Mock()
        t.config.ryou_toppa.raid_config.random_delay = False
        t.set_next_run = Mock()
        t.run_general_battle = Mock(return_value=True)
        self.now = 0
        self.frame = ''
        self.clicks = []
        t.click = lambda rule, **kw: self.clicks.append((self.now, rule.name)) is None
        t.is_in_battle = lambda _: self.frame == '战斗'
        t.match_page_once = lambda page: self.frame == '区域'
        t.appear = lambda rule, **kw: self.frame == '挑战' and rule is raid.RealmRaidAssets.I_FIRE
        self.area = raid.area_map[0]['rule_click'].name
        self.fire = raid.RealmRaidAssets.I_FIRE.name
        self.blank = raid.GlobalGameAssets.C_BLANK_CLOSE.name

    def replay(self, frames):
        def screenshot():
            self.now, self.frame = frames.pop(0)

        def timer(seconds):
            def start():
                deadline = self.now + seconds
                return SimpleNamespace(reached=lambda: self.now >= deadline)
            return SimpleNamespace(start=start)

        self.task.screenshot = screenshot
        with patch.object(raid, 'Timer', timer), patch.object(raid.time, 'sleep'):
            return self.task.attack_area(0)

    def test_delayed_battle_does_not_trigger_repeated_click(self):
        self.task.consecutive_entry_failures = 2
        self.assertTrue(self.replay([(0, '区域'), (1, '挑战'), (3, '挑战'), (4, '空'), (6, '战斗')]))
        self.assertEqual(self.clicks, [(0, self.area), (1, self.fire)])
        self.assertEqual(self.task.consecutive_entry_failures, 0)

    def test_two_missing_popups_without_challenge_clicks(self):
        self.assertFalse(self.replay([(0, '区域'), (2, '区域'), (5, '区域'), (8, '区域'), (9, '区域')]))
        self.assertEqual(self.clicks, [(0, self.area), (5, self.area)])
        self.assertEqual(self.task.consecutive_entry_failures, 1)

    def test_second_wait_window_and_late_battle(self):
        self.assertTrue(self.replay([(0, '区域'), (1, '挑战'), (5, '挑战'), (6, '挑战'),
                                     (11, '挑战'), (12, '挑战'), (13, '战斗')]))
        self.assertEqual(self.clicks, [(0, self.area), (1, self.fire), (6, self.fire), (12, self.blank)])
        self.task.run_general_battle.assert_called_once()

    def test_stuck_popup_never_switches_underneath(self):
        with self.assertRaises(raid.TaskEnd):
            self.replay([(0, '挑战'), (5, '挑战'), (10, '挑战'), (11, '挑战'), (13, '挑战')])
        self.assertEqual(self.clicks, [(0, self.fire), (5, self.fire), (11, self.blank)])
        self.task.set_next_run.assert_called_once_with(task='RyouToppa', finish=True, server=True, success=False)

    def test_no_automatic_click_on_unknown_page(self):
        self.task.consecutive_entry_failures = 2
        with self.assertRaises(raid.TaskEnd):
            self.replay([(0, '空'), (25, '空'), (26, '空')])
        self.assertFalse(self.clicks)
        self.task.set_next_run.assert_called_once()

    def test_already_defeated_area_does_not_count_as_entry_failure(self):
        self.task.check_area.return_value = False
        self.assertFalse(self.replay([]))
        self.assertEqual(self.task.consecutive_entry_failures, 0)
        self.assertFalse(self.clicks)
