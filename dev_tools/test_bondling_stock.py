"""鸣契石库存只接受连续两帧一致的合法计数。"""
import unittest
from unittest.mock import Mock, patch

from module.exception import GameStuckError, GamePageUnknownError
from tasks.BondlingFairyland import script_task as bondling


class StoneStockTests(unittest.TestCase):
    def setUp(self):
        self.task = t = bondling.ScriptTask.__new__(bondling.ScriptTask)
        t.device = Mock()
        t.screenshot = Mock()
        t.appear = Mock(return_value=True)
        t.ui_click_until_disappear = Mock()
        t.appear_then_click = Mock(side_effect=AssertionError('未确认库存不得购买'))
        t.O_B_STONE_NUMBER = Mock()
        delay = patch.object(bondling, 'sleep')
        delay.start()
        self.addCleanup(delay.stop)

    def test_empty_ocr_is_not_zero(self):
        t = self.task
        t.O_B_STONE_NUMBER.ocr.return_value = (0, 0, 0)
        with self.assertRaises(GameStuckError):
            t.run_stone(True)
        self.assertEqual(t.O_B_STONE_NUMBER.ocr.call_count, 5)
        t.ui_click_until_disappear.assert_not_called()

    def test_confirm_zero(self):
        t = self.task
        t.O_B_STONE_NUMBER.ocr.side_effect = [(0, 0, 0), (0, 30, 30), (0, 30, 30)]
        self.assertFalse(t.run_stone(True))
        self.assertEqual(t.O_B_STONE_NUMBER.ocr.call_count, 3)
        t.ui_click_until_disappear.assert_called_once()

    def test_changed_count_and_invalid_read_reset_streak(self):
        t = self.task
        t.O_B_STONE_NUMBER.ocr.side_effect = [(0, 30, 30), (4, 26, 30), (4, 0, 30), (4, 26, 30), (4, 26, 30)]
        self.assertEqual(t._read_stone_stock(), 4)
        self.assertEqual(t.O_B_STONE_NUMBER.ocr.call_count, 5)

    def test_dialog_gone(self):
        self.task.appear.return_value = False
        with self.assertRaises(GamePageUnknownError):
            self.task._read_stone_stock()
        self.task.O_B_STONE_NUMBER.ocr.assert_not_called()
