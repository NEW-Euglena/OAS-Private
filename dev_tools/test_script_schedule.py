"""用临时配置和模拟进程回放脚本管理接口，不启动主服务。"""
import runpy
import sys
import unittest
from datetime import datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from module.config.config import Config
from module.config.config_model import ConfigModel
from module.server.config_manager import ConfigManager
from module.server.script_process import ScriptState


class ScriptScheduleTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.manager = ConfigManager()
        cls.manager.config_cache = Config
        # 导入真实 main_manager 会枚举用户配置并启动推送线程。
        with patch.dict(sys.modules, {'module.server.main_manager': SimpleNamespace(mm=cls.manager)}):
            cls.api = runpy.run_path('module/server/script_router.py')

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for module in ('module.config.config_model', 'module.server.config_manager'):
            path = patch(f'{module}.Path')
            path.start().cwd.return_value = Path(temp.name)
            self.addCleanup(path.stop)
        self.file = ConfigManager.config_path('demo')
        ConfigModel.write_json('demo', {'pets': {'scheduler': {
            'enable': True, 'server_update': '09:05:00', 'success_interval': '0 01:00:00'}}})
        self.process = SimpleNamespace(state=ScriptState.RUNNING, stop=AsyncMock(),
                                       broadcast_state=AsyncMock())
        self.manager.script_process = {'demo': self.process}

    async def test_rename_and_delete_wait_before_removing_process_and_file(self):
        async def stopping(*, manual):
            self.assertTrue(manual)
            self.assertIs(self.manager.script_process['demo'], self.process)
            self.assertTrue(self.file.is_file())

        self.process.stop.side_effect = stopping
        self.assertTrue(await self.api['config_rename']('demo', 'new'))
        self.process.stop.assert_awaited_once()
        self.assertNotIn('demo', self.manager.script_process)
        self.assertTrue(await self.api['config_rename']('new', 'demo'))
        self.manager.script_process['demo'] = self.process
        self.process.stop.reset_mock()
        self.assertTrue(await self.api['config_delete']('demo'))
        self.process.stop.assert_awaited_once()
        self.assertFalse(self.file.exists())
        self.assertNotIn('demo', self.manager.script_process)

    async def test_failed_stop_keeps_process_and_file(self):
        self.process.stop.side_effect = RuntimeError('停止失败')
        with self.assertRaises(RuntimeError):
            await self.api['config_delete']('demo')
        self.assertTrue(self.file.is_file())
        self.assertIn('demo', self.manager.script_process)

    async def test_name_conflict_does_not_stop_a_running_script(self):
        ConfigModel.write_json('taken', {})
        with self.assertRaises(HTTPException):
            await self.api['config_rename']('demo', 'taken')
        self.process.stop.assert_not_called()
        self.assertIn('demo', self.manager.script_process)

    async def test_inactive_script_needs_no_stop(self):
        self.process.state = ScriptState.INACTIVE
        self.assertTrue(await self.api['config_delete']('demo'))
        self.process.stop.assert_not_called()

    async def test_explicit_time_survives_refresh_interval_and_jitter(self):
        now = datetime.now().replace(microsecond=0)
        for refresh, days in ((time(9, 5), -1), (time(9), 3)):
            config = Config('demo')
            config.pets.scheduler.server_update = refresh
            config.pets.scheduler.float_time = time(0, 5)
            config.save()
            target = now + timedelta(days=days)
            with patch('module.config.config.random.randint', return_value=90):
                self.assertTrue(await self.api['sync_next_run']('demo', 'Pets', str(target)))
            self.assertEqual(Config('demo').pets.scheduler.next_run, target)
            self.process.broadcast_state.assert_awaited_once()
            self.process.broadcast_state.reset_mock()

    async def test_empty_time_keeps_normal_server_schedule(self):
        before = datetime.now().date()
        self.assertTrue(await self.api['sync_next_run']('demo', 'Pets', ''))
        result = Config('demo').pets.scheduler.next_run
        self.assertEqual(result.time(), time(9, 5))
        self.assertIn(result.date() - timedelta(days=1), (before, datetime.now().date()))

    async def test_existing_config_without_process_can_reschedule(self):
        self.manager.script_process.clear()
        target = '2030-01-01 08:00:00'
        self.assertTrue(await self.api['sync_next_run']('demo', 'Pets', target))
        self.assertEqual(str(Config('demo').pets.scheduler.next_run), target)
        self.assertFalse(await self.api['sync_next_run']('missing', 'Pets', target))
        self.assertFalse(ConfigManager.config_path('missing').exists())
        self.assertFalse(self.manager.script_process)

    async def test_invalid_schedule_does_not_write_or_broadcast(self):
        original = self.file.read_bytes()
        with self.assertRaises(HTTPException) as exc:
            await self.api['sync_next_run']('demo', 'Pets', '2030-02-30 08:00:00')
        self.assertEqual(exc.exception.status_code, 400)
        self.assertFalse(await self.api['sync_next_run']('demo', 'MissingTask', ''))
        self.assertEqual(self.file.read_bytes(), original)
        self.process.broadcast_state.assert_not_awaited()
