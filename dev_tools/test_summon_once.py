"""普通召唤与今忆召唤的离线结果页回放。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tasks.DailyTrifles.config import DailyTrifles, SummonType
from tasks.DailyTrifles.script_task import ScriptTask


class TestDailySummon(TestCase):
    def setUp(self):
        t = self.task = object.__new__(ScriptTask)
        t.config = Mock(daily_trifles=DailyTrifles())
        t.device = Mock()
        t.goto_page = Mock()
        t.summon = Mock(return_value=True)
        t.summon_mystery_pattern = Mock(return_value=True)
        t.wait_until_appear = Mock(return_value=True)
        t.ui_click_until_appear_or_timeout = Mock(return_value=True)
        t.ui_click_until_disappear = Mock(return_value=True)
        t.check_time = Mock()
        t.click = Mock(return_value=True)
        t.O_ONE_TICKET = Mock()
        t.O_RECALL_TICKET_AREA = Mock()
        t.O_ONE_TICKET.ocr.side_effect = t.O_RECALL_TICKET_AREA.ocr.side_effect = ['2', '1', '0']
        t.O_SM_CONTINUE = Mock(roi=(520, 620, 240, 75))
        t.O_SM_CONTINUE.detect_and_ocr.return_value = []
        self.daily = t.config.daily_trifles
        self.frames = []
        self.frame = ()
        t.screenshot = self.screenshot
        t.appear = lambda rule, **kw: rule in self.frame
        t.appear_then_click = Mock(side_effect=lambda rule, **kw: t.appear(rule))
        for path in ('tasks.Component.Summon.summon.time.sleep', 'tasks.DailyTrifles.script_task.sleep'):
            sleeper = patch(path)
            self.addCleanup(sleeper.stop)
            sleeper.start()

    def screenshot(self):
        self.assertTrue(self.frames, '页面已结束，不应继续抽卡或等待')
        self.frame = self.frames.pop(0)

    def test_one_draw_even_when_more_tickets_remain(self):
        t = self.task
        self.frames = [(t.I_ONE_TICKET,), (t.I_ONE_TICKET,), (t.I_SM_CONFIRM,), (t.I_BLUE_TICKET,)]
        t.run_one_summon()
        t.run_one_summon()
        t.summon.assert_called_once()
        t.O_ONE_TICKET.ocr.assert_called_once()
        self.assertTrue(self.daily.today_is_done('summon'))
        self.assertFalse(self.frames)

    def test_recall_does_not_draw_again(self):
        t = self.task
        self.daily.trifles_config.summon_type = SummonType.recall
        self.frames = [(t.I_RECALL_TICKET,), (t.I_RECALL_TICKET,), (t.I_RECALL_ONE_TICKET,),
                       (t.I_RECALL_SM_CONFIRM,), (t.I_BLUE_TICKET,)]
        t.run_one_summon()
        t.summon.assert_called_once()
        t.O_RECALL_TICKET_AREA.ocr.assert_called_once()
        t.check_time.assert_not_called()
        self.assertFalse(self.frames)

    def test_full_ocr_continue_cannot_select_another_draw(self):
        t = self.task
        self.daily.trifles_config.draw_mystery_pattern = True
        self.frames = [(t.I_ONE_TICKET,), (), (), (t.I_BLUE_TICKET,)]
        box = [(10, 5), (90, 5), (90, 35), (10, 35)]
        t.O_SM_CONTINUE.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text=text, box=box)] for text in ('继续召唤', '点击继续')]
        t.run_one_summon()
        t.summon_mystery_pattern.assert_called_once()
        t.summon.assert_not_called()
        t.click.assert_called_once_with(t.O_SM_CONTINUE, interval=1)
        self.assertEqual(t.O_SM_CONTINUE.area, (530, 625, 80, 30))
        self.assertFalse(self.frames)

    def test_zero_or_unreadable_count_does_not_draw(self):
        t = self.task
        for count in ('0', '', None, '？', '-1', '1/0'):
            t.O_ONE_TICKET.ocr.side_effect = [count]
            self.frames = [(t.I_BLUE_TICKET,)]
            t.run_one_summon()
            self.assertFalse(self.daily.today_is_done('summon'))
        t.summon.assert_not_called()
        t.check_time.assert_not_called()

    def test_delayed_result_never_reissues_the_draw(self):
        t = self.task
        self.frames = [(t.I_ONE_TICKET,), (t.I_ONE_TICKET, t.I_UI_BACK_BLUE),
                       (t.I_SM_CONFIRM_2,), (t.I_BLUE_TICKET,)]
        t.run_one_summon()
        t.summon.assert_called_once()
        self.assertFalse(any(c.args[0] == t.I_UI_BACK_BLUE for c in t.appear_then_click.call_args_list))
        self.assertFalse(self.frames)

    def test_result_returns_to_single_draw_screen_and_backs_out(self):
        t = self.task
        self.frames = [(t.I_ONE_TICKET,), (t.I_SM_CONFIRM,), (t.I_ONE_TICKET, t.I_UI_BACK_BLUE),
                       (t.I_BLUE_TICKET,)]
        t.run_one_summon()
        t.summon.assert_called_once()
        t.appear_then_click.assert_called_once_with(t.I_UI_BACK_BLUE, interval=1)
        t.O_SM_CONTINUE.detect_and_ocr.assert_not_called()
        self.assertFalse(self.frames)

    def test_split_continue_and_summon_is_not_a_result_button(self):
        t = self.task
        box = [(0, 5), (40, 5), (40, 30), (0, 30)]
        t.O_SM_CONTINUE.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text=text, box=box) for text in ('继续', '召唤')]
        self.assertFalse(t._click_summon_continue())
        t.click.assert_not_called()

    def test_do_not_draw_behind_voice_popup(self):
        t = self.task
        self.frames = [(t.I_UI_CANCEL, t.I_ONE_TICKET)] * 3 + [(t.I_BLUE_TICKET,)]
        t.appear_then_click.return_value = False
        t.appear_then_click.side_effect = None
        t.run_one_summon()
        t.summon.assert_not_called()
        self.assertFalse(self.daily.today_is_done('summon'))

    def test_record_is_saved_before_return_navigation(self):
        t = self.task
        self.frames = [(t.I_ONE_TICKET,)]
        t.back_summon_main = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            t.run_one_summon()
        self.assertTrue(self.daily.today_is_done('summon'))
        self.assertTrue(t.config.save.called)
        t.run_one_summon()
        t.summon.assert_called_once()

    def test_desktop_pattern_is_one_continuous_window_gesture(self):
        t = self.task
        t.device.is_desktop = True
        ScriptTask.summon_mystery_pattern(t)
        t.device.draw_adb.assert_not_called()
        t.device.press_and_drag_window_message.assert_called_once()
        start, steps, *_ = t.device.press_and_drag_window_message.call_args.args
        self.assertNotEqual(start, list(steps)[-1][0])

    def test_alt_account_retry_keeps_its_own_record_after_reload(self):
        from tasks.AltAccounts.config import AltAccounts
        from tasks.AltAccounts.script_task import ScriptTask as AltTask, _InnerDailyTrifles

        alt = object.__new__(AltTask)
        accounts = AltAccounts.model_validate({
            'alt_accounts_config': {'alt_account_count': 2},
            'alt_account_list_1': {'character': '甲'},
            'alt_account_list_2': {'character': '乙'},
        })
        alt.config = self.task.config
        alt.device = Mock()
        alt._attach_costume_probe = Mock()
        snapshots = []
        alt.config.save.side_effect = lambda: snapshots.append(accounts.model_dump(mode='json'))
        with patch.object(_InnerDailyTrifles, 'check_costume'), \
                patch.object(_InnerDailyTrifles, 'run', ScriptTask.run_one_summon), \
                patch.object(_InnerDailyTrifles, 'goto_page'), \
                patch.object(_InnerDailyTrifles, 'summon_one', return_value=True) as draw, \
                patch.object(_InnerDailyTrifles, 'back_summon_main', side_effect=[TimeoutError, None]):
            with self.assertRaises(TimeoutError):
                alt._run_daily_trifles(accounts.alt_account_list[0])
            accounts = AltAccounts.model_validate(snapshots[-1])
            alt._run_daily_trifles(accounts.alt_account_list[0])
            draw.assert_called_once()
            alt._run_daily_trifles(accounts.alt_account_list[1])
            self.assertEqual(draw.call_count, 2)
            self.assertFalse(self.daily.today_is_done('summon'))
