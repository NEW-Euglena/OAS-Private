"""式盘不足弹窗的离线识别和点击保护。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np

from module.image.runtime import ImageRuntime
from tasks.BondlingFairyland import script_task as bond


class PlateWarningTests(unittest.TestCase):
    def setUp(self):
        self.task = task = bond.ScriptTask.__new__(bond.ScriptTask)
        task.screenshot = Mock()
        task.device = Mock()
        task.device.app_lost_login.return_value = False
        task.navigator = SimpleNamespace(unknown_close_history=[])
        task.maybe_screenshot = Mock()
        task.click = Mock(return_value=True)

    def test_mask_tolerates_offset_and_different_border(self):
        rule = self.task.I_C_PLATE_LESS
        runtime = ImageRuntime()
        self.addCleanup(runtime.shutdown)
        image = np.zeros((720, 1280, 3), dtype=np.uint8)

        def matches():
            return runtime._match_rule_payload(image=image, rule_data=rule.to_service_payload(),
                                               threshold=None)['matched']

        self.assertFalse(matches())
        image[418:460, 456:597] = rule.image[11:-11, 18:-18]
        self.assertTrue(matches())
        image[418:460, 456:597] = 0
        image[407:471, 665:842] = rule.image
        self.assertFalse(matches())

    def test_solo_stops_before_testing_challenge(self):
        task = self.task
        task.appear_then_click = Mock(return_value=True)
        task.appear = Mock()
        self.assertFalse(task.run_alone())
        task.appear_then_click.assert_called_once_with(task.I_C_PLATE_LESS, interval=1)
        task.appear.assert_not_called()

    def test_disappearing_challenge_still_enters_battle(self):
        task = self.task
        task.appear_then_click = Mock(return_value=False)
        task.appear = Mock(return_value=False)
        self.assertTrue(task.run_alone())
        task.appear_then_click.assert_called_once_with(task.I_C_PLATE_LESS, interval=1)

    @unittest.mock.patch('tasks.GameUi.navigator.time.sleep')
    def test_navigation_never_clicks_through_blocked_warning(self, _sleep):
        task = self.task
        task.appear = lambda rule: rule is task.I_C_PLATE_LESS or rule is task.I_BALL_FIRE
        for _ in range(3):
            self.assertTrue(task.close_unknown_pages())
        self.assertFalse(task.close_unknown_pages())
        self.assertEqual(task.click.call_count, 3)
        for call in task.click.call_args_list:
            self.assertIs(call.args[0], task.I_C_PLATE_LESS)
