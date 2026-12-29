"""用临时配置和模拟进程回放脚本管理接口，不启动主服务。"""
import asyncio
import runpy
import sys
import unittest
from datetime import datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException, WebSocketDisconnect

from module.config.config import Config
from module.config.config_model import ConfigModel
from module.server.config_manager import ConfigManager
from module.server.script_process import ScriptProcess, ScriptState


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

    def lifecycle(self, child=None):
        process = ScriptProcess.__new__(ScriptProcess)
        process.config_name = 'demo'
        process._process = child
        process.state = ScriptState.RUNNING if child else ScriptState.INACTIVE
        process.state_queue = process.log_pipe_in = Mock()
        process._lifecycle_lock = Lock()
        process.broadcast_state = AsyncMock()
        self.manager.script_process['demo'] = process
        logs = patch('module.server.log_stats.LOG_ROOT', self.file.parent)
        logs.start()
        self.addCleanup(logs.stop)
        return process

    async def test_stop_during_start_broadcast_leaves_no_running_child(self):
        process = self.lifecycle()

        async def notify(data):
            if data['state'] == ScriptState.RUNNING:
                await self.api['script_stop']('demo')

        process.broadcast_state.side_effect = notify
        with patch('module.server.script_process._SCRIPT_PROCESS_CONTEXT.Process') as create:
            child = create.return_value
            child.is_alive.side_effect = [True, False]
            await self.api['script_start']('demo')
        self.assertIsNone(process._process)
        self.assertEqual(process.state, ScriptState.INACTIVE)
        child.terminate.assert_called_once()
        child.close.assert_called_once()

    async def test_restart_during_stop_notification_keeps_new_child(self):
        old = Mock()
        old.is_alive.side_effect = [True, False]
        process = self.lifecycle(old)

        async def notify(data):
            if data['state'] == ScriptState.INACTIVE:
                await self.api['script_start']('demo')

        process.broadcast_state.side_effect = notify
        with patch('module.server.script_process._SCRIPT_PROCESS_CONTEXT.Process') as create:
            await self.api['script_stop']('demo')
        old.terminate.assert_called_once()
        old.close.assert_called_once()
        self.assertIs(process._process, create.return_value)
        self.assertEqual(process.state, ScriptState.RUNNING)
        create.return_value.start.assert_called_once()

    async def test_start_failure_never_reports_running(self):
        process = self.lifecycle()
        with patch('module.server.script_process._SCRIPT_PROCESS_CONTEXT.Process') as create:
            create.return_value.start.side_effect = OSError('启动失败')
            with self.assertRaises(OSError):
                await self.api['script_start']('demo')
        self.assertEqual(process.state, ScriptState.INACTIVE)
        self.assertIsNone(process._process)
        process.broadcast_state.assert_not_awaited()

    async def test_stop_timeout_keeps_file_and_child_for_retry(self):
        old = Mock()
        old.is_alive.return_value = True
        process = self.lifecycle(old)
        with self.assertRaises(TimeoutError):
            await self.api['config_delete']('demo')
        self.assertTrue(self.file.is_file())
        self.assertIs(self.manager.script_process['demo'], process)
        self.assertIs(process._process, old)
        self.assertEqual(process.state, ScriptState.RUNNING)
        old.join.assert_called_once()
        old.close.assert_not_called()
        process.broadcast_state.assert_not_awaited()

    async def test_restart_while_renaming_preserves_original_config(self):
        old = Mock()
        old.is_alive.side_effect = [True, False]
        process = self.lifecycle(old)

        async def notify(data):
            if data['state'] == ScriptState.INACTIVE:
                await self.api['script_start']('demo')

        process.broadcast_state.side_effect = notify
        with patch('module.server.script_process._SCRIPT_PROCESS_CONTEXT.Process') as create, \
                self.assertRaises(HTTPException) as exc:
            await self.api['config_rename']('demo', 'new')
        self.assertEqual(exc.exception.status_code, 409)
        self.assertTrue(self.file.is_file())
        self.assertIs(self.manager.script_process['demo'], process)
        self.assertIs(process._process, create.return_value)

    async def test_old_websocket_cannot_restart_a_removed_instance(self):
        process = self.process
        process.connect = AsyncMock()
        process.send_json = AsyncMock()
        process.disconnect = AsyncMock()
        process.start = AsyncMock()
        process.stop.side_effect = lambda **kwargs: setattr(process, 'state', ScriptState.INACTIVE)
        commands = iter(('stop', 'start'))

        async def receive():
            command = next(commands, None)
            if command is None:
                raise WebSocketDisconnect()
            if command == 'start':
                await self.api['config_delete']('demo')
            return command

        socket = SimpleNamespace(receive_text=receive)
        handler = self.api['websocket_endpoint']
        with patch.dict(handler.__globals__, log_ws_event=Mock()):
            await handler(socket, 'demo')
        process.stop.assert_awaited_once_with(manual=True)
        self.assertFalse(self.file.exists())
        process.start.assert_not_called()
        process.disconnect.assert_awaited_once_with(socket)

    async def test_replaced_websocket_skips_initial_config_read(self):
        process = self.process
        process.connect = AsyncMock()
        process.disconnect = AsyncMock()
        process.send_json = AsyncMock(side_effect=lambda *_: self.manager.script_process.update(demo=Mock()))
        socket = Mock()
        handler = self.api['websocket_endpoint']
        with patch.dict(handler.__globals__, log_ws_event=Mock()), \
                patch.object(self.manager, 'config_cache') as read:
            await handler(socket, 'demo')
        read.assert_not_called()
        process.disconnect.assert_awaited_once_with(socket)

    async def test_idle_socket_refreshes_due_tasks_without_marking_them_running(self):
        process = self.process
        process.state = ScriptState.INACTIVE
        process.connect = AsyncMock()
        process.disconnect = AsyncMock()
        process.send_json = AsyncMock(return_value=True)
        ConfigModel.write_json('demo', {'running_task': 'Pets', 'pets': {'scheduler': {
            'enable': True, 'next_run': '2099-01-01 09:00:00'}}})
        events = iter(('tick', 'get_schedule', 'disconnect'))

        async def receive():
            action = next(events)
            if action == 'tick':
                ConfigModel.write_json('demo', {'running_task': 'Pets', 'pets': {'scheduler': {
                    'enable': True, 'next_run': '2020-01-01 09:00:00'}}})
                raise asyncio.TimeoutError
            if action == 'disconnect':
                raise WebSocketDisconnect()
            return action

        socket = SimpleNamespace(receive_text=receive)
        handler = self.api['websocket_endpoint']
        with patch.dict(handler.__globals__, log_ws_event=Mock()):
            await handler(socket, 'demo')
        frames = [c.args[1] for c in process.send_json.await_args_list]
        self.assertEqual([set(frame) for frame in frames], [{'state'}, {'schedule'}, {'schedule'}])
        self.assertIn('Pets', [row['name'] for row in frames[1]['schedule']['waiting']])
        for frame in (frames[2], process.broadcast_state.await_args.args[0]):
            self.assertEqual(frame['schedule']['running'], {})
            self.assertIn('Pets', [row['name'] for row in frame['schedule']['pending']])
        process.disconnect.assert_awaited_once_with(socket)

    async def test_stopped_manual_schedule_and_empty_queue(self):
        self.process.state = ScriptState.INACTIVE
        await self.api['sync_next_run']('demo', 'Pets', '2020-01-01 00:00:00')
        data = self.process.broadcast_state.await_args.args[0]['schedule']
        self.assertEqual(data['running'], {})
        self.assertIn('Pets', [row['name'] for row in data['pending']])
        config = Config('demo')
        config.model.running_task = 'Pets'
        with patch('module.config.config.logger.info') as log:
            stopped = self.api['_schedule_data'](config, self.process)
        self.assertFalse(any('Pets 正在运行' in str(c) for c in log.call_args_list))
        self.assertEqual(stopped['running'], {})
        self.assertEqual(Config('demo').model.running_task, 'Pets')
        config = Config('demo')
        config.update_scheduler = Mock()
        config.get_next = Mock(side_effect=AssertionError('概览不应选取下一任务'))
        self.assertEqual(self.api['_schedule_data'](config, self.process),
                         {'running': {}, 'pending': [], 'waiting': []})

    async def test_idle_refresh_is_discarded_if_process_restarts_or_is_replaced(self):
        handler = self.api['websocket_endpoint']
        process = self.process
        for replaced in (True, False):
            with self.subTest(replaced=replaced):
                self.manager.script_process['demo'] = process
                process.state = ScriptState.INACTIVE
                process.connect = AsyncMock()
                process.disconnect = AsyncMock()
                process.send_json = AsyncMock(return_value=True)
                socket = SimpleNamespace(receive_text=AsyncMock(
                    side_effect=[asyncio.TimeoutError(), WebSocketDisconnect()]))
                initial = Config('demo')

                def read(name):
                    if read_config.call_count > 1:
                        if replaced:
                            self.manager.script_process[name] = Mock()
                        else:
                            process.state = ScriptState.RUNNING
                    return initial

                with patch.dict(handler.__globals__, log_ws_event=Mock()), \
                        patch.object(self.manager, 'config_cache', side_effect=read) as read_config:
                    await handler(socket, 'demo')
                self.assertEqual(process.send_json.await_count, 2)
                process.disconnect.assert_awaited_once_with(socket)

    async def test_live_snapshot_uses_actual_task_and_preserves_other_pending_tasks(self):
        config = Config('demo')
        config.update_scheduler = Mock()
        config.pending_task = [SimpleNamespace(command=name, next_run=datetime(2020, 1, 1))
                               for name in ('Nian', 'Pets')]
        config.model = SimpleNamespace(running_task='Pets')
        data = self.api['_schedule_data'](config, self.process)
        self.assertEqual(data['running']['name'], 'Pets')
        self.assertEqual([row['name'] for row in data['pending']], ['Nian'])
        config.model.running_task = ''
        self.assertEqual(self.api['_schedule_data'](config, self.process)['running'], {})

    async def test_rename_and_delete_wait_before_removing_process_and_file(self):
        async def stopping(*, manual):
            self.assertTrue(manual)
            self.assertIs(self.manager.script_process['demo'], self.process)
            self.assertTrue(self.file.is_file())
            self.process.state = ScriptState.INACTIVE

        self.process.stop.side_effect = stopping
        self.assertTrue(await self.api['config_rename']('demo', 'new'))
        self.process.stop.assert_awaited_once()
        self.assertNotIn('demo', self.manager.script_process)
        self.assertTrue(await self.api['config_rename']('new', 'demo'))
        self.manager.script_process['demo'] = self.process
        self.process.state = ScriptState.RUNNING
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
