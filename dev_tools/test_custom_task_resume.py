"""在临时目录模拟任务重启，不读写用户配置。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from module.exception import TaskEnd
from tasks.CustomTask.config import CustomTask
from tasks.CustomTask.script_task import ScriptTask


def chain(*types):
    entries = []
    for index, kind in enumerate(types):
        settings = {}
        if kind == 'AccountSwitch':
            settings = {'account': {'account': f'test_user_{index}', 'svr': '测试服'}}
        entries.append(dict(id=str(index), type=kind, settings=settings))
    return CustomTask(entries=entries)


class ResumeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        location = patch('tasks.CustomTask.script_task.PROGRESS_DIR', self.folder)
        location.start()
        self.addCleanup(location.stop)
        self.chain = chain('Exploration', 'RealmRaid', 'ActivityShikigami')

    def execute(self, *results, name='test', error=TaskEnd):
        task = ScriptTask.__new__(ScriptTask)
        model = SimpleNamespace(custom_task=CustomTask.model_validate_json(self.chain.model_dump_json()))
        task.config = SimpleNamespace(config_name=name, model=model)
        task.device = Mock()
        task.goto_page = Mock()
        task.set_next_run = Mock()
        task.run_entry = Mock(side_effect=results)
        with self.assertRaises(error):
            task.run()
        if error is TaskEnd:
            task.set_next_run.assert_called_once_with('CustomTask', success=bool(results and results[-1]),
                                                       finish=True)
        return [call.args[0].id for call in task.run_entry.call_args_list]

    def test_retry_then_new_cycle(self):
        self.assertEqual(self.execute(True, False), ['0', '1'])
        self.assertEqual(self.execute(False), ['1'])
        self.assertEqual(self.execute(True, True), ['1', '2'])
        self.assertEqual(self.execute(True, True, True), ['0', '1', '2'])

    def test_exception_and_other_config(self):
        self.execute(True, True, RuntimeError(), error=RuntimeError)
        self.assertEqual(self.execute(False, name='other'), ['0'])
        self.assertEqual(self.execute(True), ['2'])

    def test_changed_parameters_or_order_invalidate_progress(self):
        self.execute(True, False)
        self.chain.entries[0].settings['scrolls']['scrolls_threshold'] = 28
        self.assertEqual(self.execute(True, False), ['0', '1'])
        self.chain.entries.reverse()
        self.assertEqual(self.execute(False), ['2'])

    def test_empty_chain_clears_checkpoint(self):
        self.execute(True, False)
        previous, self.chain = self.chain, chain()
        self.execute()
        self.chain = previous
        self.assertEqual(self.execute(False), ['0'])

    def test_restore_last_account_before_continuing(self):
        self.chain = chain('AccountSwitch', 'Exploration', 'AccountSwitch', 'RealmRaid', 'Exploration')
        self.execute(True, True, True, True, False)
        self.assertNotIn('test_user', next(self.folder.glob('*.json')).read_text('utf8'))
        self.assertEqual(self.execute(False), ['2'])
        self.assertEqual(self.execute(True, True), ['2', '4'])

    def test_pending_switch_needs_no_previous_account(self):
        self.chain = chain('AccountSwitch', 'Exploration', 'AccountSwitch')
        self.execute(True, True, False)
        self.assertEqual(self.execute(True), ['2'])

    def test_damaged_file_does_not_skip_entries(self):
        self.execute(True, False)
        next(self.folder.glob('*.json')).write_text('{', encoding='utf8')
        self.assertEqual(self.execute(False), ['0'])
