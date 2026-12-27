"""六道入口、任务限制与不同确认弹窗的离线检查。"""
from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch

from module.exception import GameStuckError, TaskEnd
from module.server.i18n import Addition
from module.server.log_stats import LogStatsParser
from tasks.GlobalGame.assets import GlobalGameAssets
from tasks.SixRealms.assets import SixRealmsAssets as A
from tasks.SixRealms.config import SixRealms, SixRealmsType
from tasks.SixRealms.moon_sea.moon_sea import MoonSeaExhausted
from tasks.SixRealms.page import handle_sr_confirm_tip
from tasks.SixRealms.script_task import ScriptTask
from tasks.base_task import BaseTask


class TestSixRealmsGate(TestCase):
    def setUp(self):
        t = self.task = object.__new__(ScriptTask)
        self.conf = SixRealms()
        t.config = Mock()
        t.config.model.six_realms = self.conf
        t.start_time = datetime.now()
        t.switch_current_soul = Mock()
        t.finish_task_navigation = Mock()
        t.set_next_run = Mock()
        for name in ('pure_buddha', 'peacock_kingdom', 'moon_sea'):
            t.__dict__[name] = Mock()

    def test_old_config_and_labels(self):
        c = SixRealms.model_validate({'six_realms_gate': {'limit_count': 1}})
        self.assertEqual(c.six_realms_gate.six_realms_type, SixRealmsType.MOON_SEA)
        self.assertTrue(c.six_realms_gate.pb_mistery_imitate_enable)
        self.assertIsNot(c.switch_soul_config, c.pb_switch_soul_conf)
        self.assertIsNot(c.pk_switch_soul_conf, c.pb_switch_soul_conf)
        labels = Addition.load_additions()['zh-CN']
        for key in ('PureBuddha', 'pb_switch_soul_conf', 'pb_mistery_imitate_enable',
                    'pb_mistery_imitate_enable_help', 'six_realms_type_help'):
            self.assertIn('净佛刹', labels[key])
        self.assertEqual(LogStatsParser._format_six_realms_task_name('Pure Buddha'), 'PureBuddha')

    def test_peacock_respects_count_even_if_double_is_set(self):
        t = self.task
        self.conf.six_realms_gate.six_realms_type = SixRealmsType.PEACOCK_KINGDOM
        self.conf.six_realms_gate.double_rewards_only = True
        t.peacock_kingdom.run.side_effect = [None, AssertionError('超出孔雀国设定次数')]
        with self.assertRaises(TaskEnd):
            t.run()
        t.peacock_kingdom.run.assert_called_once()
        self.assertIs(t.switch_current_soul.call_args.args[0], self.conf.pk_switch_soul_conf)

    def test_moon_double_quota_still_controls_rounds(self):
        t = self.task
        self.conf.six_realms_gate.double_rewards_only = True
        t.moon_sea.run.side_effect = [None, MoonSeaExhausted()]
        with self.assertRaises(TaskEnd):
            t.run()
        self.assertEqual(t.moon_sea.run.call_count, 2)
        t.finish_task_navigation.assert_called_once()

    def test_pure_buddha_dispatch_and_count(self):
        t = self.task
        gate = self.conf.six_realms_gate
        gate.six_realms_type = SixRealmsType('PureBuddha')
        gate.double_rewards_only = True
        gate.limit_count = 2
        t.pure_buddha.run.side_effect = [None, None, AssertionError('超出净佛刹设定次数')]
        with self.assertRaises(TaskEnd):
            t.run()
        self.assertEqual(t.pure_buddha.run.call_count, 2)
        self.assertIs(t.switch_current_soul.call_args.args[0], self.conf.pb_switch_soul_conf)
        t.finish_task_navigation.assert_called_once()
        t.set_next_run.assert_called_once_with('SixRealms', success=True, finish=True)


class TestSixRealmsTip(TestCase):
    def test_lock_click_limit_uses_real_click_return_value(self):
        t = object.__new__(BaseTask)
        t.device, t.screenshot = Mock(), Mock()
        t.appear = Mock(return_value=True)
        with patch('tasks.base_task.sleep'), patch('time.monotonic', side_effect=range(100)):
            with self.assertRaises(GameStuckError):
                t.ui_click_until_appear(A.I_BOSS_TEAM_UNLOCK, page_check=A.I_PB_BATTLE_FIRE,
                                        expected_present=False, interval=0.8, timeout=20, max_clicks=3)
        self.assertEqual(t.device.click.call_count, 3)

    def test_purchase_never_confirms_even_without_checkbox(self):
        for checkbox in (False, True):
            t = Mock()
            visible = [A.I_SR_CHECK_BUY_BOX, A.I_SR_SELECT_ENSURE_SHORT, GlobalGameAssets.I_UI_CANCEL]
            if checkbox:
                visible.append(A.I_SR_NOT_TIP)
            t.appear.side_effect = lambda rule, **kw: rule in visible
            t.appear_then_click.side_effect = lambda rule, **kw: t.appear(rule)
            self.assertTrue(handle_sr_confirm_tip(t))
            t.ui_click_until_appear.assert_not_called()
            clicked = [c.args[0] for c in t.appear_then_click.call_args_list + t.click.call_args_list]
            self.assertIn(GlobalGameAssets.I_UI_CANCEL, clicked)
            self.assertNotIn(A.I_SR_SELECT_ENSURE_SHORT, clicked)
            if checkbox:
                t.screenshot.assert_called_once()

    def test_missing_cancel_does_not_fall_through(self):
        t = Mock()
        t.appear.side_effect = lambda rule, **kw: rule in (A.I_SR_CHECK_BUY_BOX, A.I_SR_SELECT_ENSURE_SHORT)
        t.appear_then_click.return_value = False
        self.assertTrue(handle_sr_confirm_tip(t))
        t.ui_click_until_appear.assert_not_called()

    def test_ordinary_short_confirmation_still_works(self):
        t = Mock()
        t.appear.side_effect = lambda rule, **kw: rule is A.I_SR_SELECT_ENSURE_SHORT
        self.assertTrue(handle_sr_confirm_tip(t))
        t.ui_click_until_appear.assert_called_once()
        self.assertIs(t.ui_click_until_appear.call_args.args[0], A.I_SR_SELECT_ENSURE_SHORT)
