"""离线验证进度面板的调度、战斗事件和日期边界。"""
import asyncio
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException

from module.server import log_stats
from module.server.stats_router import stats_app, task_progress
from module.server.task_progress import ProgressService


def begin(task):
    return f'[脚本] 调度: 开始任务 `{task}`'


def end(task, result='completed'):
    return f'[脚本] 调度: 任务 `{task}` 执行结束 (result={result})'


START = '通用战斗开始'
WIN = '[通用战斗] 战斗结果: 胜利'
LOSS = '[通用战斗] 战斗结果: 失败'


class TaskProgressTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        logs = patch.object(log_stats, 'LOG_ROOT', self.root)
        logs.start()
        self.addCleanup(logs.stop)
        self.service = ProgressService()
        self.today = date(2026, 12, 30)

    def write(self, messages, offset=0, script='test', mode='w'):
        day = self.today + timedelta(days=offset)
        path = self.root / f'{day}_{script}.txt'
        with path.open(mode, encoding='utf-8') as file:
            for msg in messages:
                file.write(f'{day} 12:34:56.000 | script.py:0010 | INFO | {msg}  \n')
        return path

    def progress(self, *enabled):
        return self.service.build('test', list(enabled), self.today)

    def test_partial_raid_and_duplicate_results(self):
        self.write([begin('RyouToppa'), *([START, WIN, WIN] * 29), START, end('RyouToppa', 'abnormal'),
                    begin('RyouToppa'), *([START, LOSS] * 4), START, '[脚本进程] 调度停止 (result=stopped)',
                    WIN, end('RyouToppa')])
        day = self.progress('RyouToppa', 'BondlingFairyland', 'Pets')['today']
        self.assertEqual(day['totals'], dict(runs=2, battles=35, settled=33))
        self.assertEqual(day['tasks']['RyouToppa']['status'], 'executed')
        self.assertEqual(day['tasks']['BondlingFairyland']['status'], 'unexecuted')
        self.assertTrue(day['tasks']['BondlingFairyland']['combat'])
        self.assertFalse(day['tasks']['Pets']['combat'])

    def test_no_result_does_not_mark_combat_task_complete(self):
        self.write([begin('BondlingFairyland'), end('BondlingFairyland'),
                    begin('Pets'), end('Pets'), begin('WantedQuests'), end('WantedQuests', 'waiting'),
                    begin('RealmRaid'), START, '[通用战斗] 退出时未确认结算', end('RealmRaid'),
                    begin('Hunt'), START, end('Other'), LOSS, end('Hunt')])
        tasks = self.progress()['today']['tasks']
        self.assertEqual({k: v['status'] for k, v in tasks.items()}, {
            'BondlingFairyland': 'executed', 'Pets': 'completed', 'WantedQuests': 'executed',
            'RealmRaid': 'executed', 'Hunt': 'completed'})
        self.assertEqual(tasks['RealmRaid']['settled'], 0)

    def test_week_uses_monday_and_latest_run_with_all_counts(self):
        self.write([begin('Pets'), end('Pets')], -3)
        self.write([begin('RyouToppa'), START, WIN, end('RyouToppa')], -2)
        self.write([begin('Pets'), end('Pets')], -1)
        self.write([begin('RyouToppa'), START, end('RyouToppa', 'interrupted')])
        self.write([begin('Other'), START, WIN], script='not_test')
        result = self.progress('RyouToppa', 'Pets')
        self.assertEqual(result['week']['start'], '2026-12-28')
        self.assertEqual(result['week']['totals'], dict(runs=3, battles=2, settled=1))
        self.assertEqual(result['week']['tasks']['RyouToppa']['status'], 'executed')
        self.assertEqual(result['today']['tasks']['Pets']['status'], 'unexecuted')
        self.assertEqual(result['today']['totals'], dict(runs=1, battles=1, settled=0))
        self.assertNotIn('Other', result['week']['tasks'])

    def test_midnight_carries_battle_but_does_not_duplicate_run(self):
        self.today = date(2027, 1, 4)
        self.write([begin('Orochi'), START], -1)
        self.write([LOSS, START, '[通用战斗] 已确认结算', WIN, end('Orochi')])
        result = self.progress()
        self.assertEqual(result['today'], result['week'])
        self.assertEqual(result['today']['totals'], dict(runs=0, battles=1, settled=2))
        self.assertEqual(result['today']['tasks']['Orochi']['status'], 'completed')

    def test_specific_battles_are_scoped_to_their_own_tasks(self):
        self.write([begin('Duel'), '<<< 斗技匹配中 >>>', '<<< 斗技等待战斗结束 >>>', '战斗结果: False',
                    '<<< 斗技等待战斗结束 >>>', '战斗结果: None', end('Duel'),
                    begin('Chess'), 'Chess matchmaking complete: entered battle',
                    'Chess game ended: result-page rank OCR unavailable [None]', end('Chess'),
                    begin('DemonRetreat'), '[首领退治] 开始战斗流程', '[首领退治] 战斗失败', end('DemonRetreat'),
                    begin('DraftDuel'), 'DraftDuel battle_info detected; finish deployment immediately',
                    'DraftDuel entered/resumed small-game battle; wait window=300s',
                    'DraftDuel 统计结果：win', 'DraftDuel small game ended: 1',
                    'DraftDuel 自动上阵已进入战斗', 'DraftDuel small game ended: 2', end('DraftDuel'),
                    begin('Pets'), '战斗结果: True', '<<< 斗技等待战斗结束 >>>', end('Pets')])
        day = self.progress()['today']
        self.assertEqual(day['totals'], dict(runs=5, battles=6, settled=5))
        self.assertEqual(day['tasks']['Duel']['status'], 'executed')
        self.assertEqual(day['tasks']['DraftDuel']['settled'], 2)
        self.assertEqual(day['tasks']['Pets']['battles'], 0)

    def test_incremental_reads_and_rotation(self):
        path = self.write([begin('Orochi'), START])
        self.assertEqual(self.progress()['today']['tasks']['Orochi']['settled'], 0)
        self.write(['[通用战斗] 已确认结算', START, WIN, end('Orochi')], mode='a')
        first = self.progress()
        self.assertEqual(first['today']['totals'], dict(runs=1, battles=2, settled=2))
        self.assertEqual(first, self.progress())
        self.write([begin('Pets')])
        self.assertNotIn('Orochi', self.progress()['today']['tasks'])
        path.unlink()
        self.assertEqual(self.progress()['week']['totals'], dict(runs=0, battles=0, settled=0))

    def test_partial_line_only_counts_after_newline(self):
        path = self.write([begin('Orochi'), START])
        with path.open('ab') as file:
            file.write(f'{self.today} 12:35:00.000 | script.py:0010 | INFO | {WIN}'.encode())
        self.assertEqual(self.progress()['today']['totals']['settled'], 0)
        with path.open('ab') as file:
            file.write(b'\r\n')
        self.assertEqual(self.progress()['today']['totals']['settled'], 1)

    def test_router_returns_serializable_periods_without_starting_server(self):
        app = FastAPI()
        app.include_router(stats_app)
        self.today = date.today()
        self.write([begin('RealmRaid'), START, LOSS, end('RealmRaid')])
        (self.root / 'test.json').write_text('{}', encoding='utf-8')
        messages = []

        async def receive():
            return {'type': 'http.request', 'body': b''}

        async def send(message):
            messages.append(message)

        scope = dict(type='http', method='GET', path='/stats/test/progress', scheme='http',
                     headers=[], query_string=b'', server=('offline', 80), http_version='1.1')
        with patch('module.server.config_manager.ConfigManager.config_dir', return_value=self.root), \
                patch('module.server.api_logger.log_http_access'):
            asyncio.run(app(scope, receive, send))
        self.assertEqual(messages[0]['status'], 200)
        data = json.loads(messages[1]['body'])
        self.assertEqual(data['script_name'], 'test')
        for period in ('today', 'week'):
            self.assertEqual(data[period]['totals'], dict(runs=1, battles=1, settled=1))
            self.assertEqual(data[period]['tasks']['RealmRaid']['status'], 'completed')

    def test_api_rejects_paths_and_reads_enabled_tasks_without_writing(self):
        with patch('module.server.config_manager.ConfigManager.config_dir', return_value=self.root):
            for name, status in [('../bad', 422), ('missing', 404)]:
                with self.assertRaises(HTTPException) as error:
                    task_progress(name)
                self.assertEqual(error.exception.status_code, status)
            config = self.root / 'test.json'
            data = '{"ryou_toppa":{"scheduler":{"enable":true}},"pets":{"scheduler":{"enable":false}}}'
            config.write_text(data, encoding='utf-8')
            result = task_progress('test')
            self.assertEqual(list(result['today']['tasks']), ['RyouToppa'])
            self.assertEqual(config.read_text(encoding='utf-8'), data)
