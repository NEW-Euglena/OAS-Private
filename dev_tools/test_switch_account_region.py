"""模拟登录界面、选区卡片及新服集结弹窗，不连接游戏。"""
from itertools import count
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tasks.Component.SwitchAccount.login_account import LoginAccount
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo


class TestSwitchRegion(TestCase):
    def setUp(self):
        t = self.task = object.__new__(LoginAccount)
        self.frames = []
        self.frame = ()
        t.device = Mock()
        t.appear = t.ocr_appear = lambda rule, **kw: rule in self.frame
        t.screenshot = self.screenshot
        t.click = Mock(return_value=True)
        t.ui_click = Mock(side_effect=AssertionError('选区不应无限连点'))
        t.swipe = Mock()
        t.O_SA_LOGIN_FORM_SVR_NAME = Mock()
        t.O_SA_ACCOUNT_ACCOUNT_SELECTED = Mock()
        t.O_SA_LOGIN_FORM_USER_CENTER_ACCOUNT = Mock()
        t.O_SA_SELECT_SVR_CHARACTER_LIST = Mock(roi=(418, 131, 641, 481))
        timer = patch('tasks.Component.SwitchAccount.login_account.time')
        self.addCleanup(timer.stop)
        timer.start().monotonic.side_effect = count(step=0.5)

    def screenshot(self):
        self.assertTrue(self.frames, '不应继续等待')
        self.frame = self.frames.pop(0)

    def clicks(self):
        return [call.args[0] for call in self.task.click.call_args_list]

    def test_grid_after_cancel_and_switch(self):
        t = self.task
        t._region_select_and_enter = Mock(return_value=True)
        self.frames = [(t.I_CHECK_LOGIN_FORM,), (t.I_SA_NEW_SVR_CANCEL, t.O_SA_CHECK_SELECT_SVR),
                       (t.O_SA_CHECK_SELECT_REGION,)]
        self.assertTrue(t.switch_character('星月'))
        self.assertEqual(self.clicks(), [t.C_SA_LOGIN_FORM_SWITCH_SVR_BTN, t.I_SA_NEW_SVR_CANCEL])
        t._region_select_and_enter.assert_called_once_with('星月', -55)

    def test_server_uses_grid_after_it_opens(self):
        t = self.task
        t._region_select_and_enter = Mock(return_value=True)
        self.frames = [(t.I_CHECK_LOGIN_FORM,), (t.O_SA_CHECK_SELECT_SVR,)]
        self.assertTrue(t.switch_svr('春日'))
        t._region_select_and_enter.assert_called_once_with('春日', 45)

    def test_existing_grid_does_not_click_switch(self):
        t = self.task
        t._region_select_and_enter = Mock(return_value=True)
        self.frames = [(t.O_SA_CHECK_SELECT_REGION,)]
        self.assertTrue(t.switch_character('星月'))
        t.click.assert_not_called()

    def test_legacy_markers_still_work(self):
        t = self.task
        for rule in (t.I_SA_CHECK_SELECT_SVR_1, t.I_SA_CHECK_SELECT_SVR_2):
            self.frames = [(rule,)]
            self.assertEqual(t._open_select_svr(), 'legacy')
        t.click.assert_not_called()

    def test_server_already_selected_on_login_page(self):
        t = self.task
        self.frames = [(t.I_CHECK_LOGIN_FORM, t.O_SA_LOGIN_FORM_SVR_NAME)]
        self.assertTrue(t.switch_svr('春日'))
        t.click.assert_not_called()

    def test_missing_name_can_still_fall_back_to_server(self):
        t = self.task
        t.switch_svr = Mock(return_value=True)
        t.ui_click_until_disappear = Mock()
        self.frames = [(t.I_CHECK_LOGIN_FORM,), (t.I_SA_LOGIN_FORM_APPLE,), (t.I_CHECK_LOGIN_FORM,)]
        self.assertTrue(t.login(AccountInfo(character='', svr='春日')))
        t.switch_svr.assert_called_once_with('春日')

    def test_four_attempts_and_one_user_center_refresh(self):
        t = self.task
        t.screenshot = Mock()
        self.frame = (t.I_CHECK_LOGIN_FORM,)
        t.wait_until_appear = Mock(return_value=True)
        with patch('tasks.base_task.BaseTask.ui_click_until_disappear', return_value=True) as close:
            self.assertIsNone(t._open_select_svr())
            close.assert_called_once()
            self.assertEqual(close.call_args.kwargs['click_target'], t.C_SA_LOGIN_FORM_USER_CENTER_CLOSE_BTN)
        self.assertEqual(self.clicks().count(t.C_SA_LOGIN_FORM_SWITCH_SVR_BTN), 4)
        self.assertEqual(self.clicks().count(t.C_SA_LOGIN_FORM_USER_CENTER), 1)

    def test_sticky_popup_and_unknown_page_never_click_through(self):
        t = self.task
        t.screenshot = Mock()
        self.frame = (t.I_SA_NEW_SVR_CANCEL, t.I_CHECK_LOGIN_FORM, t.O_SA_CHECK_SELECT_REGION)
        self.assertIsNone(t._open_select_svr())
        self.assertEqual(self.clicks(), [t.I_SA_NEW_SVR_CANCEL] * 3)
        t.click.reset_mock()
        self.frame = ()
        self.assertIsNone(t._open_select_svr())
        t.click.assert_not_called()

    def test_exact_name_wins_and_missing_character_must_be_unambiguous(self):
        match = self.task._region_match_card
        self.assertEqual(match(['月', '60 星月'], '星月'), 1)
        self.assertEqual(match(['月'], '星月'), 0)
        self.assertIsNone(match(['星', '月'], '星月'))
        self.assertIsNone(match(['星月', '星月'], '星月'))
        self.assertEqual(match(['春日'], ''), -1)

    def test_ambiguous_cards_do_not_scroll_or_fall_back_to_server(self):
        t = self.task
        t.switch_svr = Mock(return_value=True)
        t.ui_click_until_disappear = Mock()
        grid = (t.O_SA_CHECK_SELECT_REGION,)
        self.frames = [(t.I_CHECK_LOGIN_FORM,), (t.I_SA_LOGIN_FORM_APPLE,), (t.I_CHECK_LOGIN_FORM,),
                       grid, grid, grid]
        t.O_SA_SELECT_SVR_CHARACTER_LIST.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text=name) for name in ('60 星月', '48 星月')]
        self.assertFalse(t.login(AccountInfo(character='星月', svr='春日')))
        t.swipe.assert_not_called()
        t.switch_svr.assert_not_called()
        self.assertNotIn(t.C_SA_REGION_ENTER_GAME_BTN, self.clicks())

    def test_ocr_failure_is_different_from_confirmed_missing_name(self):
        t = self.task
        grid = (t.O_SA_CHECK_SELECT_REGION,)
        self.frames = [grid, grid]
        t.O_SA_SELECT_SVR_CHARACTER_LIST.detect_and_ocr.return_value = []
        self.assertIsNone(t._region_select_and_enter('星月', -55))
        t.swipe.assert_not_called()
        self.frames = [grid, grid]
        t.O_SA_SELECT_SVR_CHARACTER_LIST.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='青山')]
        self.assertFalse(t._region_select_and_enter('星月', -55))
        self.assertIn(t.C_SA_REGION_CLOSE_BTN, self.clicks())

    def test_popup_during_card_search_is_closed_before_ocr(self):
        t = self.task
        self.frames = [(t.I_SA_NEW_SVR_CANCEL,), (t.O_SA_CHECK_SELECT_REGION,)]
        t.O_SA_SELECT_SVR_CHARACTER_LIST.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='60 星月', box=[(10, 150), (90, 150), (90, 180), (10, 180)])]
        self.assertEqual(t._region_find_card('星月', -55), (468, 226))
        self.assertEqual(self.clicks(), [t.I_SA_NEW_SVR_CANCEL])
        self.assertFalse(self.frames)

    def test_popup_and_one_ocr_miss_do_not_count_as_entering(self):
        t = self.task
        t._region_find_card = Mock(return_value=(655, 347))
        grid = (t.O_SA_CHECK_SELECT_REGION,)
        self.frames = [grid, (t.I_SA_NEW_SVR_CANCEL,), grid, (), grid, (), ()]
        self.assertTrue(t._region_select_and_enter('星月', -55))
        self.assertIn(t.I_SA_NEW_SVR_CANCEL, self.clicks())
        self.assertIn(t.C_SA_REGION_ENTER_GAME_BTN, self.clicks())
        self.assertFalse(self.frames)

    def test_cannot_succeed_without_a_card_click(self):
        t = self.task
        t._region_find_card = Mock(return_value=(655, 347))
        self.frames = [(), ()]
        self.assertIsNone(t._region_select_and_enter('星月', -55))
        t.click.assert_not_called()

    def test_failed_open_does_not_fall_back_to_another_character(self):
        t = self.task
        t.switch_svr = Mock(return_value=True)
        t._open_select_svr = Mock(return_value=None)
        t.ui_click_until_disappear = Mock()
        self.frames = [(t.I_CHECK_LOGIN_FORM,), (t.I_SA_LOGIN_FORM_APPLE,), (t.I_CHECK_LOGIN_FORM,)]
        self.assertFalse(t.login(AccountInfo(character='星月', svr='春日')))
        t.switch_svr.assert_not_called()
