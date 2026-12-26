"""用临时协同数据库回放契灵队长和队员的收尾流程。"""
from datetime import datetime, time, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from module.cooperation import Cooperation, prepare_task_cooperation
from module.exception import TaskEnd
from tasks.BondlingFairyland import script_task as bond


TASK = 'BondlingFairyland'


class BondlingCompletionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / 'config').mkdir()
        self.leader = self.make_task('甲', '乙', bond.UserStatus.LEADER)
        self.member = self.make_task('乙', '甲', bond.UserStatus.MEMBER)
        for task in (self.leader, self.member):
            prepare_task_cooperation(task.config, TASK)
            task._begin_bondling_completion_phase()

    def make_task(self, name, peer, role):
        settings = dict(scheduler=dict(enable=True), invite_config=dict(cooperation_script=peer),
                        bondling_config=dict(user_status=role))
        (self.root / 'config' / f'{name}.json').write_text(
            json.dumps(dict(bondling_fairyland=settings)), encoding='utf-8')
        runtime = Cooperation(name, root=self.root)
        runtime.publish(TASK)
        task = bond.ScriptTask.__new__(bond.ScriptTask)
        config = SimpleNamespace(
            bondling_config=SimpleNamespace(user_status=role, limit_time=time(minute=20),
                                           bondling_stone_class=bond.BondlingClass.TOMB_GUARD,
                                           bondling_mode=bond.BondlingMode.MODE2, bondling_stone_enable=False,
                                           bondling_search_enable=False, limit_count=2, check_enable=False),
            invite_config=SimpleNamespace(cooperation_script=peer, wait_time=time(minute=2)),
            battle_config=Mock(),
        )
        task.config = SimpleNamespace(config_name=name, cooperation_runtime=runtime, bondling_fairyland=config,
                                      model=SimpleNamespace(bondling_fairyland=config))
        task.device = Mock()
        task.start_time = datetime.now()
        task.current_count = 0
        task.limit_count = 2
        task.screenshot = Mock(side_effect=[None] * 15)
        task.appear = lambda rule, **kwargs: rule is task.I_GI_IN_ROOM
        for method in ('goto_page', 'set_next_run', 'exit_room', 'exit_team', 'exit_battle', 'check_then_accept',
                       'run_general_battle', 'invite_friends', 'check_and_invite', 'run_invite', 'switch_soul',
                       'goto_ball_area', 'click_ui_confirm', 'appear_then_click'):
            setattr(task, method, Mock(return_value=False))
        return task

    def reason(self):
        return self.member.config.cooperation_runtime.peer_task_completion(
            TASK, '甲', self.member._bondling_completion_since)

    def test_count_limit_skips_reinvite_and_releases_waiting_member(self):
        self.leader.current_count = 2
        with patch.object(bond, 'sleep') as delay, self.assertRaises(TaskEnd):
            self.leader.run_leader()
        self.leader.invite_friends.assert_not_called()
        delay.assert_not_called()
        self.assertEqual(self.reason(), 'count_limit_reached')
        self.member.appear = lambda rule: rule is self.member.I_BALL_AREA
        with self.assertRaises(TaskEnd):
            self.member.run_member()
        self.member.check_then_accept.assert_not_called()
        self.member.set_next_run.assert_called_once_with(task=TASK, finish=True, success=True)

    def test_member_leaves_room_before_battle_on_time_limit(self):
        self.leader.start_time -= timedelta(hours=1)
        with self.assertRaises(TaskEnd):
            self.leader.run_leader()
        self.assertEqual(self.reason(), 'time_limit_reached')
        self.member.appear = Mock(return_value=False)
        self.assertFalse(self.member.wait_battle(time(minute=2)))
        self.member.exit_room.assert_called_once()
        self.member.run_general_battle.assert_not_called()

    def test_invite_failure_sends_one_reason(self):
        runtime = self.leader.config.cooperation_runtime
        with (patch.object(runtime, 'notify_task_completion', wraps=runtime.notify_task_completion) as notify,
              self.assertRaises(TaskEnd)):
            self.leader.run_leader()
        notify.assert_called_once_with(TASK, '乙', 'invite_failed')
        self.assertEqual(self.reason(), 'invite_failed')

    def test_leader_reaching_memory_limit_before_room_notifies_member(self):
        leader = self.leader
        settings = leader.config.bondling_fairyland.bondling_config
        settings.check_enable = True
        settings.limit_num = 500
        leader.ui_click = Mock()
        with (patch.object(leader.O_BL_CHECK_MONEY, 'ocr_digit_counter', return_value=(500, 0, 500)),
              self.assertRaises(TaskEnd)):
            leader.run()
        self.assertEqual(self.reason(), 'memory_limit_reached')
        leader.run_invite.assert_not_called()

    def test_member_completes_normal_battle_before_receiving_notice(self):
        member = self.member
        member.is_in_room = Mock(return_value=False)
        member.is_in_battle = Mock(return_value=True)
        member.appear = lambda rule: rule is member.I_BALL_AREA
        member.run_general_battle.side_effect = lambda cfg: self.leader._notify_bondling_completion('leader_stopped')
        with self.assertRaises(TaskEnd):
            member.run_member()
        member.run_general_battle.assert_called_once_with(member.config.bondling_fairyland.battle_config)
        member.check_then_accept.assert_called_once_with(timeout=3)
        member.exit_battle.assert_not_called()

    def test_waiting_for_battle_polls_beyond_initial_frame(self):
        member = self.member
        member.appear = Mock(return_value=False)

        def screenshot():
            if member.screenshot.call_count == 2:
                self.leader._notify_bondling_completion('leader_stopped')
            self.assertLessEqual(member.screenshot.call_count, 2)

        member.screenshot.side_effect = screenshot
        self.assertFalse(member.wait_battle(time(second=30)))
        self.assertEqual(member.screenshot.call_count, 2)
        member.exit_room.assert_called_once()

    def test_changing_ball_does_not_end_team(self):
        leader = self.leader
        leader.appear = lambda rule, **kwargs: rule is leader.I_BALL_AREA
        self.assertTrue(leader.run_leader())
        self.assertIsNone(self.reason())
        leader.in_search_ui = Mock(return_value=True)
        leader.ball_click = Mock(return_value=False)
        leader.run_stone = Mock(return_value=False)
        with self.assertRaises(TaskEnd):
            leader.switch_ball()
        self.assertEqual(self.reason(), 'no_bondling_available')

    def test_missing_plate_stops_outer_loop_and_notifies(self):
        leader = self.leader
        leader.in_search_ui = Mock(return_value=True)
        leader.ball_click = Mock(return_value=True)
        leader.capture_setting = Mock()
        leader.lock_team = Mock()
        leader.in_catch_ui = Mock(return_value=True)
        leader.appear = Mock(return_value=False)
        leader.appear_then_click.side_effect = lambda rule, **kwargs: rule is leader.I_C_PLATE_LESS
        with patch.object(leader.O_B_BALL_NUMBER, 'ocr', return_value=(1, 98, 99)), \
                patch.object(leader.O_B_LOW_NUMBER, 'ocr', return_value=(1, 9, 10)), self.assertRaises(TaskEnd):
            leader.switch_ball()
        self.assertTrue(self.member._bondling_peer_finished())

    def test_preparation_does_not_hide_incoming_notice_or_wake_again(self):
        member = self.member
        member.appear = lambda rule: rule is member.I_CHECK_MAIN
        runtime = member.config.cooperation_runtime
        member.switch_soul.side_effect = lambda: self.leader._notify_bondling_completion('leader_stopped')
        with patch.object(runtime, 'prepare') as prepare, self.assertRaises(TaskEnd):
            member.run()
        prepare.assert_not_called()
        member.check_then_accept.assert_not_called()
        member.run_general_battle.assert_not_called()

    def test_new_round_ignores_old_and_unrelated_messages(self):
        leader = self.leader.config.cooperation_runtime
        with patch('module.cooperation.time.time', return_value=100):
            leader.notify_task_completion(TASK, '乙', 'old')
        self.member._begin_bondling_completion_phase()
        leader.notify_task_completion('Orochi', '乙', 'other_task')
        Cooperation('丙', root=self.root).notify_task_completion(TASK, '乙', 'other_peer')
        self.assertFalse(self.member._bondling_peer_finished())
        self.leader._notify_bondling_completion('leader_stopped')
        self.assertTrue(self.member._bondling_peer_finished())

    def test_unpaired_leader_keeps_invitation_fallback(self):
        leader = self.leader
        leader.config.cooperation_runtime = None
        leader._begin_bondling_completion_phase()
        leader.current_count = 2
        with patch.object(bond, 'sleep') as delay, self.assertRaises(TaskEnd):
            leader.run_leader()
        leader.invite_friends.assert_called_once_with(leader.config.bondling_fairyland.invite_config)
        delay.assert_called_once_with(3)
        self.assertIsNone(self.reason())

    def test_solo_never_uses_a_previous_pairing(self):
        leader = self.leader
        leader.config.bondling_fairyland.bondling_config.user_status = bond.UserStatus.ALONE
        leader._begin_bondling_completion_phase()
        self.assertFalse(leader._notify_bondling_completion('leader_stopped'))
        self.assertIsNone(self.reason())
