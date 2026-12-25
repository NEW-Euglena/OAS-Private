"""悬赏入口和列表的离线回放，不连接 OCR 或设备服务。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tasks.WantedQuests import script_task as wanted


def row(text, top, left=3, width=38, height=14):
    return SimpleNamespace(ocr_text=text, box=[
        [left, top], [left + width, top], [left + width, top + height], [left, top + height],
    ])


class WantedRecognitionTests(unittest.TestCase):
    def setUp(self):
        self.task = task = wanted.ScriptTask.__new__(wanted.ScriptTask)
        task.wq_skipped_rows = set()
        task.device = Mock()
        task.screenshot = Mock()
        task.set_next_run = Mock()
        task.appear = Mock(return_value=False)
        task.appear_then_click = Mock(return_value=False)
        task.click = Mock(return_value=False)
        task.config = Mock()
        ocr = patch.object(task.O_WQ_TEXT_ALL, 'detect_and_ocr')
        self.ocr = ocr.start()
        self.addCleanup(ocr.stop)

    def locate(self, *rows, edge=False):
        self.ocr.return_value = list(rows)
        return self.task.find_wq(None, allow_edge_fallback=edge)

    def test_priority_coordinates_and_slash_variants(self):
        result = self.locate(row('2714', 135), row('封印', 163), row(' 1 ／ 12 ', 16), row('悬赏', 43))
        self.assertEqual(result, (1, 1, 12, [14, 130, 38, 14]))
        self.assertEqual(self.task.wq_current_row, ('1/12', 130))
        self.assertEqual(self.locate(row('2714', 135), row('野卬', 165))[:3], (2, 1, 14))

    def test_reject_invalid_completed_and_unrelated_entries(self):
        for text in ('12/12', '16/14', '1/32', '12:00', '0/0', '1414', '99/100'):
            with self.subTest(text=text):
                self.assertEqual(self.locate(row(text, 5), row('悬赏封印', 35))[1], -1)
        self.assertEqual(self.locate(row('2/12', 5), row('真八岐大蛇', 30), row('封印', 135))[1], -1)

    def test_edge_scroll_before_partial_label_fallback(self):
        rows = [row('2/8', 350), row('悬', 386)]
        self.assertEqual(self.locate(*rows)[1], -1)
        self.assertTrue(self.task.is_wq_remained())
        self.assertEqual(self.locate(*rows, edge=True)[:3], (2, 1, 8))
        self.assertEqual(self.locate(rows[0], edge=True)[1], -1)

    def test_skip_mystery_with_ocr_jitter_preserves_other_rows(self):
        self.task.wq_skipped_rows.add(('2/8', 122))
        skipped = [row('2／8', 12), row('封印', 40)]
        self.assertEqual(self.locate(*skipped)[1], -1)
        self.assertTrue(self.task.wq_skipped_only)
        self.assertEqual(self.locate(*skipped, row('1/4', 95), row('悬赏封印', 129))[:3], (1, 1, 4))
        self.assertFalse(self.task.wq_skipped_only)

    def test_only_confirmed_courtyard_gets_tolerance(self):
        task = self.task
        for courtyard in (True, False):
            task.appear.side_effect = lambda target: target is task.I_CHECK_MAIN and courtyard
            with patch.object(wanted, 'Timer') as timer, self.assertRaises(wanted.TaskEnd):
                timer.return_value.start.return_value.reached.side_effect = [False, True]
                timer.return_value.started.return_value = False
                task._open_wq_panel(False)
            task.appear_then_click.assert_any_call(task.I_WQ_SEAL, interval=1,
                                                    threshold=0.79 if courtyard else None)
            task.set_next_run.assert_called_with(task='WantedQuests', success=False, finish=True)
            task.appear_then_click.reset_mock()

    def test_cooperation_only_does_not_track_all(self):
        task = self.task
        task.appear.side_effect = lambda target: target is task.I_TRACE_ENABLE
        self.assertTrue(task._open_wq_panel(True))
        task.appear_then_click.assert_not_called()

    def test_continuous_entry_clicks_do_not_reset_deadline(self):
        task = self.task
        task.appear_then_click.return_value = True
        with patch.object(wanted, 'Timer') as timer, self.assertRaises(wanted.TaskEnd):
            timer.return_value.start.return_value.reached.side_effect = [False, False, True]
            timer.return_value.started.return_value = False
            task._open_wq_panel(True)
        self.assertEqual(task.screenshot.call_count, 2)
        task.set_next_run.assert_called_once_with(task='WantedQuests', success=False, finish=True)

    def test_persistent_reward_box_stops_instead_of_clicking_forever(self):
        task = self.task
        conf = task.config.model.wanted_quests
        conf.wanted_quests_config.unwanted_boss_names = ''
        conf.switch_soul_config.enable = conf.switch_soul_config.enable_switch_by_name = False
        task.config.wanted_quests.wanted_quests_config.cooperation_only = False
        task.pre_work = Mock(return_value=True)
        task.ui_get_reward = Mock()
        task.appear.side_effect = lambda target: target is task.I_WQ_BOX or target is task.O_WQ_LIST_CHECK
        with self.assertRaises(wanted.TaskEnd):
            task.run()
        self.assertEqual(task.ui_get_reward.call_count, 3)
        task.set_next_run.assert_called_once_with(task='WantedQuests', success=False, finish=True)
