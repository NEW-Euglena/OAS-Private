"""模拟奖励详情、未知页交替点击与导航重试上限。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from module.atom.scatter import RuleScatter
from module.exception import GameNotRunningError, GameStuckError
from tasks.Component.GeneralBattle.general_battle import BattleAction, GeneralBattle
from tasks.GameUi.default_pages import handle_battle_reward_page, page_battle_result, reward_details_visible
from tasks.GameUi.navigator import GameUi
from tasks.GameUi.session import NavigatorSession
from tasks.GlobalGame.assets import GlobalGameAssets as G


class NavigationRecoveryTests(unittest.TestCase):
    def assert_first_detail_click(self, task):
        task.click.assert_called_once()
        self.assertEqual(task.click.call_args.kwargs, {'interval': 1.5})
        rule, = task.click.call_args.args
        self.assertIsInstance(rule, RuleScatter)
        self.assertIn(rule.polygon, (GeneralBattle.C_REWARD_DETAIL_LEFT.polygon,
                                     GeneralBattle.C_REWARD_DETAIL_RIGHT.polygon))

    def setUp(self):
        self.task = t = GameUi.__new__(GameUi)
        t.navigator = NavigatorSession('test')
        t.device = Mock()
        t.device.app_lost_login.return_value = False
        t.config = Mock()
        t.appear = Mock(return_value=False)
        t.maybe_screenshot = Mock()
        t.click = Mock(return_value=True)
        t._execute_action = Mock(return_value=False)
        sleep = patch('tasks.GameUi.navigator.time.sleep')
        sleep.start()
        self.addCleanup(sleep.stop)

    def test_blank_retries_do_not_restart_after_no_match(self):
        t = self.task
        for _ in range(3):
            self.assertTrue(t.close_unknown_pages())
        for _ in range(4):
            self.assertFalse(t.close_unknown_pages())
        self.assertEqual(t.click.call_count, 3)
        self.assertTrue(all(call.args[0] is G.C_BLANK_CLOSE for call in t.click.call_args_list))
        self.assertEqual(t.navigator.unknown_close_history, ['blank_area_close'] * 3)

    def test_mixed_buttons_share_limit(self):
        t = self.task
        targets = [G.I_UI_BACK_YELLOW, G.I_UI_BACK_RED, G.I_CHAT_CLOSE_BUTTON]
        for i in range(6):
            t._execute_action.side_effect = lambda a, **kw: a is targets[i % 3]
            self.assertTrue(t.close_unknown_pages())
        self.assertFalse(t.close_unknown_pages())
        t.click.assert_not_called()
        t.device.app_lost_login.return_value = True
        with self.assertRaises(GameNotRunningError):
            t.close_unknown_pages()

    def test_throttle_does_not_spend_retry_or_click_underneath(self):
        t = self.task
        t.appear.side_effect = lambda rule: rule is GeneralBattle.I_REWARD_PARTICULARS_ORCHI
        t.click.return_value = False
        self.assertFalse(t.close_unknown_pages())
        self.assertEqual(t.navigator.unknown_close_history, [])
        t._execute_action.assert_not_called()
        self.assert_first_detail_click(t)

    def test_navigation_shares_detail_attempts_between_hook_and_unknown(self):
        t = self.task
        t.appear.side_effect = lambda rule: rule is GeneralBattle.I_END_FIX_2
        with patch('tasks.GameUi.default_pages.random') as rng:
            rng.choice.return_value = True
            self.assertTrue(handle_battle_reward_page(t))
            self.assertTrue(t.close_unknown_pages())
            self.assertTrue(t.close_unknown_pages())
            self.assertFalse(handle_battle_reward_page(t))
            self.assertFalse(t.close_unknown_pages())
            rng.choice.assert_called_once_with((True, False))
        self.assertEqual(t.navigator.unknown_close_history, ['reward_details'] * 3)
        self.assertEqual([call.args[0].roi_front for call in t.click.call_args_list],
                         [GeneralBattle.C_REWARD_DETAIL_LEFT.roi_front,
                          GeneralBattle.C_REWARD_DETAIL_RIGHT.roi_front,
                          GeneralBattle.C_BATTLE_STATE_CONTINUE.roi_front])
        t._execute_action.assert_not_called()

    def test_result_page_hook_checks_details_before_ordinary_click(self):
        t = self.task
        hook, = page_battle_result.on_enter_success
        with patch('tasks.GameUi.default_pages.settlement_random_click') as normal:
            t.appear.side_effect = lambda rule: rule is GeneralBattle.I_END_FIX_2
            self.assertTrue(hook(t))
            self.assert_first_detail_click(t)
            normal.assert_not_called()
            t.appear.side_effect = None
            self.assertIs(hook(t), normal.return_value)
            normal.assert_called_once_with()

    def test_previous_and_new_detail_rules_preempt_other_actions(self):
        t = self.task
        t.appear_then_click = Mock()
        for target in (GeneralBattle.I_END_FIX_1, GeneralBattle.I_END_FIX_2,
                       GeneralBattle.I_END_FIX_3, GeneralBattle.I_REWARD_PARTICULARS_ORCHI):
            t.navigator.unknown_close_history.clear()
            t.appear.side_effect = lambda rule: rule is target
            self.assertTrue(reward_details_visible(t))
            self.assertTrue(handle_battle_reward_page(t))
        t.appear_then_click.assert_not_called()
        self.assertEqual(t.click.call_count, 4)

    def test_result_details_preempt_elapsed_click_timer_and_preserve_outcome(self):
        t = GeneralBattle.__new__(GeneralBattle)
        for target in (t.I_END_FIX_1, t.I_REWARD_PARTICULARS_ORCHI):
            with self.subTest(detail=target.name):
                t.appear = lambda rule, **kwargs: rule is target
                t.click = Mock()
                timer = Mock()
                timer.reached.return_value = True
                context = SimpleNamespace(last_page=page_battle_result, is_win=False,
                                          result_click_timer=timer, reward_detail_timer=None)
                self.assertIs(t._handle_result(context, None), BattleAction.CONTINUE)
                self.assert_first_detail_click(t)
                self.assertFalse(context.is_win)
                timer.reached.assert_not_called()

    def test_battle_details_do_not_double_click_or_wait_forever(self):
        t = GeneralBattle.__new__(GeneralBattle)
        t.appear = lambda rule: rule is t.I_REWARD_PARTICULARS_ORCHI
        t.click = Mock()
        t.appear_then_click = Mock()
        context = SimpleNamespace(reward_detail_timer=None)
        self.assertIs(t._handle_reward(context, None), BattleAction.CONTINUE)
        self.assert_first_detail_click(t)
        t.appear_then_click.assert_not_called()
        context.reward_detail_timer = Mock()
        context.reward_detail_timer.reached.return_value = True
        with self.assertRaises(GameStuckError):
            t._handle_reward(context, None)
        t.appear = Mock(return_value=False)
        self.assertFalse(t._close_reward_details(context))
        self.assertIsNone(context.reward_detail_timer)
