"""离线复现玩法页、宴会标志波动和道馆连战退出。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tasks.Dokan import script_task as dokan
from tasks.GuildBanquet import script_task as banquet
from tasks.TrueOrochi import script_task as snake


class TestTrueOrochi(TestCase):
    def setUp(self):
        self.task = snake.ScriptTask.__new__(snake.ScriptTask)
        self.task.goto_page = Mock()
        self.task.click = Mock()
        self.task.screenshot = Mock()
        self.task.config = Mock()
        self.task.check_times = Mock()
        self.task.check_true_orochi = Mock(return_value=False)
        self.task.get_true_orochi = Mock(return_value=False)
        self.conf = self.task.config.true_orochi.true_orochi_config

    def check(self, frames):
        t = self.task
        def visible(rule):
            frame = frames[t.screenshot.call_count - 1]
            if rule is t.I_CHECK_EXPLORATION:
                return frame != 'other'
            if rule is t.I_ST_PLAY_TITLE:
                return frame in ('yes', 'no')
            return rule is t.I_ST_MODULE and frame == 'yes'
        t.appear = visible
        with patch.object(snake, 'sleep'):
            return t._weekly_entry_available()

    def test_only_count_stable_frames_on_play_tab(self):
        self.assertTrue(self.check(['tab', 'no', 'yes', 'yes']))
        self.task.click.assert_called_once_with(self.task.C_ST_PLAY_TAB, interval=1)
        self.task.screenshot.reset_mock()
        self.assertFalse(self.check(['no', 'no']))
        self.task.screenshot.reset_mock()
        self.assertIsNone(self.check(['no', 'other', 'no', 'tab']))

    def test_no_attempt_does_not_trigger_tenth_floor(self):
        self.conf.current_success = 0
        t = self.task
        t._weekly_entry_available = Mock(return_value=False)
        with self.assertRaises(snake.TaskEnd):
            t.run()
        t.get_true_orochi.assert_not_called()
        t.check_times.assert_called_once_with(True, exhausted=True)

    def test_stale_full_count_needs_positive_evidence(self):
        t = self.task
        for available in (None, True):
            self.conf.current_success = 2
            t._weekly_entry_available = Mock(return_value=available)
            with self.assertRaises(snake.TaskEnd):
                t.run()
            self.assertEqual(t.get_true_orochi.called, available is True)


class TestBanquet(TestCase):
    def setUp(self):
        t = self.task = banquet.ScriptTask.__new__(banquet.ScriptTask)
        t.device = Mock()
        t.screenshot = Mock()
        t.goto_page = Mock()
        t.get_current_page = Mock(return_value=banquet.pages.page_guild)
        t._banquet_flag_visible = Mock(return_value=False)

    def check(self, moments):
        t = self.task
        with patch.object(banquet.time, 'monotonic', side_effect=moments), patch.object(banquet.time, 'sleep'):
            return t._banquet_ended()

    def test_does_not_stop_on_flag_refresh(self):
        self.task._banquet_flag_visible.side_effect = [False, True]
        self.assertFalse(self.check([0, 1]))

    def test_end_after_five_seconds(self):
        self.assertTrue(self.check([0, 1, 2, 3, 4, 5]))

    def test_network_delay_or_leaving_page_resets_evidence(self):
        self.assertFalse(self.check([0, 6]))
        self.task.get_current_page.return_value = None
        self.assertFalse(self.check([0, 1]))
        self.task.goto_page.assert_called_once_with(banquet.pages.page_guild)


class TestDokan(TestCase):
    def test_exit_matcher_handles_continuous_battle(self):
        t = dokan.ScriptTask.__new__(dokan.ScriptTask)
        config = SimpleNamespace(continuous_battle=True)
        t._evaluate_exit_matcher = Mock(return_value=True)
        for win, expected in [(True, dokan.BattleAction.EXIT_WIN), (False, dokan.BattleAction.EXIT_LOSE)]:
            result = t._handle_missing_battle_page(SimpleNamespace(is_win=win, last_page=None), config, object())
            self.assertEqual(result, expected)
        t._evaluate_exit_matcher.return_value = False
        result = t._handle_missing_battle_page(SimpleNamespace(last_page=None), config, object())
        self.assertEqual(result, dokan.BattleAction.CONTINUE)
