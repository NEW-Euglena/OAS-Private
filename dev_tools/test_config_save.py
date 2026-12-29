"""回归运行中保存任务配置和手动排程的交错操作。"""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from module.config.config import Config
from module.config.config_model import ConfigModel


class ConfigSaveTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = patch('module.config.config_model.Path')
        path.start().cwd.return_value = Path(directory.name)
        self.addCleanup(path.stop)
        self.now = datetime.now().replace(microsecond=0)

    def test_task_saves_keep_run_now_and_other_live_edits(self):
        worker = Config('fixture')
        worker.model.restart.scheduler.enable = False
        for task in (worker.model.wanted_quests, worker.model.pets):
            task.scheduler.enable = True
            task.scheduler.next_run = self.now + timedelta(hours=1)
        worker.model.running_task = 'DemonEncounter'

        run_now = self.now - timedelta(days=1)
        for task in ('WantedQuests', 'Pets'):
            self.assertTrue(ConfigModel('fixture').script_set_arg(task, 'scheduler', 'next_run', str(run_now)))
        self.assertTrue(ConfigModel('fixture').script_set_arg('Orochi', 'invite_config', 'cooperation_script', 'peer'))
        self.assertTrue(ConfigModel('fixture').script_set_arg('Orochi', 'switch_soul', 'switch_group_team', '5,1'))

        worker.model.daily_trifles.done_record.courtyard_affairs_dt = self.now
        worker.save()
        worker.model.running_task = ''

        worker.reload()
        worker.update_scheduler()
        self.assertEqual({item.command for item in worker.pending_task}, {'WantedQuests', 'Pets'})
        self.assertEqual(worker.orochi.invite_config.cooperation_script, 'peer')
        self.assertEqual(worker.orochi.switch_soul.switch_group_team, '5,1')
        self.assertEqual(worker.daily_trifles.done_record.courtyard_affairs_dt, self.now)
        self.assertEqual(worker.model.running_task, '')
        for task in ('WantedQuests', 'Pets'):
            worker.task_delay(task, success=True, server=False)
        worker.update_scheduler()
        self.assertEqual({item.command for item in worker.waiting_task}, {'WantedQuests', 'Pets'})
        self.assertEqual(worker.pending_task, [])

    def test_old_profile_and_overlapping_edits_in_same_settings_group(self):
        ConfigModel.write_json('fixture', {'orochi': {'invite_config': {'cooperation_script': 'old'}}})
        worker = Config('fixture')
        editor = ConfigModel('fixture')
        self.assertTrue(editor.script_set_arg('Orochi', 'invite_config', 'cooperation_script', 'new'))
        worker.model.orochi.invite_config.default_invite = False
        worker.save()

        result = ConfigModel('fixture')
        self.assertEqual(result.orochi.invite_config.cooperation_script, 'new')
        self.assertFalse(result.orochi.invite_config.default_invite)

    def test_secret_layer_limit_is_an_enum_and_round_trips(self):
        config = ConfigModel('fixture')
        rows = config.script_task('WantedQuests', enhanced=True)['wanted_quests_config']
        row = next(item for item in rows if item['name'] == 'layer_limit')
        self.assertEqual(row['type'], 'enum')
        self.assertEqual(row['value'], '捌')
        self.assertEqual(row['enumEnum'], list('壹贰叁肆伍陆柒捌玖拾') + ['番外', '无限制'])
        key = ('WantedQuests', 'wanted_quests_config', 'layer_limit')
        self.assertTrue(config.script_set_arg(*key, '番外'))
        self.assertFalse(config.script_set_arg(*key, '非法层数'))
        self.assertEqual(ConfigModel('fixture').wanted_quests.wanted_quests_config.layer_limit.value, '番外')

    def test_ocr_and_wanted_preset_validation_precedes_save(self):
        from tasks.WantedQuests.config import WantedSoulSource
        model = Config('fixture').model
        self.assertTrue(model.script_set_arg('GlobalGame', 'ocr_debug', 'ocr_log_days', 2))
        self.assertTrue(model.script_set_arg('GlobalGame', 'ocr_debug', 'ocr_log_max_mb', 17))
        self.assertTrue(model.script_set_arg('WantedQuests', 'wanted_quests_config',
                                             'wanted_soul_source', '按实际路线'))
        for key, value in [('ocr_log_days', 0), ('ocr_log_days', 91),
                           ('ocr_log_max_mb', 0), ('ocr_log_max_mb', 4097)]:
            self.assertFalse(model.script_set_arg('GlobalGame', 'ocr_debug', key, value))
        self.assertFalse(model.script_set_arg('WantedQuests', 'wanted_quests_config',
                                              'wanted_soul_source', '无效来源'))
        for current in (model, ConfigModel('fixture')):
            self.assertEqual(current.global_game.ocr_debug.ocr_log_days, 2)
            self.assertEqual(current.global_game.ocr_debug.ocr_log_max_mb, 17)
            self.assertIs(current.wanted_quests.wanted_quests_config.wanted_soul_source, WantedSoulSource.ROUTE)

    def test_resetting_run_times_preserves_a_new_setting(self):
        worker = Config('fixture')
        worker.save()
        editor = ConfigModel('fixture')
        self.assertTrue(editor.script_set_arg('Orochi', 'invite_config', 'cooperation_script', 'peer'))

        worker.model.reset_datetime_for_all_enabled_tasks(self.now)

        result = ConfigModel('fixture')
        self.assertEqual(result.orochi.invite_config.cooperation_script, 'peer')
        self.assertEqual(result.wanted_quests.scheduler.next_run, self.now)
        self.assertEqual(result.pets.scheduler.next_run, self.now)
