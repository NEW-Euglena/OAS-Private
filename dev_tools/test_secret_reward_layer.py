"""离线验证秘闻奖励复核和共享识别区域的还原。"""
from unittest import TestCase
from unittest.mock import Mock, patch

from tasks.Secret.script_task import ScriptTask


class SecretRewards(TestCase):
    def setUp(self):
        self.task = ScriptTask.__new__(ScriptTask)
        self.task.device = Mock()

    def test_valid_jade_never_needs_gold(self):
        task = self.task
        for layer in range(1, 11):
            with patch.object(task.O_SE_JADE, 'ocr', return_value=layer * 7), patch.object(task.O_SE_GOLD, 'ocr') as gold:
                self.assertEqual(task._reward_layer((456, 402, 80, 24)), layer)
                gold.assert_not_called()

    def test_invalid_jade_moves_gold_region_and_restores_it(self):
        task = self.task
        original = task.O_SE_GOLD.roi[:], task.O_SE_JADE.roi[:]
        for bad, coins, expected in [(20, 30000, 3), ('', 10000, 1), (0, 18000, 1), (77, 40000, 4),
                                     (None, 50000, 5), (9, 20000, 2), (20, 21000, None), (1, [], None)]:
            def read_gold(_):
                self.assertEqual(list(task.O_SE_GOLD.roi[:2]), [382, 440])
                return coins

            with patch.object(task.O_SE_JADE, 'ocr', return_value=bad), patch.object(
                    task.O_SE_GOLD, 'ocr', side_effect=read_gold):
                self.assertEqual(task._reward_layer((456, 402, 80, 24)), expected)
            self.assertEqual((task.O_SE_GOLD.roi, task.O_SE_JADE.roi), original)
