"""使用仓库开关素材和模拟截图验证加成识别，不连接设备。"""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from tasks.Component.GeneralBuff.general_buff import GeneralBuff


class BuffSwitchTests(unittest.TestCase):
    area = (20, 10, 80, 45)

    def setUp(self):
        self.task = task = GeneralBuff.__new__(GeneralBuff)
        task.device = Mock()
        task.screenshot = Mock()
        task.get_area = task.get_area_image = Mock(return_value=self.area)
        self.blank = np.zeros((72, 128, 3), dtype=np.uint8)
        self.red = self.frame(task.I_BUFF_CLOSE_RED)
        self.yellow = self.frame(task.I_BUFF_OPEN_YELLOW)

    def frame(self, rule):
        image = self.blank.copy()
        h, w = rule.image.shape[:2]
        image[20:20+h, 50:50+w] = rule.image
        return image

    def test_real_assets_and_ambiguous_crops(self):
        t = self.task
        for rule, state in ((t.I_BUFF_CLOSE_RED, False), (t.I_BUFF_OPEN_YELLOW, True),
                            (t.I_GOLD_CLOSE_RED, False), (t.I_GOLD_OPEN_YELLOW, True),
                            (t.I_EXPERIENCE_CLOSE_RED, False), (t.I_EXPERIENCE_OPEN_YELLOW, True)):
            t.device.image = self.frame(rule)
            actual, (x, y) = t._detect_buff_switch_state(self.area)
            self.assertIs(actual, state)
            self.assertTrue(50 <= x < 63 and 20 <= y < 40)
        mixed = self.red.copy()
        mixed[:, 70:83] = self.yellow[:, 50:63]
        for frame, area in ((mixed, self.area), (self.blank, self.area), (self.red, (0, 0, 5, 5)),
                            (self.yellow, (-30, -30, 20, 20)), (None, self.area)):
            t.device.image = frame
            self.assertEqual(t._detect_buff_switch_state(area), (None, None))

    def test_all_six_switches_recheck_after_click(self):
        t = self.task
        for switch in (t.gold_50, t.gold_100, t.exp_50, t.exp_100, t.soul, t.awake):
            for target in (True, False):
                with self.subTest(switch=switch.__name__, target=target):
                    t.device.click.reset_mock()
                    t.device.image = self.red if target else self.yellow
                    t.device.click.side_effect = lambda *a, **kw: setattr(
                        t.device, 'image', self.yellow if target else self.red)
                    self.assertTrue(switch(target))
                    self.assertTrue(switch(target))
                    t.device.click.assert_called_once()
                    x, y = t.device.click.call_args.args
                    self.assertTrue(50 <= x < 63 and 20 <= y < 40)

    @patch('tasks.Component.GeneralBuff.general_buff.time')
    def test_unknown_and_unchanged_switch_time_out(self, clock):
        t = self.task
        for frame, clicks in ((self.blank, 0), (self.red, 1)):
            t.device.click.reset_mock()
            t.device.image = frame
            clock.monotonic.side_effect = [0, 0, 0.1, 0.2, 0.3, 11, 12]
            self.assertFalse(t.gold_50())
            self.assertEqual(t.device.click.call_count, clicks)

    @patch('tasks.Component.GeneralBuff.general_buff.time')
    def test_experience_search_is_bounded(self, clock):
        self.task.device.image = self.blank
        self.assertFalse(self.task.exp_50())
        self.assertEqual(self.task.device.swipe.call_count, 2)
        self.task.device.click.assert_not_called()

    @patch('tasks.Component.GeneralBuff.general_buff.Timer')
    def test_invite_and_panel_timeouts_take_priority_over_repeated_clicks(self, timer):
        t = self.task
        timer.return_value.start.return_value.reached.return_value = True
        t.appear = Mock(side_effect=[False, True, True])
        t.appear_then_click = Mock(return_value=True)
        t.click = Mock()
        self.assertFalse(t.open_buff())
        t.close_buff()
        self.assertFalse(t.reject_invite())
        t.appear_then_click.assert_not_called()
        t.click.assert_not_called()
