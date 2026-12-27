"""离线回放道馆宣战，检查确认前后的本地次数。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tasks.Dokan import script_task as dokan


class TestDeclare(TestCase):
    def setUp(self):
        t = self.task = object.__new__(dokan.ScriptTask)
        t.device = Mock()
        t.config = Mock(dokan=dokan.Dokan())
        t.screenshot = Mock()
        t.find_all_element = Mock(return_value=[(50, 50, 20, 20)])
        t.I_RIGHTPAD_POINT_BOUNTY = Mock(roi_back=(0, 0, 100, 100))
        t.O_DOKAN_RIGHTPAD_BOUNTY = Mock(roi=(1, 2, 3, 4))
        t.O_DOKAN_RIGHTPAD_BOUNTY.ocr.return_value = '80'
        t.O_DOKAN_CENTER_PEOPLE_NUMBER = Mock(roi=(4, 3, 2, 1))
        t.O_DOKAN_CENTER_PEOPLE_NUMBER.detect_text.return_value = '20'
        t.O_DOKAN_MAP = Mock()
        t.O_DOKAN_MAP.detect_and_ocr.return_value = []
        t.ui_click = Mock()
        t.ui_click_until_appear_or_timeout = Mock(return_value=True)
        t.ui_click_until_disappear = Mock(return_value=True)
        self.visible = [t.I_CENTER_POINT_PEOPLE_NUMBER, t.I_CENTER_GUANZHU_XIUXI]
        t.appear = lambda rule: rule in self.visible
        sleeper = patch.object(dokan, 'sleep')
        self.addCleanup(sleeper.stop)
        self.sleep = sleeper.start()

    def find(self, refreshes=1):
        t = self.task
        t.config.dokan.dokan_config.find_dokan_refresh_count = refreshes
        result = t.find_dokan()
        self.assertEqual(t.I_RIGHTPAD_POINT_BOUNTY.roi_back, (0, 0, 100, 100))
        self.assertEqual(t.O_DOKAN_RIGHTPAD_BOUNTY.roi, (1, 2, 3, 4))
        self.assertEqual(t.O_DOKAN_CENTER_PEOPLE_NUMBER.roi, (4, 3, 2, 1))
        self.assertEqual(t.config.dokan.attack_count_config.remain_attack_count, 2 - int(result))
        self.assertEqual(t.config.save.call_count, int(result))
        return result

    def test_confirm_not_clicked_never_consumes_attempt(self):
        self.task.ui_click_until_disappear.return_value = False
        self.assertFalse(self.find())
        self.assertFalse(self.find(0))

    def test_missing_success_marker_keeps_count(self):
        self.assertFalse(self.find())
        self.assertFalse(self.find(0))

    def test_missing_ocr_does_not_declare(self):
        t = self.task
        t.O_DOKAN_RIGHTPAD_BOUNTY.ocr.return_value = None
        self.assertFalse(self.find(0))
        t.O_DOKAN_RIGHTPAD_BOUNTY.ocr.return_value = '80'
        t.O_DOKAN_CENTER_PEOPLE_NUMBER.detect_text.return_value = None
        self.assertFalse(self.find(0))
        t.ui_click_until_disappear.assert_not_called()

    def test_unknown_quota_is_not_completion(self):
        t = self.task
        self.visible.append(t.I_RYOU_DOKAN_FINDING_DOKAN)
        t.config.dokan.dokan_config.try_start_dokan = True
        t.found_dokan_cnt = 0
        t.find_dokan = Mock()
        with self.assertRaises(dokan.DokanNotStartedError):
            t.run_on_dokan_map()
        t.find_dokan.assert_not_called()
        t.config.save.assert_not_called()
        self.assertEqual(t.screenshot.call_count, 3)

    def test_zero_quota_after_a_missing_frame_stops_normally(self):
        t = self.task
        self.visible.append(t.I_RYOU_DOKAN_FINDING_DOKAN)
        t.config.dokan.dokan_config.try_start_dokan = True
        t.found_dokan_cnt = 0
        t.update_remain_attack_count = Mock(side_effect=[-1, 0])
        with self.assertRaises(dokan.DokanFinishedError):
            t.run_on_dokan_map()
        self.assertEqual(t.update_remain_attack_count.call_count, 2)

    def test_found_on_map_debits_once(self):
        self.visible.append(self.task.I_RYOU_DOKAN_FOUND_DOKAN)
        self.assertTrue(self.find(0))

    def test_retry_only_after_cooldown(self):
        t = self.task
        t.O_DOKAN_MAP.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='宣战冷却剩余 8 秒')]

        def visible(rule):
            if t.ui_click_until_disappear.call_count == 1:
                return rule is t.I_CENTER_CHALLENGE
            return rule in self.visible or rule is t.I_RYOU_DOKAN_GATHERING

        t.appear = visible
        self.assertTrue(self.find())
        self.sleep.assert_any_call(10)
        self.assertEqual(t.ui_click_until_disappear.call_count, 2)

    def test_cooldown_with_no_challenge_stops(self):
        t = self.task
        t.O_DOKAN_MAP.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='冷却中')]
        self.assertFalse(self.find())
        self.assertEqual(t.ui_click_until_disappear.call_count, 1)

    def test_no_fallback_for_empty_list_or_zero_people(self):
        t = self.task
        t.O_DOKAN_CENTER_PEOPLE_NUMBER.detect_text.return_value = '0'
        self.assertFalse(self.find(0))
        t.find_all_element.return_value = []
        self.assertFalse(self.find(0))
        t.ui_click_until_disappear.assert_not_called()

    def test_refresh_timeout_stops_before_declaring(self):
        t = self.task
        t.swipe = Mock()
        self.visible.append(t.I_RYOU_DOKAN_FINDING_DOKAN)
        t.find_all_element.return_value = []
        t.ui_click_until_appear_or_timeout.return_value = False
        self.assertFalse(self.find(2))
        t.ui_click.assert_not_called()
        t.ui_click_until_disappear.assert_not_called()
        self.assertEqual(t.swipe.call_count, 3)

    def test_stuck_refresh_confirmation_does_not_use_stale_list(self):
        t = self.task
        t.swipe = Mock()
        self.visible.append(t.I_RYOU_DOKAN_FINDING_DOKAN)
        t.find_all_element.side_effect = [[], [], [], [(50, 50, 20, 20)]]
        t.ui_click_until_disappear.return_value = False
        self.assertFalse(self.find())
        self.assertEqual(t.find_all_element.call_count, 3)
        t.ui_click_until_disappear.assert_called_once_with(t.I_REFRESH_ENSURE, interval=1, timeout=6, max_clicks=3)

    def test_refresh_followed_by_verified_declaration_debits_once(self):
        t = self.task
        t.swipe = Mock()
        self.visible.append(t.I_RYOU_DOKAN_FINDING_DOKAN)
        t.find_all_element.side_effect = [[], [], [], [(50, 50, 20, 20)]]

        def confirm(rule, **kw):
            if rule is t.I_CHALLENGE_ENSURE:
                self.visible.append(t.I_RYOU_DOKAN_CHECK)
            return True

        t.ui_click_until_disappear.side_effect = confirm
        self.assertTrue(self.find())
        self.assertEqual(t.find_all_element.call_count, 4)
        self.assertEqual(t.ui_click_until_disappear.call_count, 2)

    def test_fallback_reselects_lowest_ratio_and_respects_minimum(self):
        t = self.task
        t.find_all_element.return_value = [(50, 50, 20, 20), (90, 90, 20, 20)]
        t.config.dokan.dokan_config.min_people_num = 15
        t.O_DOKAN_RIGHTPAD_BOUNTY.ocr.side_effect = ['120', '50']
        t.O_DOKAN_CENTER_PEOPLE_NUMBER.detect_text.side_effect = ['20', '10']
        self.visible.append(t.I_RYOU_DOKAN_CHECK)
        selected = []

        def open_item(rule, *args, **kwargs):
            if rule is t.I_RIGHTPAD_POINT_BOUNTY:
                selected.append(rule.roi_back)
            return True

        t.ui_click_until_appear_or_timeout.side_effect = open_item
        self.assertTrue(self.find(0))
        self.assertEqual(selected, [(40, 40, 40, 40), (80, 80, 40, 40), (40, 40, 40, 40)])

    def test_cooldown_stops_after_three_attempts(self):
        t = self.task
        t.O_DOKAN_MAP.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='冷却 2 秒')]
        t.appear = lambda rule: (rule in self.visible or
                                 (rule is t.I_CENTER_CHALLENGE and t.ui_click_until_disappear.called))
        self.assertFalse(self.find())
        self.assertEqual(t.ui_click_until_disappear.call_count, 3)
