"""用离线画面序列验证斗技的匹配、练习和停止条件。"""
from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

from tasks.Duel import script_task as duel
from tasks.Duel.config import Duel, DuelConfig


class DuelLimits(TestCase):
    def setUp(self):
        t = self.task = duel.ScriptTask.__new__(duel.ScriptTask)
        t.device = Mock()
        t.conf = Duel()
        t.start_time = datetime.now()
        t.limit_time = timedelta(minutes=20)
        t.screenshot = Mock()
        t.appear = Mock(return_value=False)
        t.appear_then_click = Mock(return_value=True)
        t.click = Mock()
        t.ui_click_until_disappear = Mock()
        t.is_in_battle_prepare = Mock(return_value=False)
        t.is_battle_end = Mock(return_value=False)
        t.is_in_real_battle = Mock(return_value=False)
        sleep = patch.object(duel, 'sleep')
        sleep.start()
        self.addCleanup(sleep.stop)

    def test_entrance_message_is_verified_and_bounded(self):
        t = self.task
        t._dismiss_entrance_message()
        t.click.assert_not_called()
        t.appear.side_effect = lambda r: r is t.I_DUEL_MAIN_UESLESS_MESSAGE and not t.screenshot.called
        t._dismiss_entrance_message()
        t.click.assert_called_once()
        t.screenshot.assert_called_once()
        t.appear.side_effect = lambda r: r is t.I_DUEL_MAIN_UESLESS_MESSAGE
        t.click.reset_mock()
        with self.assertRaises(duel.GameStuckError):
            t._dismiss_entrance_message()
        self.assertEqual(t.click.call_count, 3)

    def test_defaults_and_range(self):
        self.assertEqual(self.task.conf.duel_config.matchmaking_timeout_seconds, 60)
        self.assertEqual(self.task.conf.duel_celeb_config.celeb_star, 0)
        self.assertFalse(self.task.conf.duel_celeb_config.practice_test)
        for value in (0, 9, 301):
            config = DuelConfig(matchmaking_timeout_seconds=value)
            self.assertEqual(config.matchmaking_timeout_seconds, 60)

    def test_success_at_timeout_does_not_cancel(self):
        t = self.task
        t.is_in_battle_prepare.side_effect = [False, False, True]
        t.appear.side_effect = lambda rule: rule is t.I_EXIT_WAITING
        with patch.object(duel, 'monotonic', side_effect=[0, 1, 61]):
            self.assertTrue(t.enter_battle())
        t.appear_then_click.assert_not_called()
        t.ui_click_until_disappear.assert_not_called()

    def test_match_during_cancel_even_if_click_failed(self):
        t = self.task
        for result in (True, False):
            t.appear_then_click.reset_mock()
            t.appear_then_click.return_value = result
            t.is_in_battle_prepare.side_effect = [False, False, False, True]
            t.appear.side_effect = lambda rule: rule is t.I_EXIT_WAITING
            with patch.object(duel, 'monotonic', side_effect=[0, 1, 61]):
                self.assertTrue(t.enter_battle())
            t.appear_then_click.assert_called_once_with(t.I_EXIT_WAITING, interval=0)
            t.ui_click_until_disappear.assert_not_called()

    def test_cancel_only_requeues_on_confirmed_lobby(self):
        t = self.task
        t.screenshot.side_effect = lambda: None
        t.is_in_battle_prepare.side_effect = [False, False, False, False, False, True]
        t.appear.side_effect = lambda r: r is (t.I_EXIT_WAITING if t.screenshot.call_count < 4 else t.I_D_BATTLE)
        with patch.object(duel, 'monotonic', side_effect=[0, 1, 61, 62]):
            self.assertTrue(t.enter_battle())
        t.appear_then_click.assert_called_once_with(t.I_EXIT_WAITING, interval=0)
        t.ui_click_until_disappear.assert_called_once_with(t.I_D_BATTLE, interval=1.2)

    def test_practice_never_falls_back_to_ranked(self):
        t = self.task
        t.conf.duel_celeb_config.practice_test = True
        self.assertFalse(t.can_start_duel())
        t.appear.side_effect = lambda r: r is t.I_BATTLE_WITH_TRAIN
        with patch.object(t, 'get_and_update_cur_score', return_value=100):
            self.assertTrue(t.can_start_duel())
        t.appear_then_click.return_value = False
        self.assertFalse(t.enter_battle())
        t.ui_click_until_disappear.assert_not_called()
        t.click.assert_not_called()

    def test_practice_selects_ban_only(self):
        t = self.task
        t.conf.duel_celeb_config.practice_test = True
        t.is_in_battle_prepare.side_effect = [False, True]
        self.assertTrue(t.enter_battle())
        t.appear_then_click.assert_called_once_with(t.I_BATTLE_WITH_TRAIN, interval=1.2)
        t.click.assert_called_once_with(t.C_SELECT_BAN, interval=1.2)
        t.ui_click_until_disappear.assert_not_called()

    def test_star_goal_priority_and_unreadable(self):
        t = self.task
        t.conf.duel_celeb_config.celeb_battle = True
        t.conf.duel_celeb_config.celeb_star = 8
        t.current_score = 3800
        t.appear.side_effect = lambda r: r is t.I_D_CELEB_STAR
        for value, allowed, reached in [('名士 7星', True, False), ('名仕8', False, True), ('', False, False)]:
            t.score_reached = False
            with patch.object(t.O_D_CELEB, 'ocr', return_value=value):
                self.assertEqual(t.can_start_duel(), allowed)
                self.assertEqual(t.score_reached, reached)

    def test_legacy_score_goal_and_honor(self):
        t = self.task
        with patch.object(t.O_D_SCORE, 'ocr', return_value=(2000, 1000, 3000)):
            self.assertFalse(t.can_start_duel())
            self.assertTrue(t.score_reached)
        t.appear.return_value = True
        with patch.object(t.O_D_HONOR, 'ocr', return_value=(0, 0, 0)):
            self.assertFalse(t.check_honor())

    def test_both_honors_required_and_window_restored(self):
        t = self.task
        t.is_celeb = True
        t.appear.return_value = True
        roi = list(t.O_D_CELEB_HONOR.roi)
        full = (100, 0, 100)
        for one, two, expected in [(full, full, True), (full, (10, 90, 100), False), ((0, 0, 0), full, False)]:
            with patch.object(t.O_D_CELEB_HONOR, 'ocr', side_effect=[one, two]):
                self.assertEqual(t.check_honor(), expected)
            self.assertEqual(list(t.O_D_CELEB_HONOR.roi), roi)
