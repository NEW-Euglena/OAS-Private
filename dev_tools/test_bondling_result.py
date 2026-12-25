"""离线回放契灵结算，点击只记录在模拟对象上。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tasks.BondlingFairyland import script_task as bond


class BondlingResultTests(unittest.TestCase):
    def setUp(self):
        self.task = task = bond.ScriptTask.__new__(bond.ScriptTask)
        self.settings = SimpleNamespace(bondling_mode=bond.BondlingMode.MODE2)
        task.config = SimpleNamespace(bondling_fairyland=SimpleNamespace(bondling_config=self.settings))
        task.device = Mock()
        task.click = Mock()
        self.context = SimpleNamespace(reward_no_battle_ts=1, is_win=False)

    def replay(self, *frames):
        task = self.task
        frame = 0
        clicks = []

        def screenshot():
            nonlocal frame
            frame += 1

        def click(target, interval):
            if task.appear(target):
                clicks.append((target.name, interval))
                return True
            return False

        task.screenshot = Mock(side_effect=screenshot)
        task.appear = lambda target: target is frames[frame]
        task.appear_then_click = click
        with patch.object(bond, 'Timer') as timer, patch.object(bond, 'random_click', return_value='安全区'):
            timer.return_value.start.return_value.reached.side_effect = lambda: frame >= len(frames) - 1
            action = task._handle_result(self.context, None)
        self.assertIs(action, bond.BattleAction.CONTINUE)
        self.assertIsNone(self.context.reward_no_battle_ts)
        return clicks

    def test_delayed_abandon_stops_when_button_disappears(self):
        task = self.task
        clicks = self.replay(task.I_BATTLE_FAIL, task.I_BATTLE_FAIL_ABANDON, None, None)
        self.assertEqual(clicks, [(task.I_BATTLE_FAIL_ABANDON.name, 0.5)])
        self.assertEqual(task.screenshot.call_count, 2)
        task.click.assert_not_called()
        self.assertFalse(self.context.is_win)

    def test_stuck_button_has_click_limit_and_no_extra_click(self):
        task = self.task
        clicks = self.replay(*([task.I_BATTLE_FAIL_ABANDON] * 8))
        self.assertEqual(len(clicks), 3)
        task.click.assert_not_called()

    def test_success_skips_wait_and_uses_normal_settlement(self):
        task = self.task
        self.assertEqual(self.replay(task.I_CAP_SUCCESS), [])
        task.screenshot.assert_not_called()
        task.click.assert_called_once_with('安全区', interval=1.2)
        self.assertTrue(self.context.is_win)

    def test_success_during_wait_is_recognized(self):
        task = self.task
        self.assertEqual(self.replay(None, task.I_BATTLE_SUCCESS, None), [])
        self.assertTrue(self.context.is_win)
        task.click.assert_called_once()

    def test_confirmed_failure_without_button_uses_settlement_after_timeout(self):
        task = self.task
        self.assertEqual(self.replay(task.I_BATTLE_FAIL, task.I_BATTLE_FAIL), [])
        task.screenshot.assert_called_once()
        task.click.assert_called_once_with('安全区', interval=1.2)

    def test_transition_to_unknown_page_does_not_click(self):
        task = self.task
        self.assertEqual(self.replay(task.I_BATTLE_FAIL, None), [])
        task.click.assert_not_called()

    def test_generic_result_still_advances(self):
        task = self.task
        self.replay(task.I_FALSE, task.I_FALSE)
        task.click.assert_called_once_with('安全区', interval=1.2)

    def test_statistics_page_keeps_result_and_uses_continue(self):
        task = self.task
        self.context.is_win = True
        self.replay(task.I_BATTLE_STATE_INFO, None)
        task.screenshot.assert_not_called()
        task.click.assert_called_once_with(task.C_BATTLE_STATE_CONTINUE, interval=1.5)
        self.assertTrue(self.context.is_win)

    def test_abandon_visible_at_timeout_suppresses_fallback(self):
        task = self.task
        self.replay(task.I_BATTLE_FAIL, task.I_BATTLE_FAIL_ABANDON)
        task.click.assert_not_called()

    def test_continuous_capture_keeps_original_behavior(self):
        task = self.task
        for mode in (bond.BondlingMode.MODE3, bond.BondlingMode.MODE4):
            with self.subTest(mode=mode):
                self.settings.bondling_mode = mode
                self.assertEqual(self.replay(task.I_CAP_AGAIN), [(task.I_CAP_AGAIN.name, 1)])
        self.assertEqual(task.device.click_record_clear.call_count, 2)
        task.screenshot.assert_not_called()
        task.click.assert_not_called()
