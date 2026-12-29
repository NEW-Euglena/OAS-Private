"""离线回放花合战等级奖励的持有上限弹窗。"""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from module.exception import GameStuckError
from tasks.TalismanPass.script_task import LevelReward, ScriptTask


class TalismanPassTests(unittest.TestCase):
    def setUp(self):
        self.task = task = ScriptTask.__new__(ScriptTask)
        task.interval_timer = {}
        task.device = SimpleNamespace(click=Mock())
        task.ui_click = Mock()
        task.ui_reward_appear_click = Mock(return_value=False)
        self.confirm = task.I_OVERFLOW_CONFIRME
        self.choose = task.I_TP_LEVEL_3

    def test_shifted_confirm_and_underlying_choice_both_match(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        # 社区截图中的确定按钮比原模板低 7 像素。
        for rule, x, y in ((self.confirm, 585, 417), (self.choose, 967, 433)):
            h, w = rule.image.shape[:2]
            frame[y:y + h, x:x + w] = rule.image
            with patch.object(rule, 'roi_front', list(rule.roi_front)):
                self.assertTrue(rule.template_match(frame))
                self.assertEqual(rule.roi_front[:2], [x, y])
        data = json.loads(Path('tasks/TalismanPass/tp/image.json').read_text(encoding='utf-8'))
        asset = next(item for item in data if item['itemName'] == 'overflow_confirme')
        self.assertEqual(asset['roiBack'], ','.join(map(str, self.confirm.roi_back)))

    def replay(self, *frames):
        task = self.task
        sequence = iter([(task.I_RED_POINT_LEVEL,), *frames, *[()] * 10])
        self.now = 100

        def screenshot():
            self.now += 0.3
            self.visible = next(sequence)

        task.screenshot = screenshot
        task.appear = lambda rule, **kwargs: rule in self.visible
        with patch('module.base.timer.time', SimpleNamespace(time=lambda: self.now)):
            task.get_flower(LevelReward.THREE)
        return [c.kwargs['control_name'] for c in task.device.click.call_args_list]

    def test_popup_blocks_underlying_choice_even_during_click_cooldown(self):
        popup = (self.choose, self.confirm)
        clicks = self.replay((self.choose,), popup, popup, popup, (self.choose,), popup)
        self.assertEqual(clicks, [self.choose.name, self.confirm.name] * 2)

    def test_normal_choice_and_no_reward(self):
        self.assertEqual(self.replay((self.choose,)), [self.choose.name])
        self.task.appear = Mock(return_value=False)
        self.task.ui_click.reset_mock()
        self.task.screenshot = Mock()
        self.task.get_flower()
        self.task.ui_click.assert_not_called()

    def test_persistent_popup_stops_before_repeated_click_guard(self):
        with self.assertRaises(GameStuckError):
            self.replay(*[(self.confirm, self.choose)] * 24)
        self.assertLess(self.task.device.click.call_count, 10)
        self.assertTrue(all(c.kwargs['control_name'] == self.confirm.name
                            for c in self.task.device.click.call_args_list))
