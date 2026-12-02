"""离线回放委派详情、领奖和失败间隔分支。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from module.exception import TaskEnd
from tasks.Delegation.config import DelegationConfig
from tasks.Delegation.script_task import ScriptTask


class DelegationRewardTests(unittest.TestCase):
    def setUp(self):
        self.task = ScriptTask.__new__(ScriptTask)
        self.task.device = Mock()
        self.task.goto_page = Mock()
        self.task.set_next_run = Mock()
        self.task.config = SimpleNamespace(delegation=SimpleNamespace(delegation_config=DelegationConfig()))
        self.elapsed = 1000
        self.task.screenshot = self.advance_frame
        clock = patch('module.base.timer.time.time', lambda: self.elapsed)
        clock.start()
        self.addCleanup(clock.stop)

    def advance_frame(self):
        self.elapsed += 0.25

    def test_running_detail_is_skipped_and_later_row_is_claimed(self):
        task = self.task
        frames = {
            'list': (task.I_REWARDS_MIN,),
            'active': (task.I_D_BACK, task.I_REWARDS_CHAT),
            'reward': (task.I_REWARDS_GET,),
        }
        scene = 'list'
        claimed = False

        def select_row(*, x, y, control_name):
            nonlocal scene
            scene = 'active' if y == 192 else 'reward'

        def click_template(template, interval):
            nonlocal scene, claimed
            if template not in frames[scene]:
                return False
            self.assertIsNot(template, task.I_REWARDS_CHAT)
            claimed = claimed or template is task.I_REWARDS_GET
            scene = 'list'
            return True

        task.appear = lambda template: template in frames[scene]
        task.appear_then_click = click_template
        task.device.click.side_effect = select_row

        def read_rows(*args, **kwargs):
            rows = (8,) if claimed else (8, 95)
            return [SimpleNamespace(box=((0, row),), ocr_text='完成') for row in rows]

        with patch.object(task.O_D_DONE, 'detect_and_ocr', side_effect=read_rows):
            with self.assertRaises(TaskEnd):
                task.run()

        self.assertTrue(claimed)
        clicked_rows = [call.kwargs['y'] for call in task.device.click.call_args_list]
        self.assertEqual(clicked_rows, [192, 279, 192])
        task.set_next_run.assert_called_once_with(task='Delegation', success=False, finish=True, server=False)

    def test_unresponsive_dialogue_ends_without_repeated_click_error(self):
        task = self.task
        task.appear = lambda template: False
        task.appear_then_click = Mock(side_effect=lambda template, interval: template is task.I_REWARDS_CHAT)
        task.config.delegation.delegation_config.bird_feather = True
        task.delegate_one = Mock()

        with self.assertRaises(TaskEnd):
            task.run()

        chat_clicks = [call for call in task.appear_then_click.call_args_list if call.args[0] is task.I_REWARDS_CHAT]
        self.assertEqual(len(chat_clicks), 8)
        task.delegate_one.assert_not_called()
        task.set_next_run.assert_called_once_with(task='Delegation', success=False, finish=True, server=False)

    def test_empty_list_uses_normal_interval(self):
        task = self.task
        task.appear = lambda template: template is task.I_REWARDS_MIN
        with patch.object(task.O_D_DONE, 'detect_and_ocr', return_value=[]):
            with self.assertRaises(TaskEnd):
                task.run()
        task.device.click.assert_not_called()
        task.set_next_run.assert_called_once_with(task='Delegation', success=True, finish=True, server=True)

    def test_running_detail_found_during_dispatch_uses_retry_interval(self):
        task = self.task
        task.config.delegation.delegation_config.bird_feather = True
        task.appear = lambda template: template in (task.I_REWARDS_MIN, task.I_D_BACK)
        task.check_reward = lambda: False
        task.ocr_appear = lambda template: True
        task.appear_then_click = lambda template, interval: template is task.I_D_BACK
        task.wait_until_appear = Mock()

        with self.assertRaises(TaskEnd):
            task.run()

        task.set_next_run.assert_called_once_with(task='Delegation', success=False, finish=True, server=False)
