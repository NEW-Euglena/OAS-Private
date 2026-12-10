"""离线回放逢魔进图后的首领次数复核。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from module.exception import TaskEnd
from tasks.DemonEncounter.script_task import ScriptTask


class DemonEncounterChallengeCountTests(unittest.TestCase):
    def test_entry_checks_use_a_new_frame_for_each_read(self):
        cases = (
            ('首帧仍有次数', [(1, 0, 1)], True),
            ('暂时读成零，次帧恢复', [(0, 1, 1), (1, 0, 1)], True),
            ('三帧确认无剩余次数', [(0, 2, 2)] * 3, False),
            ('有一帧无法解析，不能确认零', [(0, 1, 1), (0, 0, 0), (0, 1, 1)], True),
            ('三帧都无法解析，按原逻辑继续', [(0, 0, 0)] * 3, True),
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
                self.assertEqual(delay.call_args_list, [call(1)] * (len(readings) - 1))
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
