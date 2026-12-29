"""离线验证契忆商店固定商品位的随机御魂分批。"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch, call

from tasks.RichMan.mall.bondlings import Bondlings


class BondlingsBatchTests(unittest.TestCase):
    @patch('tasks.RichMan.mall.bondlings.time.sleep')
    def test_random_souls_use_thirty_per_batch(self, sleep):
        t = Bondlings.__new__(Bondlings)
        t._enter_bondlings = Mock()
        t.screenshot = t.device = Mock()
        t.appear = Mock(return_value=True)
        t.O_BL_CHECK_MONEY = Mock()
        t.O_BL_CHECK_MONEY.ocr.return_value = (3000, 0, 3000)
        t.O_BL_RES_SOULS = Mock()
        t.buy_more = Mock(return_value=True)
        config = SimpleNamespace(enable=True, bondling_stone=0, high_bondling_discs=0,
                                 medium_bondling_discs=0)
        button = t.I_BL_BUY_SOULS
        for requested, stock, calls in ((30, 100, [call(button)]), (100, 100, [call(button)] * 3 + [call(button, 10)]),
                                        (60, 42, [call(button), call(button, 12)]), (0, 100, [])):
            config.random_soul = requested
            t.O_BL_RES_SOULS.ocr.return_value = stock
            t.buy_more.reset_mock()
            t.execute_bondlings(config)
            self.assertEqual(t.buy_more.call_args_list, calls)
        config.enable = False
        t._enter_bondlings.reset_mock()
        t.execute_bondlings(config)
        t._enter_bondlings.assert_not_called()
