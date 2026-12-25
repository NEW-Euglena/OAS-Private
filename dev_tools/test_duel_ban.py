"""离线验证名仕上阵核对，不退出真实对局。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tasks.Duel import script_task as duel
from tasks.Duel.config import DuelCelebConfig


class DuelBanTests(unittest.TestCase):
    def setUp(self):
        self.task = t = duel.ScriptTask.__new__(duel.ScriptTask)
        t.device = Mock()
        t.conf = SimpleNamespace(duel_celeb_config=DuelCelebConfig(ban_name='平将门'))
        t.click = Mock()
        t.screenshot = Mock()
        t.is_battle_end = Mock(return_value=False)
        t.is_in_real_battle = Mock(return_value=False)
        t.appear = lambda target: target is t.I_D_WORD_BATTLE
        t.duel_exit_battle = Mock()
        t.appear_then_click = Mock(return_value=False)
        t.is_celeb = True
        skip = patch.object(duel, 'sleep')
        skip.start()
        self.addCleanup(skip.stop)

    def test_backward_compatible_and_position_formats(self):
        slots = self.task._ban_slots
        self.assertEqual(slots('平将门'), [(5, '平将门')])
        self.assertEqual(slots(' 2，辉夜姬 '), [(2, '辉夜姬')])
        self.assertEqual(slots('甲,乙,丙,丁,戊'), list(enumerate('甲乙丙丁戊', 1)))
        for invalid in ('', '0,甲', '6,乙', '1,', '甲,乙,丙', '甲,,丙,丁,戊'):
            self.assertEqual(slots(invalid), [])

    def test_fuzzy_match_is_not_single_character_intersection(self):
        compare = self.task._ban_name_matches
        self.assertTrue(compare('平将门', '平将冂'))
        self.assertFalse(compare('平将门', '平安京'))
        self.assertFalse(compare('御馔', '御魂'))
        self.assertFalse(compare('晴明', ''))

    def test_all_five_positions_are_read_in_order(self):
        t = self.task
        t.conf.duel_celeb_config.ban_name = '甲,乙,丙,丁,戊'
        for index, name in enumerate('甲乙丙丁戊', 1):
            stub = patch.object(getattr(t, f'O_D_NAME_{index}'), 'ocr', return_value=name)
            stub.start()
            self.addCleanup(stub.stop)
        self.assertFalse(t.check_celeb_shikigami_banned())
        self.assertEqual([call.args[0].name for call in t.click.call_args_list],
                         [f'duel_click_{i}' for i in range(1, 6)])

    def test_empty_and_transient_mismatch_cannot_forfeit(self):
        t = self.task
        for names in (['', None, ' '], ['辉夜姬', '平将门'], ['甲', '乙', '丙'], ['甲', '', '甲']):
            with self.subTest(names=names), patch.object(t.O_D_NAME_5, 'ocr', side_effect=names) as read:
                self.assertFalse(t.check_celeb_shikigami_banned())
                self.assertLessEqual(read.call_count, 3)

    def test_repeated_mismatch_exits_once(self):
        t = self.task
        with patch.object(t.O_D_NAME_5, 'ocr', side_effect=['辉夜姬', '辉夜姬']):
            t.battle_prepare()
        t.duel_exit_battle.assert_called_once()
        self.assertEqual(t.click.call_count, 2)

    def test_stage_changed_while_reading(self):
        t = self.task
        t.is_in_real_battle.return_value = True
        with patch.object(t.O_D_NAME_5, 'ocr') as read:
            self.assertFalse(t.check_celeb_shikigami_banned())
            read.assert_not_called()

    def test_selection_timeout_does_not_forfeit(self):
        t = self.task
        t.appear = lambda target: target is t.I_BAN_ENSURE
        with patch.object(duel, 'Timer') as timer:
            timer.return_value.reached.return_value = True
            t.battle_prepare()
        t.appear_then_click.assert_not_called()
        t.click.assert_not_called()
        t.duel_exit_battle.assert_not_called()

    def test_ordinary_duel_still_prepares(self):
        t = self.task
        t.is_celeb = False
        t.is_battle_end.side_effect = [False, True]
        t.appear = lambda target: target is t.I_D_PREPARE
        t.is_in_battle_prepare = Mock(return_value=True)
        t.appear_then_click.side_effect = lambda target, **kw: target is t.I_D_PREPARE
        t.reset_device = Mock()
        t.battle_prepare()
        t.reset_device.assert_called_once_with('PREPARE_BEFORE_BATTLE')
        t.click.assert_not_called()
