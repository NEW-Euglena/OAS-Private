"""悬赏配置隔离、探索遮挡和结契余量的离线测试。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tasks.BondlingFairyland import script_task as bond
from tasks.Exploration.config import Exploration, AutoRotate
from tasks.WantedQuests.config import WantedQuestsConfig
from tasks.WantedQuests.explore import WQExplore


class TestExplorationSettings(TestCase):
    def test_rotation_is_local(self):
        for setting, expected in [('沿用普通探索', AutoRotate.yes), ('关闭', AutoRotate.no), ('开启', AutoRotate.yes)]:
            with self.subTest(setting=setting):
                source = Exploration()
                source.exploration_config.auto_rotate = AutoRotate.yes
                source.general_battle_config.preset_enable = True
                source.general_battle_config.lock_team_enable = False
                task = WQExplore.__new__(WQExplore)
                task.config = SimpleNamespace(model=SimpleNamespace(exploration=source))
                task.get_config = Mock(return_value=WantedQuestsConfig(wanted_auto_rotate=setting))
                self.assertEqual(task._config.exploration_config.auto_rotate, expected)
                self.assertTrue(task._config.general_battle_config.lock_team_enable)
                self.assertFalse(task._config.general_battle_config.preset_enable)
                self.assertFalse(source.general_battle_config.lock_team_enable)
                self.assertTrue(source.general_battle_config.preset_enable)
                self.assertEqual(source.exploration_config.auto_rotate, AutoRotate.yes)

    def test_default_and_existing_switch(self):
        self.assertEqual(WantedQuestsConfig().wanted_auto_rotate, '沿用普通探索')

    def test_chat_does_not_click_under_overlay(self):
        t = WQExplore.__new__(WQExplore)
        t.appear_then_click = Mock(return_value=False)
        t.appear = lambda rule: rule is t.I_CHAT_CLOSE_BUTTON
        self.assertTrue(t.close_chat_sidebar_first())
        t.appear_then_click.assert_called_once_with(t.I_CHAT_CLOSE_BUTTON, interval=1.5)
        t.appear = lambda rule: True
        self.assertFalse(t.close_chat_sidebar_first())
        t.appear = lambda rule: False
        self.assertFalse(t.close_chat_sidebar_first())
        self.assertEqual(t.appear_then_click.call_count, 1)


class TestPlatePrecheck(TestCase):
    def setUp(self):
        t = self.task = bond.ScriptTask.__new__(bond.ScriptTask)
        t.appear = Mock(return_value=False)
        t.in_catch_ui = Mock(return_value=True)
        t.screenshot = Mock()
        t.device = Mock()

    def test_each_tier(self):
        for mode, rule in ((bond.BondlingMode.MODE2, self.task.O_B_LOW_NUMBER),
                           (bond.BondlingMode.MODE3, self.task.O_B_MEDIUM_NUMBER),
                           (bond.BondlingMode.MODE4, self.task.O_B_HIGH_NUMBER)):
            with patch.object(rule, 'ocr', return_value=(3, 7, 10)) as read:
                self.assertTrue(self.task._has_capture_plates(mode))
                read.assert_called_once()

    def test_empty_invalid_and_recovery(self):
        empty, unknown, valid = (0, 10, 10), (0, 0, 0), (3, 7, 10)
        for frames, ok in [([empty, empty], False), ([unknown] * 3, False),
                           ([(12, -2, 10)] * 3, False), ([empty, valid], True)]:
            with patch.object(self.task.O_B_LOW_NUMBER, 'ocr', side_effect=frames) as read:
                self.assertEqual(self.task._has_capture_plates(bond.BondlingMode.MODE2), ok)
                self.assertEqual(read.call_count, len(frames))

    def test_leave_or_warning_stops_recheck(self):
        t = self.task
        t.in_catch_ui.return_value = False
        with patch.object(t.O_B_LOW_NUMBER, 'ocr', return_value=(0, 9, 9)) as read:
            self.assertFalse(t._has_capture_plates(bond.BondlingMode.MODE2))
            read.assert_called_once()
        t.appear.return_value = True
        t.appear_then_click = Mock()
        self.assertFalse(t._has_capture_plates(bond.BondlingMode.MODE2))
        t.appear_then_click.assert_called_once_with(t.I_C_PLATE_LESS, interval=1)
