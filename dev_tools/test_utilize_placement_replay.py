'''寄养确认和寄养倒计时的离线回放。'''
from copy import copy
from datetime import datetime, timedelta
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import cv2

from dev_tools.replay_screenshots import ImageRuntime, Replay, local_model, read_image
from dev_tools.test_screenshot_replay import frame
from tasks.KekkaiUtilize.script_task import ScriptTask


def countdown(text):
    image = frame(ScriptTask.I_RS_RECORDS_SHIKI)
    cv2.putText(image, text, (1142, 138), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    return image


class PlacementReplayTests(unittest.TestCase):
    def setUp(self):
        self.task = t = ScriptTask.__new__(ScriptTask)
        t.device = Mock()
        t.runtime = ImageRuntime()
        self.addCleanup(t.runtime.shutdown)
        t.appear = lambda rule: Replay.appear(t, rule)
        t.click = Mock(return_value=True)
        t.appear_then_click = lambda rule, interval: t.appear(rule) and t.click(rule, interval=interval)
        self.slot = frame(t.I_CHECK_FRIEND_REALM_1, t.I_RS_N_SELECTED, t.I_U_ADD_1, t.I_U_ADD_2)
        self.confirm = frame(t.I_U_CONFIRM_SMALL)
        self.closed = frame(t.I_CHECK_FRIEND_REALM_1, t.I_U_ADD_1)

    def feed(self, *images):
        frames = iter(images)
        self.task.screenshot = lambda: setattr(self.task.device, 'image', next(frames))

    def place(self, *images):
        self.feed(*images)
        with patch('tasks.Component.ReplaceShikigami.replace_shikigami.Timer') as timer:
            timer.return_value.reached.return_value = True
            timer.return_value.current.return_value = 6
            return self.task.set_shikigami(7, self.task.I_U_ADD_1, max_confirm_attempts=2)

    def test_slot_loss_before_selection_is_not_success(self):
        missing = frame(self.task.I_CHECK_FRIEND_REALM_1, self.task.I_RS_N_SELECTED)
        self.assertFalse(self.place(missing, missing, missing))
        self.task.click.assert_not_called()

    def test_one_missed_frame_and_double_slot(self):
        self.assertTrue(self.place(frame(), self.slot, self.confirm, self.closed))
        self.assertEqual([call.args[0] for call in self.task.click.call_args_list],
                         [self.task.C_SHIKIGAMI_LEFT_7, self.task.I_U_CONFIRM_SMALL])

    def test_stale_confirm_and_repeated_confirm(self):
        self.assertFalse(self.place(self.confirm))
        self.task.click.assert_not_called()
        self.assertFalse(self.place(self.slot, self.confirm, self.confirm, self.confirm))
        self.assertEqual(self.task.click.call_count, 3)

    def test_open_list_after_confirmation_does_not_reselect(self):
        self.assertFalse(self.place(self.slot, self.confirm, self.slot))
        self.assertEqual(self.task.click.call_count, 2)

    def test_historical_overlays_never_count_as_placement(self):
        for suffix in ('1797906011264', '1798199070816'):
            path = next(Path('log/error').glob(f'*_{suffix}/*.png'), None)
            if not path:
                self.skipTest('本机缺少历史截图')
            overlay = read_image(path)
            self.assertFalse(self.place(overlay, overlay, overlay))
            self.feed(*([overlay] * 4))
            self.assertIsNone(self.task._read_utilize_time())
        self.task.click.assert_not_called()

    def test_own_growth_still_uses_fill(self):
        self.task._fill_own_growth = Mock(return_value=True)
        self.assertTrue(self.task.set_shikigami(7, self.task.I_RS_NO_ADD))
        self.task._fill_own_growth.assert_called_once()

    def test_home_page_requires_consistent_time_or_visible_add(self):
        t = self.task
        t.O_UTILIZE_RES_TIME = copy(t.O_UTILIZE_RES_TIME)
        t.O_UTILIZE_RES_TIME.model = local_model()
        free = frame(t.I_RS_RECORDS_SHIKI, t.I_UTILIZE_ADD)
        self.feed(free, free)
        self.assertEqual(t._read_utilize_time(), timedelta())
        self.feed(countdown('00:00:00'), countdown('01:20:05'), countdown('01:20:04'))
        self.assertEqual(t._read_utilize_time(), timedelta(hours=1, minutes=20, seconds=4))
        self.feed(*([countdown('01:20:05'), countdown('03:20:05')] * 2))
        self.assertIsNone(t._read_utilize_time())

    @patch('tasks.KekkaiUtilize.script_task.time.sleep')
    def test_unknown_time_schedules_retry_instead_of_success(self, _sleep):
        t = self.task
        t.config = Mock()
        t.goto_page = Mock(return_value=True)
        t._read_utilize_time = Mock(return_value=None)
        t.set_next_run = Mock()
        t.run_utilize = Mock()
        start = datetime.now()
        self.assertFalse(t.check_utilize_add())
        t.run_utilize.assert_not_called()
        self.assertFalse(t.set_next_run.call_args.kwargs['server'])
        self.assertNotIn('success', t.set_next_run.call_args.kwargs)
        self.assertGreaterEqual(t.set_next_run.call_args.kwargs['target'], start + timedelta(minutes=5))

    @patch('tasks.KekkaiUtilize.script_task.time.sleep')
    def test_check_after_last_submission_before_retry_limit(self, _sleep):
        t = self.task
        t.config = Mock()
        t.config.kekkai_utilize.utilize_config.min_run_interval = timedelta()
        t.goto_page = Mock(return_value=True)
        t.utilize_add_count = 3
        t.utilize_found_eligible_card = True
        t.run_utilize = Mock(return_value=True)
        t.set_next_run = Mock()
        t.O_UTILIZE_RES_TIME = copy(t.O_UTILIZE_RES_TIME)
        t.O_UTILIZE_RES_TIME.model = local_model()
        free = frame(t.I_RS_RECORDS_SHIKI, t.I_UTILIZE_ADD)
        self.feed(free, free, countdown('01:20:05'), countdown('01:20:04'))
        start = datetime.now()
        self.assertTrue(t.check_utilize_add())
        t.run_utilize.assert_called_once()
        t.set_next_run.assert_called_once()
        target = t.set_next_run.call_args.kwargs['target']
        self.assertGreaterEqual(target, start + timedelta(hours=1, minutes=20, seconds=4))
        self.assertLessEqual(target, datetime.now() + timedelta(hours=1, minutes=20, seconds=4))
