"""离线回放调度、协作与脚本退出，避免把缺少结果的运行判定为成功。"""
import asyncio
import tempfile
import unittest
from datetime import date
from pathlib import Path
from threading import Lock
from unittest.mock import AsyncMock, Mock, patch

from module.server.log_stats import LogStatsParser
from module.server.script_process import ScriptProcess
from module.server.stats_router import StatsResponse
from script import Script


def line(second, content):
    return f'2026-01-02 12:00:{second:02d}.000 | script.py:0744 | INFO | {content}'


def start(name='Duel'):
    return [line(0, f'[脚本] 调度: 开始任务 `{name}`'), '═' * 60, '─' * 20 + name + '─' * 20,
            '═' * 60, line(1, '执行任务')]


def run_record(lines, task='Duel'):
    return LogStatsParser.parse_lines(lines)['tasks'][task]['runs'][0]


class RunOutcomeTests(unittest.TestCase):
    def test_explicit_result_stops_timing_before_idle(self):
        for result in ('completed', 'abnormal', 'waiting', 'failed', 'interrupted', 'delayed'):
            with self.subTest(result=result):
                body = start() + [line(3, f'[脚本] 调度: 任务 `Duel` 执行结束 (result={result})'),
                                  line(50, '事件循环空闲')]
                record = run_record(body)
                self.assertEqual(record['status'], result)
                self.assertEqual(record['end_time'], '2026-01-02 12:00:03.000')

    def test_snapshot_and_mismatched_name_do_not_close_real_run(self):
        parser = LogStatsParser()
        parser.consume_lines(start() + [line(2, '[脚本] 调度: 任务 `Other` 执行结束 (result=completed)')])
        self.assertEqual(parser.snapshot()['tasks']['Duel']['runs'][0]['status'], 'open')
        parser.consume_lines([line(3, '[脚本] 调度: 任务 `Duel` 执行结束 (result=completed)')])
        self.assertEqual(parser.snapshot()['tasks']['Duel']['runs'][0]['status'], 'completed')

    def test_legacy_logs(self):
        self.assertEqual(run_record(start() + [line(2, '[脚本] 调度: 任务 `Duel` 执行结束')])['status'], 'ended')
        self.assertEqual(run_record(start() + [line(2, 'Duel task ended')])['status'], 'ended')
        self.assertEqual(run_record(start() + [line(2, '[协同] 等待: 乙 (Raid); Duel 将在 稍后 重试'),
                              line(3, '[脚本] 调度: 任务 `Duel` 执行结束')])['status'], 'waiting')
        self.assertEqual(run_record(start() + [line(2, '[脚本] 请求人工接管')])['status'], 'abnormal')
        self.assertEqual(run_record(start() + [line(2, '战斗错误后重试')])['status'], 'open')
        self.assertEqual(run_record(start() + start('Orochi'))['status'], 'interrupted')

    def test_http_response_keeps_status_and_incremental_counts(self):
        parsed = LogStatsParser.parse_lines(start() + [
            line(3, '[脚本] 调度: 任务 `Duel` 执行结束 (result=waiting)')])
        response = StatsResponse(**parsed)
        self.assertEqual(response.tasks['Duel'].runs[0].status, 'waiting')
        self.assertEqual(response.total_task_run_count, 1)

    def test_scheduler_mapping(self):
        for source, success, expected in [
            ('cooperation_waiting', True, 'waiting'), ('cooperation_failed', True, 'failed'),
            ('server_update_delayed', True, 'delayed'), ('recovered', True, 'completed'),
            ('interrupted', True, 'interrupted'), ('', True, 'completed'), ('', False, 'failed'),
        ]:
            script = Script.__new__(Script)
            script.last_task_runtime_outcome = {'status': source}
            self.assertEqual(script._run_result(success), expected)

    def test_stop_reports_manual_only_for_running_instance(self):
        for manual, status in [(True, 'stopped'), (False, 'interrupted')]:
            with tempfile.TemporaryDirectory() as tmp, patch('module.server.log_stats.LOG_ROOT', Path(tmp)):
                path = Path(tmp) / f'{date.today()}_test.txt'
                path.write_text('\n'.join(start()) + '\n', encoding='utf8')
                process = ScriptProcess.__new__(ScriptProcess)
                process.config_name = 'test'
                process._lifecycle_lock = Lock()
                process.broadcast_state = AsyncMock()
                process._process = Mock()
                process._process.is_alive.side_effect = [True, False]
                asyncio.run(process.stop(manual=manual))
                after = path.read_text(encoding='utf8')
                self.assertEqual(run_record(after.splitlines())['status'], status)
                asyncio.run(process.stop(manual=manual))
                self.assertEqual(path.read_text(encoding='utf8'), after)
