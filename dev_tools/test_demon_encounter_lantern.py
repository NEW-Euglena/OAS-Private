"""模拟逢魔灯笼的页面切换、入口超时和延迟弹窗。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from module.exception import TaskEnd
from tasks.DemonEncounter import script_task as demon


class LanternTests(unittest.TestCase):
    def setUp(self):
        self.task = task = demon.ScriptTask.__new__(demon.ScriptTask)
        self.box = SimpleNamespace(box_buy_sushi=False)
        task.config = SimpleNamespace(demon_encounter=SimpleNamespace(box_buy_config=self.box))
        task.device = Mock()
        task.click = Mock(return_value=True)
        task.appear_then_click = Mock(return_value=False)
        task.run_general_battle = Mock()
        task.execute_boss = Mock()
        task.set_next_run = Mock()
        self.now = 0
        clock_patch = patch.object(demon, 'time')
        clock = clock_patch.start()
        self.addCleanup(clock_patch.stop)
        clock.monotonic.side_effect = lambda: self.now
        clock.sleep.side_effect = self.advance

    def advance(self, seconds):
        self.now += seconds
        if self.now > 70:
            self.fail('灯笼流程未按时返回')

    def frames(self, *images):
        index = -1

        def screenshot():
            nonlocal index
            self.advance(0.2)
            index = min(index + 1, len(images) - 1)

        self.task.screenshot = screenshot
        self.task.appear = lambda rule, **kwargs: any(rule is item for item in images[index])

    def test_each_entry_times_out_after_one_click(self):
        task = self.task
        for handler in (task._box, task._mail, task._battle, task._realm, task._boss):
            with self.subTest(handler=handler.__name__):
                self.now = 0
                self.frames([task.I_DE_LOCATION])
                task.click.reset_mock()
                handler(task.C_DE_1)
                task.click.assert_called_once_with(task.C_DE_1, interval=0)
                self.assertGreaterEqual(self.now, 5)
                self.assertLess(self.now, 6)
        task.execute_boss.assert_not_called()
        task.run_general_battle.assert_not_called()

    def test_abnormal_counter_has_deadline(self):
        task = self.task
        self.frames([task.I_DE_LOCATION])
        with (patch.object(demon, 'Timer') as timer,
              patch.object(task.O_DE_COUNTER, 'ocr', return_value=(0, 0, 0))):
            timer.return_value.reached.return_value = True
            task.execute_lantern()
        task.click.assert_not_called()
        task.appear_then_click.assert_not_called()

    def test_empty_lantern_has_priority(self):
        task = self.task
        self.frames([task.I_DE_DEFEAT_1, task.I_DE_BOX])
        self.assertIs(task.check_lantern(1), demon.LanternClass.EMPTY)

    def test_snapshot_uses_one_frame(self):
        task = self.task
        task.screenshot = Mock()
        task.check_lantern = Mock(return_value=demon.LanternClass.EMPTY)
        self.assertEqual(task.scan_lantern_types(), dict.fromkeys(range(1, 5), demon.LanternClass.EMPTY))
        task.screenshot.assert_called_once_with()
        self.assertEqual(task.check_lantern.call_args_list, [call(i, screenshot=False) for i in range(1, 5)])

    def test_timeout_skips_only_current_position(self):
        task = self.task
        self.frames([task.I_DE_LOCATION, task.I_DE_AWARD])
        task.wait_until_appear = Mock(return_value=True)
        task.scan_lantern_types = Mock(return_value=dict.fromkeys(range(1, 5), demon.LanternClass.BOX))
        task.check_lantern = Mock(side_effect=[demon.LanternClass.BOX, demon.LanternClass.EMPTY,
                                               demon.LanternClass.MAIL, demon.LanternClass.MYSTERY])
        task._mail = Mock()
        with (patch.object(demon, 'Timer') as timer,
              patch.object(task.O_DE_COUNTER, 'ocr', return_value=(0, 4, 4))):
            timer.return_value.reached.return_value = True
            task.execute_lantern()
        self.assertEqual(task.check_lantern.call_args_list, [call(i) for i in range(1, 5)])
        task.click.assert_called_once_with(task.C_DE_1, interval=0)
        task._mail.assert_called_once_with(task.C_DE_3)
        task.set_next_run.assert_not_called()

    def test_mail_has_a_bounded_answer_wait(self):
        task = self.task
        self.frames([task.I_LETTER_CLOSE])
        task.ui_reward_appear_click = Mock(return_value=False)
        with (patch.object(task.O_LETTER_QUESTION, 'detect_text', return_value='测试题目'),
              patch.object(task.O_LETTER_ANSWER_1, 'detect_text', return_value='其余选项皆对'),
              patch.object(task.O_LETTER_ANSWER_2, 'detect_text', return_value='选项二'),
              patch.object(task.O_LETTER_ANSWER_3, 'detect_text', return_value='选项三')):
            task._mail(task.C_DE_2)
        self.assertLess(self.now, 17)
        self.assertEqual(task.click.call_args_list[0], call(task.C_DE_2, interval=0))
        self.assertIs(task.click.call_args.args[0], task.C_ANSWER_1)

    def test_stale_popup_does_not_trigger_purchase_or_next_entry(self):
        task = self.task
        self.frames([task.I_DE_LOCATION, task.I_JADE_50, task.I_MYSTERY_AMULET], [task.I_DE_LOCATION])
        task._confirm_lantern_map()
        task.click.assert_called_once_with(task.I_DE_FIND, interval=1)
        self.frames([])
        with self.assertRaises(TaskEnd):
            task._confirm_lantern_map()
        task.set_next_run.assert_called_once_with(task='DemonEncounter', success=False, finish=True, server=False)

    def test_box_respects_purchase_settings(self):
        task = self.task
        for item, enabled, buy in ((task.I_MYSTERY_AMULET, False, True), (task.I_SUSHI, False, False),
                                   (task.I_SUSHI, True, True)):
            with self.subTest(item=item.name, enabled=enabled):
                self.box.box_buy_sushi = enabled
                self.frames([task.I_JADE_50, item], [task.I_JADE_50, item], [task.I_DE_LOCATION])
                task.click.reset_mock()
                task.appear_then_click.return_value = True
                task._box(task.C_DE_2)
                self.assertEqual(task.click.call_args_list[0], call(task.C_DE_2, interval=0))
                self.assertEqual(sum(c.args[0] is task.I_JADE_50 for c in task.click.call_args_list), int(buy))

    def test_box_does_not_repay_when_reward_overlaps_or_arrives_late(self):
        task = self.task
        price = [task.I_JADE_50, task.I_MYSTERY_AMULET]
        for gap in (price, []):
            with self.subTest(gap=bool(gap)):
                task.click.reset_mock()
                task.ui_reward_appear_click = Mock(return_value=True)
                self.frames(price, price, gap, price + [task.I_UI_REWARD], price, [task.I_DE_LOCATION])
                task._box(task.C_DE_1)
                self.assertEqual(task.click.call_args_list.count(call(task.I_JADE_50, interval=1)), 1)
                task.ui_reward_appear_click.assert_called_once()

    def test_box_reward_already_visible_no_purchase(self):
        task = self.task
        task.ui_reward_appear_click = Mock(return_value=True)
        self.frames([task.I_JADE_50], [task.I_UI_REWARD, task.I_JADE_50, task.I_MYSTERY_AMULET],
                    [task.I_DE_LOCATION])
        task._box(task.C_DE_1)
        task.click.assert_called_once_with(task.C_DE_1, interval=0)
        task.ui_reward_appear_click.assert_called_once()

    def test_box_throttled_first_click_and_no_receipt(self):
        t = self.task
        price = [t.I_JADE_50, t.I_MYSTERY_AMULET]
        self.frames(price, price, price, [])
        t.click.side_effect = [True, False, True]
        t._box(t.C_DE_1)
        self.assertEqual(t.click.call_args_list.count(call(t.I_JADE_50, interval=1)), 2)
        self.assertLess(self.now, 7)

    def test_fire_button_and_direct_battle(self):
        task = self.task
        for handler, fire in ((task._battle, task.I_DE_SMALL_FIRE), (task._realm, task.I_DE_REALM_FIRE)):
            with self.subTest(handler=handler.__name__):
                task.run_general_battle.reset_mock()
                task.appear_then_click.reset_mock()
                self.frames([task.I_DE_LOCATION, fire], [task.I_PREPARE_HIGHLIGHT])
                handler(task.C_DE_3)
                self.assertIs(task.appear_then_click.call_args.args[0], fire)
                task.run_general_battle.assert_called_once()
        task.run_general_battle.reset_mock()
        self.frames([], [task.I_BATTLE_INFO])
        task._battle(task.C_DE_3)
        task.run_general_battle.assert_called_once()

    def test_stuck_fire_button_does_not_start_battle(self):
        task = self.task
        self.frames([task.I_DE_LOCATION, task.I_DE_REALM_FIRE])
        task._realm(task.C_DE_3)
        task.run_general_battle.assert_not_called()
        task.click.assert_called_once_with(task.C_DE_3, interval=0)

    def test_boss_entry_preserves_existing_routes(self):
        task = self.task
        task.ui_click_until_disappear = Mock()
        self.frames([task.I_BOSS_KILLED])
        task._boss(task.C_DE_4)
        task.execute_boss.assert_not_called()
        task.ui_click_until_disappear.assert_called_once()
        self.frames([task.I_BOSS_FIRE])
        task._boss(task.C_DE_4)
        task.execute_boss.assert_called_once()
