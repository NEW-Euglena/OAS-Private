import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from module.exception import TaskEnd
from module.ocr.sub_ocr import DigitCounter
from tasks.Exploration.base import BaseExploration, pages


class ExplorationTicketTest(unittest.TestCase):
    def setUp(self):
        self.task = Mock()
        self.scrolls = SimpleNamespace(scrolls_enable=True, scrolls_threshold=25,
                                       scrolls_cd=timedelta(minutes=5))
        self.con = SimpleNamespace(buff_gold_50_click=True)
        self.task.get_current_page.return_value = pages.page_exploration

    def check(self, *readings, page=pages.page_exploration):
        counter = (self.task.O_REALM_RAID_NUMBER1 if page == pages.page_exp_entrance
                   else self.task.O_REALM_RAID_NUMBER)
        counter.ocr.side_effect = [DigitCounter.ocr_str_digit_counter(raw) for raw in readings]
        return BaseExploration.activate_realm_raid(self.task, self.scrolls, self.con, page)

    def test_invalid_or_low_readings_do_not_interrupt(self):
        for raw in ('124/30', '24/30', '25/0', ''):
            with self.subTest(raw=raw):
                self.check(raw)
        self.scrolls.scrolls_threshold = 0
        self.check('')
        self.task.screenshot.assert_not_called()
        self.task.open_buff.assert_not_called()
        self.task.set_next_run.assert_not_called()

    def test_no_action_when_second_reading_differs(self):
        for raw in ('24/30', '26/30', '124/30', '25/31', ''):
            with self.subTest(raw=raw):
                self.check('25/30', raw)
        self.task.goto_page.assert_not_called()
        self.task.set_next_run.assert_not_called()

    def test_page_change_requests_new_dispatch(self):
        self.task.get_current_page.return_value = pages.page_exp_entrance
        self.assertTrue(self.check('25/30'))
        self.task.set_next_run.assert_not_called()

    def test_confirmed_on_either_page(self):
        for page in (pages.page_exploration, pages.page_exp_entrance):
            with self.subTest(page=page):
                self.task.reset_mock()
                self.task.get_current_page.return_value = page
                with self.assertRaises(TaskEnd):
                    self.check('25/30', '25/30', page=page)
                self.task.screenshot.assert_called_once()
                self.task.open_buff.assert_called_once()
                self.assertEqual([call.kwargs['task'] for call in self.task.set_next_run.call_args_list],
                                 ['Exploration', 'RealmRaid', 'MemoryScrolls'])

    def test_disabled_or_other_page(self):
        self.check(page=pages.page_main)
        self.scrolls.scrolls_enable = False
        self.check()
        self.task.O_REALM_RAID_NUMBER.ocr.assert_not_called()
