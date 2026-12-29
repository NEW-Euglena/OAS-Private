"""模拟御魂装配翻页、短列表和确认框延迟，不连接设备。"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from module.exception import ScriptError
from tasks.BondlingFairyland.config import BondlingSwitchSoul
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul, switch_parser


def rows(*numbers):
    return [SimpleNamespace(ocr_text=f'预设{n}', box=np.array([[0, row * 150]]))
            for row, n in enumerate(numbers)]


class NumberPresetTests(unittest.TestCase):
    def setUp(self):
        task = self.task = SwitchSoul.__new__(SwitchSoul)
        sleep = patch('tasks.Component.SwitchSoul.switch_soul.sleep')
        sleep.start()
        self.addCleanup(sleep.stop)
        task.device = Mock()
        task.swipe = Mock()
        task.screenshot = Mock()
        task.click = Mock()
        task.appear = Mock(side_effect=lambda rule: rule is task.I_SOU_SWITCH_1)
        task.appear_then_click = Mock(return_value=True)
        task.ui_click_until_disappear = Mock()
        task.O_SS_GROUP_NAME = Mock()
        task.O_SS_GROUP_NAME.detect_and_ocr.return_value = rows(1, 2)
        task.O_SS_TEAM_NAME = Mock()

    def pages(self, *pages):
        self.task.O_SS_TEAM_NAME.detect_and_ocr.side_effect = [rows(*page) for page in pages]

    def test_number_parsing_for_general_and_bondling(self):
        self.assertEqual(switch_parser(' 8，7 '), (8, 7))
        config = BondlingSwitchSoul(search_switch='8， 6')
        self.assertEqual(config.get_switch_by_name('search_switch'), ('int', (8, 6)))
        config.search_switch = '原组名,原队名'
        self.assertEqual(config.get_switch_by_name('search_switch'), ('str', ('原组名', '原队名')))

    def test_last_three_rows_in_eighth_group(self):
        t = self.task
        for team, y in ((5, 208), (6, 359), (7, 510)):
            with self.subTest(team=team):
                self.pages((1, 2, 3, 4), (3, 4, 5), (5, 6, 7), (5, 6, 7))
                t.appear_then_click.reset_mock()
                t.switch_soul_one(8, team)
                self.assertIs(t.click.call_args.args[0], t.C_SOU_GROUP_8)
                rule = t.appear_then_click.call_args.args[0]
                self.assertTrue(rule.roi_back[1] < y < rule.roi_back[1] + rule.roi_back[3])
                self.assertTrue(rule.roi_back[3] < 100)
                self.assertEqual(rule.file, getattr(t, f'I_SOU_SWITCH_{(2, 3, 1)[team - 5]}').file)
                self.assertIsNot(rule, getattr(t, f'I_SOU_SWITCH_{(2, 3, 1)[team - 5]}'))

    def test_short_group_uses_its_own_bottom_row(self):
        for size in (5, 6):
            bottom = (size - 2, size - 1, size)
            self.pages((1, 2, 3, 4), bottom, bottom)
            self.task.switch_soul_one(1, size)
            button = self.task.appear_then_click.call_args.args[0]
            self.assertLess(abs(button.roi_front[1] - 497), 12)

    def test_return_from_bottom_before_selecting_first_four_teams(self):
        t = self.task
        t.appear.side_effect = lambda rule: (rule is t.I_SOU_SWITCH_1 and
            any(c.args[0] is t.S_SS_TEAM_SWIPE_DOWN for c in t.swipe.call_args_list))
        t.switch_soul_one(3, 2)
        self.assertIs(t.appear_then_click.call_args.args[0], t.I_SOU_SWITCH_2)

    def test_wanted_preset_accepts_new_range_but_still_rejects_eight_teams(self):
        from tasks.WantedQuests.config import WantedQuests
        from tasks.WantedQuests.script_task import ScriptTask, TaskEnd
        task = ScriptTask.__new__(ScriptTask)
        config = WantedQuests()
        task.config = SimpleNamespace(model=SimpleNamespace(wanted_quests=config), wanted_quests=config)
        task._applied_soul = None
        task.goto_page = task.set_next_run = Mock()
        task.run_switch_soul = Mock()
        config.switch_soul_config.enable = True
        config.switch_soul_config.switch_group_team = '8,7'
        task._equip_wanted_soul()
        task.run_switch_soul.assert_called_once_with('8,7')
        config.switch_soul_config.switch_group_team = '1,8'
        with self.assertRaises(TaskEnd):
            task._equip_wanted_soul()

    def test_all_skin_templates_are_scoped_to_the_intended_slot(self):
        from module.image.runtime import ImageRuntime
        from tasks.Component.CostumeShikigami.assets import CostumeShikigamiAssets

        runtime = ImageRuntime()
        self.addCleanup(runtime.shutdown)
        t = self.task
        for skin in range(1, 14):
            for slot, source in enumerate((2, 3, 1)):
                with self.subTest(skin=skin, slot=slot):
                    template = getattr(CostumeShikigamiAssets, f'I_SOU_SWITCH_{source}_{skin}')
                    setattr(t, f'I_SOU_SWITCH_{source}', template)
                    original = (tuple(template.roi_front), tuple(template.roi_back))
                    rule = t._bottom_switch_rule(slot)
                    image = np.zeros((720, 1280, 3), dtype=np.uint8)
                    y = (208, 359, 510)[slot]
                    h, w = template.image.shape[:2]
                    x, y = 990 - w // 2, y - h // 2
                    image[y:y+h, x:x+w] = template.image
                    result = runtime._match_rule_payload(image=image, rule_data=rule.to_service_payload(),
                                                         threshold=None)
                    self.assertTrue(result['matched'])
                    self.assertEqual(tuple(result['roi_front'][:2]), (x, y))
                    self.assertEqual((tuple(template.roi_front), tuple(template.roi_back)), original)

    def test_missing_ambiguous_and_unreadable_rows_do_not_click(self):
        for pages in (((1, 2, 3, 4), (3, 4, 5), (3, 4, 5)), ((1, 2, 3), (1, 2, 3)),
                      ((),), ((1, 2, 3, 4), (2, 2, 3)), ((1, 2, 3), (5, 6, 7))):
            with self.subTest(pages=pages):
                self.pages(*pages)
                with self.assertRaises(ScriptError):
                    self.task.switch_soul_one(2, 7)
                self.task.appear_then_click.assert_not_called()

    def test_invalid_group_or_team_is_rejected_before_input(self):
        for pair in ((0, 1), (9, 2), (8, 0), (1, 8)):
            with self.assertRaises(ValueError):
                self.task.switch_soul_one(*pair)
        self.task.swipe.assert_not_called()
        self.task.click.assert_not_called()

    def test_top_page_keeps_delayed_confirmation(self):
        t = self.task
        t.appear.side_effect = lambda rule: (rule is t.I_SOU_SWITCH_1 or
            (rule is t.I_SOU_SWITCH_SURE and t.appear_then_click.called))
        t._consume_switch_sure = Mock()
        t.switch_soul_one(8, 4)
        self.assertIs(t.appear_then_click.call_args.args[0], t.I_SOU_SWITCH_4)
        t._consume_switch_sure.assert_called()
        t.O_SS_TEAM_NAME.detect_and_ocr.assert_not_called()

    def test_failed_click_is_not_reported_as_a_switch(self):
        self.pages((1, 2, 3, 4), (4, 5, 6), (5, 6, 7), (5, 6, 7))
        self.task.appear_then_click.return_value = False
        with self.assertRaises(ScriptError):
            self.task.switch_soul_one(1, 7)
