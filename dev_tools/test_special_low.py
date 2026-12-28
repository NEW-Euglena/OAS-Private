"""离线验证杂货铺百物式盘分批购买及售罄核对。"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from tasks.RichMan.mall.special import Special


@patch('tasks.RichMan.mall.special.time.sleep', return_value=None)
class SpecialLowTests(unittest.TestCase):
    def test_weekly_limit(self, _sleep):
        for remaining, target, batches in (
            (100, 100, [None, None]), (50, 100, [None]),
            (100, 60, [None, 10]), (100, 0, []), (0, 100, []),
        ):
            with self.subTest(remaining=remaining, target=target):
                task = MagicMock()
                task._special_check_remain.return_value = remaining
                task.buy_more.return_value = True
                Special._special_low(task, target)
                self.assertEqual(task.buy_more.call_args_list,
                                 [call(task.I_SP_BUY_LOW, n) for n in batches])

    def test_stop_after_failed_batch(self, _sleep):
        task = MagicMock()
        task._special_check_remain.return_value = 100
        task.buy_more.return_value = False
        Special._special_low(task, 60)
        task.buy_more.assert_called_once()

    def test_check_after_purchase(self, _sleep):
        for sold in (True, False):
            with self.subTest(sold=sold):
                task = MagicMock()
                task._special_low.side_effect = lambda n: Special._special_low(task, n)
                task._special_check_remain.return_value = 100
                task.buy_more.return_value = True
                task.swipe.side_effect = [True] * 6

                def appear(rule):
                    if rule is task.I_SP_LOW_SOLD_OUT:
                        return sold and task.swipe.call_count >= 2
                    if rule is task.I_SP_SWIPE_CHECK:
                        return task.swipe.call_count >= 2
                    return True

                task.appear.side_effect = appear
                with patch('tasks.RichMan.mall.special.logger') as log:
                    Special.execute_special(task, SimpleNamespace(
                        enable=True, totem_pass=True, medium_bondling_discs=0, low_bondling_discs=100))
                self.assertEqual(task.buy_more.call_count, 2)
                self.assertGreaterEqual(task.swipe.call_count, 2)
                self.assertEqual('百物式盘已售罄' in str(log.info.call_args_list), sold)
                if not sold:
                    self.assertTrue(log.warning.called)
