"""庭院轮换、同帧缓存与误判保护，不读取用户配置。"""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from tasks.AltAccounts import costume_auto as auto
from tasks.Component.Costume.assets import CostumeAssets
from tasks.Component.Costume.config import MainType
from tasks.CubWar.assets import CubWarAssets
from tasks.GameUi.assets import GameUiAssets
from tasks.WantedQuests.script_task import ScriptTask


class MainCostumeTests(unittest.TestCase):
    def setUp(self):
        self.task = t = ScriptTask.__new__(ScriptTask)
        t.device = Mock(image_frame_id='帧一')
        t.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        t.device.get_image_batch_cache.return_value = {'matched': False}
        t.config = Mock()
        t.config.global_game.costume_config.costume_main_type = MainType.COSTUME_MAIN
        t.check_costume_main(MainType.COSTUME_MAIN)
        self.addCleanup(t.check_costume_main, MainType.COSTUME_MAIN)

    def test_in_place_switch_and_default_restore(self):
        t = self.task
        rule = t.I_CHECK_MAIN
        main_file = rule.file
        cub_file = CubWarAssets.I_MAIN_GOTO_CUB_WAR.file
        t.check_costume_main(MainType.COSTUME_MAIN_4)
        self.assertEqual(CubWarAssets.I_MAIN_GOTO_CUB_WAR.file, CostumeAssets.I_MAIN_GOTO_CUB_WAR_4.file)
        t.check_costume_main(MainType.COSTUME_MAIN_18)
        self.assertEqual(CubWarAssets.I_MAIN_GOTO_CUB_WAR.file, cub_file)
        self.assertEqual(len(rule.targets), 3)
        with patch('tasks.base_task.get_image_client') as client:
            t.prepare_appear_cache([rule])
            client.assert_not_called()
        t.check_costume_main(MainType.COSTUME_MAIN)
        self.assertIs(rule, GameUiAssets.I_CHECK_MAIN)
        self.assertFalse(hasattr(rule, 'targets'))
        self.assertEqual(rule.file, main_file)

    def test_probe_once_per_frame_without_changing_config(self):
        t = self.task
        with patch.object(auto, 'detect_main_fallback', side_effect=[MainType.COSTUME_MAIN_3, None]) as probe:
            self.assertTrue(t.appear(t.I_CHECK_MAIN))
            self.assertTrue(t.appear(t.I_CHECK_MAIN))
            self.assertTrue(t.special_main)
            self.assertIs(t.config.global_game.costume_config.costume_main_type, MainType.COSTUME_MAIN)
            probe.assert_called_once()
            t.device.image_frame_id = '帧二'
            self.assertFalse(t.appear(t.I_CHECK_MAIN))
            self.assertEqual(probe.call_count, 2)
        self.assertEqual(t.device.invalidate_image_batch_cache.call_count, 2)
        t.config.save.assert_not_called()

    def test_rotation_manager_keeps_control(self):
        t = self.task
        t._main_managed_by_rotation = True
        with patch.object(auto, 'detect_main_fallback') as probe:
            self.assertFalse(t.appear(t.I_CHECK_MAIN))
            probe.assert_not_called()

    def test_current_match_skips_extra_work(self):
        t = self.task
        t.device.get_image_batch_cache.return_value = {'matched': True}
        with patch.object(auto, 'detect_main_fallback') as probe:
            self.assertTrue(t.appear(t.I_CHECK_MAIN))
            probe.assert_not_called()

    def test_requires_common_icons_and_independent_feature(self):
        image = self.task.device.image

        def insert(rule):
            template = rule.image
            x, y = rule.roi_front[:2]
            h, w = template.shape[:2]
            image[y:y+h, x:x+w] = template

        insert(CostumeAssets.I_CHECK_MAIN_1)
        self.assertIsNone(auto.detect_main_fallback(image, MainType.COSTUME_MAIN))
        insert(GameUiAssets.I_MAIN_GOTO_FRIENDS)
        insert(GameUiAssets.I_MAIN_GOTO_ONMYODO)
        self.assertIsNone(auto.detect_main_fallback(image, MainType.COSTUME_MAIN))
        insert(CostumeAssets.I_MAIN_GOTO_TOWN_1)
        self.assertIs(auto.detect_main_fallback(image, MainType.COSTUME_MAIN), MainType.COSTUME_MAIN_1)
