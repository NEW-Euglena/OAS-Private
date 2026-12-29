"""离线复现御魂结算误触、详情关窗和标注规则再生成。"""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dev_tools.assets_extract import AssetsExtractor
from module.exception import GameStuckError
from tasks.Component.GeneralBattle.general_battle import BattleAction, GeneralBattle
from tasks.GameUi.page import page_reward


class RewardClickTests(unittest.TestCase):
    def setUp(self):
        self.task = t = GeneralBattle.__new__(GeneralBattle)
        t.device = Mock()
        t.interval_timer = {}
        t.appear = Mock(return_value=False)
        t.appear_then_click = Mock(return_value=False)
        self.context = SimpleNamespace(last_page=page_reward, reward_detail_timer=None,
                                       reward_click_timer=Mock(), is_win=True)

    def test_settlement_once_per_round_and_unconfirmed_exit(self):
        from tasks.Component.GeneralBattle import general_battle as battle
        t, ctx = self.task, self.context
        ctx.settlement_seen = ctx.quick_exit = False
        ctx.prepare_click_timer = Mock()
        t._custom_pages_registered = True
        t.current_count = 0
        t._build_context = Mock(return_value=ctx)
        for name in ('screenshot', '_tick_long_battle', '_tick_timeout',
                     '_sync_prepare_click_timer', '_ensure_battle_stuck_guard'):
            setattr(t, name, Mock())
        # 模拟契灵等任务覆盖通用处理函数，不调用父类的情形。
        t._handle_result = Mock(return_value=BattleAction.CONTINUE)
        t._handle_reward = Mock(return_value=BattleAction.EXIT_WIN)
        pages = [battle.page_battle_result, battle.page_battle_result, page_reward]
        with patch.object(battle.GameUi, 'detect_page_in', side_effect=pages), \
                patch.object(battle.logger, 'info') as info:
            self.assertTrue(t.run_general_battle())
            self.assertEqual(t._handle_result.call_count, 2)
            self.assertEqual(sum(c.args == ('[通用战斗] 已确认结算',) for c in info.call_args_list), 1)
            t._reset_round_context(ctx, Mock(quick_exit=False, battle_timeout=120), continuous_count=2)
            self.assertFalse(ctx.settlement_seen)
            self.assertFalse(t._resolve_action(BattleAction.EXIT_LOSE, ctx))
            info.assert_called_with('[通用战斗] 退出时未确认结算')

    def test_fortune_close_template_only_matches_its_corner(self):
        import numpy as np
        from module.image.runtime import ImageRuntime
        rule = self.task.I_SOUL_FORTUNE_CLOSE
        runtime = ImageRuntime()
        self.addCleanup(runtime.shutdown)
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        for x, expected in ((560, False), (1116, True)):
            image[130:170, x:x+40] = rule.image
            result = runtime._match_rule_payload(image=image, rule_data=rule.to_service_payload(), threshold=None)
            self.assertEqual(result['matched'], expected)

    def test_fortune_close_never_clicks_through_during_throttle(self):
        from tasks.GameUi.default_pages import handle_battle_reward_page
        t = self.task
        t.appear.side_effect = lambda rule: rule is t.I_SOUL_FORTUNE_CLOSE
        t.click = Mock(return_value=False)
        for handler in (t._handle_reward, t._handle_result):
            self.assertIs(handler(self.context, None), BattleAction.CONTINUE)
        handle_battle_reward_page(t)
        self.assertEqual(t.click.call_count, 3)
        self.assertTrue(all(c.args[0] is t.I_SOUL_FORTUNE_CLOSE for c in t.click.call_args_list))
        t.appear_then_click.assert_not_called()

    def test_first_and_second_row_edges_are_protected(self):
        rule = self.task._reward_exclude_click
        for point in ((772, 271), (735, 306), (371, 314), (919, 212), (531, 304)):
            self.assertTrue(rule._is_excluded(*point), point)
        for row in (1, 2):
            for col in range(1, 7):
                x, y, w, h = getattr(self.task, f'C_END_{row}_{col}').roi_back
                for px in (x - 8, x + w + 7):
                    for py in (y - 8, y + h + 7):
                        self.assertTrue(rule._is_excluded(px, py), (px, py))
        self.assertFalse(rule._is_excluded(1000, 570))

    def test_only_explicit_two_percent_branch_selects_first_row(self):
        t = self.task
        rule = t._reward_exclude_click
        t.click = Mock()
        with patch.object(rule, 'coord_in_excluded', return_value=(757, 225)) as pick, \
                patch('tasks.Component.GeneralBattle.general_battle.random.random', side_effect=[0.01999, 0.02]):
            t._handle_reward(self.context, None)
            t.click.assert_not_called()
            t._handle_reward(self.context, None)
        pick.assert_called_once_with([f'C_END_1_{i}' for i in range(1, 7)])
        t.device.click.assert_called_once_with(x=757, y=225, control_name='reward_item')
        t.click.assert_called_once_with(rule)

    def test_recheck_across_pages_preserves_throttle_and_timeout(self):
        t, ctx = self.task, self.context
        t.appear.side_effect = lambda rule: rule is t.I_END_FIX_2
        with patch('module.base.timer.time.time', return_value=100) as now, \
                patch('tasks.GameUi.default_pages.random') as rng:
            rng.choice.return_value = False
            t._handle_reward(ctx, None)
            now.return_value = 100.5
            t._handle_result(ctx, None)
            self.assertEqual(t.device.click.call_count, 1)
            now.return_value = 101.7
            config = SimpleNamespace(continuous_battle=False)
            self.assertIs(t._handle_missing_battle_page(ctx, config, None), BattleAction.CONTINUE)
            now.return_value = 103.4
            t._handle_reward(ctx, None)
            now.return_value = 104.95
            t._handle_reward(ctx, None)
            now.return_value = 105.1
            with self.assertRaises(GameStuckError):
                t._handle_reward(ctx, None)
        rng.choice.assert_called_once_with((True, False))
        first, second, last = [c.kwargs for c in t.device.click.call_args_list]
        self.assertTrue(t.C_REWARD_DETAIL_RIGHT._point_in_polygon(first['x'], first['y']))
        self.assertTrue(t.C_REWARD_DETAIL_LEFT._point_in_polygon(second['x'], second['y']))
        self.assertTrue(560 <= last['x'] < 720 and 688 <= last['y'] < 704)
        self.assertEqual(t.C_BATTLE_STATE_CONTINUE.name, 'battle_state_continue')
        self.assertEqual(t.C_REWARD_DETAIL_RIGHT.name, 'reward_detail_right')
        self.assertEqual(t.C_REWARD_DETAIL_LEFT.name, 'reward_detail_left')
        t.appear_then_click.assert_not_called()
        ctx.reward_click_timer.reached.assert_not_called()

    def test_polygons_clear_item_cards_rewards_and_bottom_controls(self):
        import cv2
        import numpy as np
        # 四张报错截图中的金币、鳞片详情卡，左上头像栏和左下统计区。
        protected = [(769, 12, 356, 392), (891, 12, 359, 336),
                     (32, 14, 625, 105), (47, 624, 251, 69)]
        for rule in (self.task.C_REWARD_DETAIL_RIGHT, self.task.C_REWARD_DETAIL_LEFT):
            polygon = np.array(rule.polygon, dtype=np.int32)
            self.assertEqual(cv2.boundingRect(polygon), rule.roi_front)
            mask = np.zeros((720, 1280), dtype=np.uint8)
            cv2.fillPoly(mask, [polygon], 1)
            for x, y, w, h in [*protected, *self.task._reward_exclude_click._excluded]:
                self.assertFalse(mask[y:y+h, x:x+w].any(), (rule.name, x, y))

    def test_closed_popup_never_schedules_a_blind_followup(self):
        t, ctx = self.task, self.context
        t.click = Mock(return_value=True)
        t.appear.side_effect = lambda rule: rule is t.I_END_FIX_1
        with patch('tasks.GameUi.default_pages.random') as rng:
            rng.choice.side_effect = [True, False]
            self.assertTrue(t._close_reward_details(ctx))
            self.assertEqual(t.click.call_args.args[0].polygon, t.C_REWARD_DETAIL_LEFT.polygon)
            t.appear.side_effect = None
            self.assertFalse(t._close_reward_details(ctx))
            t.click.assert_called_once()
            self.assertIsNone(ctx.reward_detail_timer)
            t.appear.side_effect = lambda rule: rule is t.I_END_FIX_2
            self.assertTrue(t._close_reward_details(ctx))
        self.assertEqual(t.click.call_args.args[0].polygon, t.C_REWARD_DETAIL_RIGHT.polygon)

    def test_regeneration_preserves_existing_click_rules(self):
        base = Path('tasks/Component/GeneralBattle')
        extractor = AssetsExtractor(str(base))
        with patch.object(extractor, 'write_file'):
            extractor.extract()

        def clicks(source):
            result = {}
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Assign) and node.targets[0].id.startswith('C_'):
                    key = node.targets[0].id
                    self.assertNotIn(key, result)
                    result[key] = (node.value.func.id,
                                   {arg.arg: ast.literal_eval(arg.value) for arg in node.value.keywords})
            return result

        original = clicks((base / 'assets.py').read_text(encoding='utf-8'))
        regenerated = clicks(extractor._result)
        self.assertFalse(original.keys() - regenerated.keys())
        for name, (kind, fields) in original.items():
            new_kind, new_fields = regenerated[name]
            self.assertEqual(new_kind, kind, name)
            for key, value in fields.items():
                self.assertEqual(new_fields[key], value, (name, key))
