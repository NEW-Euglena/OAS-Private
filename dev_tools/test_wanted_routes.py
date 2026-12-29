"""模拟悬赏路线换装、任务重选和结算确认，不连接游戏。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch, call

from tasks.Component.SwitchSoul.switch_soul_config import SwitchSoulConfig
from tasks.WantedQuests import script_task as wanted
from tasks.WantedQuests.config import WantedQuests, WantedSoulSource, WQType


class WantedRoutes(TestCase):
    def test_skip_secret_from_selected_layer_only(self):
        task = self.task
        task.wq_executed_set = set()
        config = self.wq.wanted_quests_config
        for limit, expected in ((None, ['柒']), ('柒', []), ('玖', ['柒', '捌']),
                                ('番外', ['柒', '捌', '拾']), ('无限制', ['柒', '捌', '拾', '番外'])):
            if limit is not None:
                config = type(config)(layer_limit=limit)
                self.wq.wanted_quests_config = config
            task.build_wq_info = Mock(side_effect=[
                wanted.WQInfo(WQType.SECRET, '黄泉彼岸·' + layer, 2, Mock(), 1)
                for layer in ('柒', '捌', '拾', '番外')])
            actual = task.get_ordered_wq_infos(1)
            self.assertEqual([info.dest.split('·')[-1] for info in actual], expected, limit)

    def test_layer_limit_only_filters_secret_routes(self):
        task = self.task
        task.wq_executed_set = set()
        task.build_wq_info = Mock(side_effect=[
            wanted.WQInfo(WQType.EXPLORE, '探索·捌', 1, Mock(), 1),
            wanted.WQInfo(WQType.SECRET, '黄泉彼岸·第八层', 1, Mock(), 1),
            wanted.WQInfo(WQType.SECRET, '黄泉彼岸·10层', 1, Mock(), 1),
            wanted.WQInfo(WQType.CHALLENGE, '挑战·番外', 1, Mock(), 1)])
        self.assertEqual([info.type for info in task.get_ordered_wq_infos(1)],
                         [WQType.CHALLENGE, WQType.EXPLORE])

    def setUp(self):
        task = self.task = wanted.ScriptTask.__new__(wanted.ScriptTask)
        self.wq = WantedQuests()
        self.own = self.wq.switch_soul_config
        self.explore = SwitchSoulConfig(enable=True, switch_group_team='3,2')
        self.secret = SwitchSoulConfig(enable_switch_by_name=True, group_name='秘闻组', team_name='一队')
        task.config = SimpleNamespace(model=SimpleNamespace(
            wanted_quests=self.wq,
            exploration=SimpleNamespace(switch_soul_config=self.explore),
            secret=SimpleNamespace(switch_soul=self.secret)), wanted_quests=self.wq)
        task._applied_soul = None
        task._route_switches = 0
        task.goto_page = Mock()
        task.run_switch_soul = Mock()
        task.run_switch_soul_by_name = Mock()
        task.set_next_run = Mock()
        task.screenshot = Mock()
        task.device = Mock()
        task.appear = Mock(return_value=False)
        task.click = Mock()
        task.detect_page_in = Mock(return_value=None)
        sleeper = patch.object(wanted, 'sleep')
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_default_keeps_own_settings_and_fixed_sources_apply_once(self):
        t = self.task
        self.assertIs(t._wanted_soul(), self.own)
        self.assertFalse(t._equip_wanted_soul())
        t.goto_page.assert_not_called()
        self.wq.wanted_quests_config.wanted_soul_source = WantedSoulSource.EXPLORE
        self.assertTrue(t._equip_wanted_soul())
        self.assertFalse(t._equip_wanted_soul())
        t.run_switch_soul.assert_called_once_with('3,2')
        t.run_switch_soul_by_name.assert_not_called()
        self.wq.wanted_quests_config.wanted_soul_source = WantedSoulSource.SECRET
        self.assertTrue(t._equip_wanted_soul())
        t.run_switch_soul_by_name.assert_called_once_with('秘闻组', '一队')

    def test_route_reopens_list_before_using_a_new_button(self):
        t = self.task
        self.wq.wanted_quests_config.wanted_soul_source = WantedSoulSource.ROUTE
        self.assertIs(t._wanted_soul(WQType.CHALLENGE), self.own)
        self.assertIs(t._wanted_soul(WQType.EXPLORE), self.explore)
        t.appear_any_goto = Mock(return_value=True)
        t._close_wq_detail = Mock(return_value=True)
        t.get_ordered_wq_infos = Mock(return_value=[1])
        first, second = Mock(type=WQType.SECRET), Mock(type=WQType.SECRET)
        t.get_need_exec_wq = Mock(side_effect=[first, second])
        t.wq_executed_set = set()
        t.secret = Mock()
        with patch.object(t.O_WQ_MONSTER_TYPE, 'detect_text', return_value='测试'):
            t.execute_mission(1)
            t.secret.assert_not_called()
            self.assertFalse(t.wq_executed_set)
            self.assertEqual(t.goto_page.call_args_list, [
                call(wanted.page_shikigami_records), call(wanted.page_exploration)])
            t.execute_mission(1)
        t.secret.assert_called_once_with(second.goto_btn, second.do_num)
        t.run_switch_soul_by_name.assert_called_once()
        self.assertEqual(t.wq_executed_set, {second})

    def test_route_does_not_click_through_open_detail_or_invalid_presets(self):
        t = self.task
        self.wq.wanted_quests_config.wanted_soul_source = WantedSoulSource.ROUTE
        t._close_wq_detail = Mock(return_value=False)
        with self.assertRaises(wanted.TaskEnd):
            t._equip_wanted_soul(WQType.SECRET)
        self.explore.switch_group_team = '-1,-1'
        with self.assertRaises(wanted.TaskEnd):
            t._equip_wanted_soul(WQType.EXPLORE)
        t.goto_page.assert_not_called()
        t.run_switch_soul.assert_not_called()

    def test_reward_is_verified_on_fresh_frame_and_unknown_pages_are_not_clicked(self):
        t = self.task
        for button in (t.I_WQSE_FIRE, t.I_WQSE_SPECIAL_FIRE):
            t.screenshot.reset_mock()
            t.click.reset_mock()
            t.appear.side_effect = lambda rule: rule is button and t.screenshot.call_count >= 3
            t.detect_page_in.side_effect = [None, wanted.page_reward]
            self.assertTrue(t._finish_secret_battle_reward())
            t.click.assert_called_once()

    def test_bounded_reward_and_no_next_battle_on_timeout(self):
        t = self.task
        t.detect_page_in.return_value = wanted.page_battle_result
        with patch.object(wanted, 'Timer') as timer:
            timer.return_value.start.return_value.reached.side_effect = [False] * 12 + [True]
            self.assertFalse(t._finish_secret_battle_reward())
        self.assertEqual(t.click.call_count, 6)
        t._finish_secret_battle_reward = Mock(return_value=False)
        t.get_current_page = Mock(return_value=wanted.page_battle)
        t.ui_click = Mock()
        t.run_general_battle = Mock()
        with patch.object(type(t), 'battle_config', new=Mock()), self.assertRaises(wanted.TaskEnd):
            t.secret(Mock(), num=3)
        t.run_general_battle.assert_called_once()
        t.set_next_run.assert_called_once_with(task='WantedQuests', success=False, finish=True)
