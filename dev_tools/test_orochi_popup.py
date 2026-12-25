"""离线回放御魂战后自选弹窗与普通结算的交接。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tasks.GameUi.page import page_battle, page_battle_result, page_reward
from tasks.Orochi import script_task as oro


class OrochiPopupTests(unittest.TestCase):
    def setUp(self):
        self.task = task = oro.ScriptTask.__new__(oro.ScriptTask)
        task.config = Mock()
        task.config.orochi.orochi_config.user_status = oro.UserStatus.ALONE
        task.click = Mock()
        task.appear_then_click = Mock(return_value=False)
        task.check_and_invite = Mock(return_value=True)
        self.context = SimpleNamespace(last_page=page_battle_result,
                                       battle_key='orochi_11', reward_no_battle_ts=1)
        self.cross = task.I_SOUL_CHOICE_CLOSE

    def replay(self, *frames):
        frames = iter(frames)
        self.visible = next(frames)
        self.task.appear = Mock(side_effect=lambda rule: any(rule is item for item in self.visible))
        self.task.screenshot = Mock(side_effect=lambda: setattr(self, 'visible', next(frames)))

    def test_result_and_reward_consume_popup_before_normal_actions(self):
        for handler in ('_handle_result', '_handle_reward'):
            with self.subTest(handler=handler), patch.object(oro.GeneralBattle, handler) as normal:
                self.replay([self.cross], [self.cross], [])
                self.context.reward_no_battle_ts = 1
                self.task.click.reset_mock()
                self.assertIs(getattr(self.task, handler)(self.context, None), oro.BattleAction.CONTINUE)
                normal.assert_not_called()
                self.task.click.assert_called_once_with(self.cross, interval=1)
                self.assertIsNone(self.context.reward_no_battle_ts)

    def test_unknown_frame_after_combat_rechecks_before_click(self):
        self.context.last_page = page_battle
        self.replay([self.cross], [self.cross], [])
        self.assertIs(self.task._handle_missing_battle_page(self.context, None, None), oro.BattleAction.CONTINUE)
        self.task.click.assert_called_once_with(self.cross, interval=1)

    def test_first_frame_and_non_orochi_do_not_close(self):
        for page, key in ((None, 'orochi_11'), (page_reward, 'default')):
            self.context.last_page, self.context.battle_key = page, key
            self.replay([self.cross])
            with patch.object(oro.GeneralBattle, '_handle_missing_battle_page') as normal:
                self.task._handle_missing_battle_page(self.context, None, None)
                normal.assert_called_once()
            self.task.click.assert_not_called()

    def test_transient_or_changed_frame_never_clicks_underneath(self):
        for second in ([], [self.cross, self.task.I_UI_CONFIRM], [self.cross, self.task.I_BATTLE_INFO]):
            self.replay([self.cross], second)
            with patch.object(oro.GeneralBattle, '_handle_result') as normal:
                self.assertIs(self.task._handle_result(self.context, None), oro.BattleAction.CONTINUE)
                normal.assert_not_called()
            self.task.click.assert_not_called()

    def test_existing_invite_keeps_priority(self):
        self.task.config.orochi.orochi_config.user_status = oro.UserStatus.LEADER
        self.replay([self.cross, self.task.I_UI_CONFIRM])
        self.assertIs(self.task._handle_reward(self.context, None), oro.BattleAction.CONTINUE)
        self.task.check_and_invite.assert_called_once()
        self.task.click.assert_not_called()

    def test_room_and_combat_skip_close(self):
        for guard in (self.task.I_GI_EMOJI_1, self.task.I_GI_EMOJI_2, self.task.I_BATTLE_INFO):
            self.replay([self.cross, guard])
            with patch.object(oro.GeneralBattle, '_handle_reward') as normal:
                self.task._handle_reward(self.context, None)
                normal.assert_called_once()
            self.task.click.assert_not_called()

    def test_persistent_popup_stops_at_timeout(self):
        self.replay([self.cross], [self.cross])
        with patch.object(oro, 'Timer') as timer:
            timer.return_value.start.return_value.reached.return_value = True
            with self.assertRaises(oro.GameStuckError):
                self.task._handle_result(self.context, None)
        self.task.click.assert_not_called()

    def test_solo_requires_two_new_challenge_frames_after_popup(self):
        fire = self.task.I_OROCHI_FIRE
        self.replay([], [fire], [fire, self.cross], [self.cross], [], [fire], [fire])
        with patch.object(oro, 'sleep'):
            self.assertTrue(self.task._finish_solo_settlement())
        self.assertEqual(self.task.screenshot.call_count, 6)
        self.task.click.assert_called_once_with(self.cross, interval=1)
