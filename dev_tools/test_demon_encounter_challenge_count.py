"""离线回放逢魔进图后的首领次数复核。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from module.exception import TaskEnd
from tasks.DemonEncounter.script_task import ScriptTask


class DemonEncounterChallengeCountTests(unittest.TestCase):
    def test_auto_ready_direct_result_and_reward(self):
        t = ScriptTask.__new__(ScriptTask)
        t.conf = SimpleNamespace(best_demon_boss_config=SimpleNamespace())
        t.device = Mock()
        frames = iter([None, t.I_BOSS_FIRE, t.I_BOSS_GATHER, t.I_DE_WIN, t.I_REWARD, t.I_DE_LOCATION, None])
        t.screenshot = lambda: setattr(t.device, 'image', next(frames))
        t.appear = lambda rule, **kwargs: rule is t.device.image
        t.wait_until_appear = Mock(side_effect=AssertionError('结算时不应等待准备按钮'))
        t.appear_then_click = Mock(return_value=False)
        t.click = Mock(return_value=True)
        t.run_general_battle = Mock()
        with patch('tasks.DemonEncounter.script_task.time.sleep'), \
             patch.object(t.O_DE_CHALLENGE_COUNT, 'ocr', return_value=(0, 0, 1)):
            t.execute_boss()
        self.assertEqual(t.click.call_args_list, [call(t._result_exclude_click, interval=0.8),
                                                  call(t._reward_exclude_click, interval=0.8)])
        t.run_general_battle.assert_not_called()

    def test_second_challenge_uses_remaining_count_on_map(self):
        for reading, battles in (((0, 2, 2), 1), ((1, 1, 2), 2), ((2, 0, 2), 2),
                                 ((1, 0, 1), 1), ((0, 0, 0), 1), ((3, -1, 2), 1)):
            with self.subTest(reading=reading):
                t = ScriptTask.__new__(ScriptTask)
                t.conf = SimpleNamespace(best_demon_boss_config=SimpleNamespace())
                t.device = Mock()
                battle = [None, t.I_BOSS_FIRE, t.I_BOSS_GATHER, t.I_DE_WIN]
                frames = iter(battle + [t.I_DE_LOCATION] + battle)
                t.screenshot = lambda: setattr(t.device, 'image', next(frames))
                t.appear = lambda rule: rule is t.device.image
                t._finish_boss_result = Mock()
                with patch('tasks.DemonEncounter.script_task.time.sleep'), \
                     patch.object(t.O_DE_CHALLENGE_COUNT, 'ocr', return_value=reading) as ocr:
                    t.execute_boss()
                ocr.assert_called_once_with(t.I_DE_LOCATION)
                self.assertEqual(t._finish_boss_result.call_count, battles)

    def test_evaluation_panel_still_checks_title_and_exits_to_map(self):
        t = ScriptTask.__new__(ScriptTask)
        t.device = Mock(image=t.I_BOSS_DONE_CHECK)
        t.appear = lambda rule: rule is t.device.image
        t.click = Mock(return_value=True)
        t.screenshot = lambda: setattr(t.device, 'image', t.I_DE_LOCATION)
        with patch.object(t.O_BOSS_RESULT_TITLE, 'ocr', return_value='通关 评价') as title:
            self.assertTrue(t._finish_boss_result())
        title.assert_called_once()
        t.click.assert_called_once()

    def test_entry_checks_use_a_new_frame_for_each_read(self):
        cases = (
            ('首帧仍有次数', [(1, 0, 1)], True),
            ('暂时读成零，次帧恢复', [(0, 1, 1), (1, 0, 1)], True),
            ('第六秒从零刷新为两次', [(0, 1, 1)] * 3 + [(2, 0, 2)], True),
            ('四帧确认无剩余次数', [(0, 2, 2)] * 4, False),
            ('有一帧无法解析，不能确认零', [(0, 1, 1), (0, 0, 0), (0, 1, 1), (0, 1, 1)], True),
            ('四帧都无法解析，按原逻辑继续', [(0, 0, 0)] * 4, True),
        )
        for name, readings, should_enter in cases:
            with self.subTest(name=name):
                task = ScriptTask.__new__(ScriptTask)
                soul_config = SimpleNamespace(enable=False)
                task.config = SimpleNamespace(demon_encounter=SimpleNamespace(
                    demon_soul_config=soul_config, best_demon_soul_config=soul_config,
                ))
                task.device = SimpleNamespace(image=None)
                frames = [object() for _ in readings]
                frame_iterator = iter(frames)
                task.screenshot = lambda: setattr(task.device, 'image', next(frame_iterator))
                task.check_time = Mock(return_value=True)
                task.goto_page = Mock()
                task.execute_lantern = Mock()
                task.execute_boss = Mock()
                task.set_next_run = Mock()

                with patch.object(task.O_DE_CHALLENGE_COUNT, 'ocr', side_effect=readings) as ocr:
                    with patch('tasks.DemonEncounter.script_task.sleep') as delay:
                        with self.assertRaises(TaskEnd):
                            task.run()

                self.assertEqual(ocr.call_args_list, [call(frame) for frame in frames])
                self.assertEqual(delay.call_args_list, [call(2)] * (len(readings) - 1))
                if should_enter:
                    task.execute_lantern.assert_called_once_with()
                    task.execute_boss.assert_called_once_with()
                    task.set_next_run.assert_called_once_with(task='DemonEncounter', success=True, finish=False)
                else:
                    task.execute_lantern.assert_not_called()
                    task.execute_boss.assert_not_called()
                    task.set_next_run.assert_called_once_with(
                        task='DemonEncounter', success=False, finish=True, server=True,
                    )
