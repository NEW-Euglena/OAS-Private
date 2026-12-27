"""净佛刹页面、局内分支及结算的离线回放。"""
from copy import deepcopy
from itertools import count
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from module.exception import GameStuckError
from tasks.Component.GeneralBattle.general_battle import BattleAction
from tasks.GameUi.default_pages import page_main
from tasks.SixRealms.config import SixRealms
from tasks.SixRealms.pure_buddha import page as pages
from tasks.SixRealms.pure_buddha.pure_buddha import PureBuddha
from tasks.SixRealms.script_task import ScriptTask


class TestPureBuddha(TestCase):
    def setUp(self):
        t = self.task = object.__new__(PureBuddha)
        t.config = Mock()
        t.config.model.six_realms = SixRealms()
        self.gate = t.config.model.six_realms.six_realms_gate
        t.device = Mock()
        t.before_run = Mock()
        t.screenshot = Mock()
        self.visible = set()
        t.appear = lambda rule, **kw: rule in self.visible
        t.click = Mock(return_value=True)
        t.appear_then_click = Mock(side_effect=lambda rule, **kw: t.appear(rule) and t.click(rule, **kw))
        t.goto_page = Mock()
        t.get_current_page = Mock()
        t.detect_page_in = Mock()
        t.enter_battle = Mock(return_value=True)
        t.run_general_battle = Mock(return_value=True)
        t.ui_click_until_appear_or_timeout = Mock(return_value=True)
        t.prepare_appear_cache = Mock()
        timer = patch('tasks.SixRealms.pure_buddha.pure_buddha.time')
        self.addCleanup(timer.stop)
        self.clock = timer.start()
        self.clock.monotonic.side_effect = count(step=0.25)

    def clicks(self):
        return [call.args[0] for call in self.task.click.call_args_list]

    def test_entry_and_map_are_distinct(self):
        t = self.task
        self.visible = {t.I_SR_PURE_BUDDHA_REALM_INFO, t.I_PB_START}
        self.assertFalse(t.match_page_once(pages.page_pure_buddha_realm))
        self.visible.add(t.I_PB_CHECK_MAIN)
        self.assertTrue(t.match_page_once(pages.page_pure_buddha_realm))
        self.assertFalse(t.match_page_once(pages.page_pb_main))
        self.visible = {t.I_PB_CHECK_MAIN}
        self.assertTrue(t.match_page_once(pages.page_pb_main))
        self.assertFalse(t.match_page_once(pages.page_pure_buddha_realm))
        for button in (t.I_PB_CONFIRM, t.I_PB_OPEN60, t.I_PB_WEAPON_SELECT, t.I_PB_SKILL_SELECT):
            self.visible = {button}
            self.assertTrue(t.match_page_once(pages.page_pb_prepare))
            self.assertEqual(pages.page_pb_prepare.category, 'pure_buddha')

    def test_start_through_boss_must_return_to_entry(self):
        t = self.task
        self.visible = {t.I_PB_START, t.I_PB_LAND_FIRE, t.I_PB_LAND_TEMPER, t.I_PB_BATTLE_FIRE}
        t._detect_pb_page = Mock(side_effect=[
            pages.page_pure_buddha_realm, pages.page_pb_prepare, pages.page_pb_main,
            pages.page_pb_temper_land, pages.page_pb_boss, None, pages.page_pure_buddha_realm])
        t.run()
        self.assertEqual(self.clicks().count(t.I_PB_START), 1)
        self.assertIn(t.I_PB_LAND_TEMPER, self.clicks())
        self.assertNotIn(t.I_PB_LAND_FIRE, self.clicks())
        t.enter_battle.assert_called_once_with(t.I_PB_BATTLE_FIRE, boss_unlock=t.I_BOSS_TEAM_UNLOCK)
        t.run_general_battle.assert_called_once_with(battle_key='boss', exit_matcher=pages.page_pure_buddha_realm)
        self.assertEqual(t._detect_pb_page.call_count, 7)

    def test_resume_existing_battle_skips_preparation(self):
        t = self.task
        t._detect_pb_page = Mock(side_effect=[pages.page_battle, pages.page_pure_buddha_realm])
        t.run()
        t.enter_battle.assert_not_called()
        t.run_general_battle.assert_called_once()
        self.assertNotIn(t.C_PB_CHAOS_MARK, self.clicks())

    def test_continue_wins_over_start(self):
        t = self.task
        self.visible = {t.I_PB_CONTINUE, t.I_PB_START}
        t.run_on_pb()
        self.assertEqual(self.clicks(), [t.I_PB_CONTINUE])

    def test_open60_cannot_finish_a_round_or_match_the_map(self):
        t = self.task
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        for rule in (t.I_PB_CHECK_MAIN, t.I_PB_OPEN60):
            x, y, w, h = rule.roi_front
            image[y:y + h, x:x + w] = rule.image
        t.appear = lambda rule: deepcopy(rule).template_match(image)
        self.assertTrue(t.match_page_once(pages.page_pb_prepare))
        self.assertFalse(t.match_page_once(pages.page_pure_buddha_realm))
        self.assertFalse(t.match_page_once(pages.page_pb_main))
        self.assertFalse(t._evaluate_exit_matcher(pages.pb_battle_exit))

    def test_battle_duration_is_separate_from_page_stagnation(self):
        t = self.task
        self.visible = {t.I_PB_BATTLE_FIRE}
        self.clock.monotonic.side_effect = lambda: self.now
        self.now = 0
        t._detect_pb_page = Mock(side_effect=[pages.page_pb_boss, pages.page_pure_buddha_realm])
        t.run_general_battle.side_effect = lambda **kw: setattr(self, 'now', 180)
        t.run()
        t.run_general_battle.assert_called_once()

    def test_no_boss_retry_on_delayed_return_and_no_false_completion(self):
        t = self.task
        self.visible = {t.I_PB_BATTLE_FIRE}
        self.clock.monotonic.side_effect = count(step=10)
        t._detect_pb_page = Mock(return_value=pages.page_pb_boss)
        with self.assertRaises(GameStuckError):
            t.run()
        t.run_general_battle.assert_called_once()

    def test_failed_battle_entry_and_lost_page_are_bounded(self):
        t = self.task
        self.clock.monotonic.side_effect = count(step=10)
        t.enter_battle.return_value = False
        self.visible = {t.I_PB_BATTLE_FIRE}
        for page in (None, pages.page_pb_boss):
            t._detect_pb_page = Mock(return_value=page)
            with self.assertRaises(GameStuckError):
                t.run()
            t.run_general_battle.assert_not_called()

    def test_non_elite_chaos_skips_and_elite_marks_once(self):
        t = self.task
        t.run_on_pb_chaos()
        t.goto_page.assert_called_once_with(pages.page_pb_main, accepted_pages=(pages.page_pb_boss,))
        t.enter_battle.assert_not_called()
        self.visible = {t.I_PB_ELITE_FLAG, t.I_PB_BATTLE_FIRE}
        t.get_current_page.return_value = pages.page_battle
        t.run_on_pb_chaos()
        t.run_general_battle.assert_called_once_with(battle_key='elite', exit_matcher=pages.pb_battle_exit)
        t._mark_once('elite')
        self.assertEqual(self.clicks().count(t.C_PB_CHAOS_MARK), 1)

    def test_normal_fight_mark_once_and_fourth_skill(self):
        t = self.task
        self.visible = {t.I_PB_BATTLE_FIRE, t.I_SELECT_3, t.I_SKILL_REFRESH}
        t.run_on_pb_battle()
        t._mark_once('normal')
        t._mark_once('normal')
        context = SimpleNamespace(is_win=False)
        self.assertEqual(t._select_battle_skill(context), BattleAction.CONTINUE)
        self.assertTrue(context.is_win)
        self.assertEqual(self.clicks(), [t.C_PB_CHAOS_MARK, t.I_SELECT_3])

    def test_imitate_off_skips_both_features(self):
        t = self.task
        self.visible = {t.I_PB_MISTERY_IMITATE, t.I_PB_MISTERY_SKILL_POWER}
        self.gate.pb_mistery_imitate_enable = False
        t.run_on_pb_mistery_land()
        t._mark_once('normal')
        t.goto_page.assert_called_once_with(pages.page_pb_main, accepted_pages=(pages.page_pb_boss,))
        t.click.assert_not_called()

    def test_imitate_success_uses_real_reward_click_only_once(self):
        t = self.task
        self.visible = {t.I_PB_MISTERY_IMITATE, t.I_PB_MISTERY_SKILL_POWER}
        frames = iter([{t.I_PB_MISTERY_IMITATE}, {t.I_MISTERY_IMITATE_SUCCESS}])
        t.screenshot.side_effect = lambda: setattr(self, 'visible', next(frames))
        t.run_on_pb_mistery_land()
        self.assertEqual(self.clicks()[:2], [t.I_PB_MISTERY_SKILL_POWER, t.I_PB_MISTERY_IMITATE])
        self.assertEqual(t.click.call_count, 3)
        t.goto_page.assert_called_once()

    def test_imitate_retries_are_limited(self):
        t = self.task
        self.visible = {t.I_PB_MISTERY_IMITATE, t.I_PB_MISTERY_SKILL_POWER}
        t.run_on_pb_mistery_land()
        self.assertEqual(self.clicks().count(t.I_PB_MISTERY_IMITATE), 3)
        t.goto_page.assert_called_once()

    def test_reward_and_prompt_are_safe_outside_battle(self):
        t = self.task
        t._detect_pb_page = Mock(side_effect=[pages.page_reward, pages.page_pure_buddha_realm])
        t.run()
        t.click.assert_called_once()
        self.assertTrue(hasattr(t.click.call_args.args[0], 'coord'))

    def test_previous_tasks_reward_does_not_skip_a_round(self):
        t = self.task
        self.visible = {t.I_PB_START, t.I_PB_BATTLE_FIRE}
        t.get_current_page.side_effect = [pages.page_reward, page_main, pages.page_pure_buddha_realm,
                                          pages.page_pb_boss]
        t.detect_page_in.return_value = pages.page_pure_buddha_realm
        t.run()
        t.goto_page.assert_called_once_with(pages.page_pure_buddha_realm)
        self.assertIn(t.I_PB_START, self.clicks())
        t.run_general_battle.assert_called_once()

    def test_reward_on_map_does_not_prove_boss_completion(self):
        t = self.task
        t._detect_pb_page = Mock(side_effect=[pages.page_pb_main, pages.page_reward,
                                              pages.page_pure_buddha_realm])
        with self.assertRaises(GameStuckError):
            t.run()
        t.run_general_battle.assert_not_called()

    def test_gate_is_visible_for_outer_task_handoff(self):
        with patch.object(ScriptTask, 'check_costume'):
            task = ScriptTask(self.task.config, self.task.device)
        task.screenshot = Mock()
        task.prepare_appear_cache = Mock()
        task.appear = lambda rule, **kw: rule in {self.task.I_PB_CHECK_MAIN, self.task.I_PB_START}
        task._next_navigation_task = Mock(return_value='DailyTrifles')
        task.goto_page = Mock()
        gate = pages.page_pure_buddha_realm
        self.assertEqual(task.get_current_page(), gate)
        self.assertTrue(task._build_path(gate, page_main))
        self.assertTrue(task.finish_task_navigation())
        task.goto_page.assert_not_called()

    def test_boss_title_is_a_reward_and_purchase_popup_goes_first(self):
        with patch.object(PureBuddha, 'check_costume'):
            t = PureBuddha(self.task.config, self.task.device)
        original = pages.page_reward.recognizer
        t.before_run()
        reward = t.navigator.resolve_page(pages.page_reward)
        first = reward.recognizer
        t.before_run()
        self.assertIs(reward.recognizer, first)
        self.assertIs(pages.page_reward.recognizer, original)
        visible = {t.I_MS_BOSS_REWARD_TITLE}
        t.appear = lambda rule, **kw: rule in visible
        t.prepare_appear_cache = Mock()
        self.assertTrue(t.match_page_once(reward))
        visible.update({t.I_SR_CHECK_BUY_BOX, t.I_SR_TIP_CANCEL})
        t.click = Mock(return_value=True)
        t.appear_then_click = Mock(return_value=True)
        self.assertEqual(t._handle_reward(SimpleNamespace(), None), BattleAction.CONTINUE)
        t.click.assert_called_once_with(t.I_SR_TIP_CANCEL, interval=1.5)
        t.appear_then_click.assert_not_called()

    def test_navigation_and_two_battles_with_real_handlers(self):
        """只模拟屏幕和设备，实际执行导航、战斗、奖励和购买弹窗处理。"""
        config = SimpleNamespace(model=SimpleNamespace(six_realms=SixRealms()),
                                 global_game=SimpleNamespace(costume_config=None,
                                                             battle=SimpleNamespace(battle_timeout=420)))
        device = Mock(image=np.zeros((720, 1280, 3), dtype=np.uint8), detect_record=set())
        with patch.object(PureBuddha, 'check_costume'):
            task = PureBuddha(config, device)
        t = task
        flow = [
            ([t.I_PB_CHECK_MAIN, t.I_SR_PURE_BUDDHA_REALM_INFO, t.I_PB_CONTINUE], t.I_PB_CONTINUE),
            ([t.I_PB_CONFIRM], t.I_PB_CONFIRM),
            ([t.I_PB_CHECK_MAIN, t.I_PB_OPEN60, t.I_PB_START], t.I_PB_OPEN60),
            ([t.I_PB_WEAPON_SELECT], t.I_PB_WEAPON_SELECT),
            ([t.I_PB_SKILL_SELECT], t.I_PB_SKILL_SELECT),
            ([t.I_PB_CHECK_MAIN, t.I_PB_LAND_FIRE], t.I_PB_LAND_FIRE),
            ([t.I_PB_TITLE_BATTLE], t.C_NPC_FIRE_RIGHT),
            ([t.I_PB_BATTLE_FIRE, t.I_BATTLE_TEAM_UNLOCK], t.I_BATTLE_TEAM_UNLOCK),
            ([t.I_PB_BATTLE_FIRE], t.I_PB_BATTLE_FIRE),
            ([t.I_BATTLE_INFO], t.C_PB_CHAOS_MARK),
            ([t.I_SELECT_3, t.I_SKILL_REFRESH], t.I_SELECT_3),
            ([t.I_PB_TITLE_BOSS, t.I_PB_BATTLE_FIRE, t.I_BOSS_TEAM_UNLOCK], t.I_BOSS_TEAM_UNLOCK),
            ([t.I_PB_TITLE_BOSS, t.I_PB_BATTLE_FIRE], t.I_PB_BATTLE_FIRE),
            ([t.I_BOSS_SKIP], t.I_BOSS_SKIP),
            ([t.I_BOSS_SHUTU, t.I_SR_DOUBLE_REWARD_USE], t.I_SR_DOUBLE_REWARD_USE),
            ([t.I_SR_CHECK_BUY_BOX, t.I_SR_SELECT_ENSURE_SHORT, t.I_UI_CONFIRM_SAMLL,
              t.I_SR_TIP_CANCEL], t.I_SR_TIP_CANCEL),
            ([t.I_PB_CHECK_MAIN, t.I_PB_START, t.I_SR_PURE_BUDDHA_REALM_INFO], None),
        ]
        step = shots = 0

        def screenshot(*args, **kwargs):
            nonlocal shots
            shots += 1
            self.assertLess(shots, 18, f'第 {step} 步没有推进')

        def click(*args, control_name=None, **kwargs):
            nonlocal step, shots
            expected = flow[step][1]
            self.assertIsNotNone(expected, '已经结算，不应再消耗体力')
            self.assertEqual(control_name, expected.name, f'第 {step} 步点击错误')
            step += 1
            shots = 0

        device.click.side_effect = click
        t.screenshot = screenshot
        t.prepare_appear_cache = Mock()
        t.appear = lambda rule, *args, **kwargs: rule in flow[step][0]
        t.ocr_appear = Mock(return_value=False)
        t.run()
        self.assertEqual(step, len(flow) - 1)
        self.assertEqual(t.current_count, 2)
