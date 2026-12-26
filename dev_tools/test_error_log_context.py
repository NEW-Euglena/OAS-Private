"""只在临时目录回放错误日志，检查中文边界、完整续读和旧版预览。"""
import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import FastAPI

from module.server import log_service as logs
from module.server.log_router import log_app


class ErrorLogContextTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.error_id = '桌面端_1700000000000'
        self.path = root / self.error_id / 'log.txt'
        self.path.parent.mkdir()
        scope = patch.object(logs, 'ERROR_LOG_ROOT', root)
        scope.start()
        self.addCleanup(scope.stop)
        self.service = logs.LogBrowserService()

    def read(self, limit, **kwargs):
        return self.service.get_error_detail(self.error_id, limit, **kwargs)['log']

    def test_preview_includes_heading_and_last_error(self):
        text = '任务名 BondlingFairyland\r\n' + '鼠标点击\n' * 300 + 'ERROR | GameStuckError: 失败'
        self.path.write_bytes(text.encode())
        data = self.read(256)
        self.assertIn('BondlingFairyland', data['content'])
        self.assertTrue(data['content'].endswith('GameStuckError: 失败'))
        self.assertLessEqual(len(data['content'].encode()), 256)
        self.assertTrue(data['has_tail'])
        self.assertTrue(data['truncated'])
        self.assertIn('省略', data['content'])

    def test_paged_read_preserves_every_character(self):
        text = '═' * 16 + '\r\n── 悬赏 ──\r\n' + '中文🙂 A\r\n' * 32 + 'ERROR 后缀'
        self.path.write_bytes(text.encode())
        for limit in (4, 7, 29, 64, 129):
            offset, parts = 0, []
            while offset is not None:
                page = self.read(limit, log_offset_bytes=offset)
                self.assertEqual(page['offset'], offset)
                parts.append(page['content'])
                self.assertLessEqual(len(parts[-1].encode()), limit)
                if page['next_offset'] is not None:
                    self.assertGreater(page['next_offset'], offset)
                    self.assertEqual(page['next_offset'], offset + len(parts[-1].encode()))
                offset = page['next_offset']
            self.assertEqual(''.join(parts), text)

    def test_long_log_boundary_and_missing_file(self):
        self.assertEqual(self.read(64)['content'], '')
        limit = logs.MAX_ERROR_LOG_LIMIT_BYTES
        self.path.write_bytes(b'x' * (limit - 1) + '点击\nMemoryError'.encode())
        first = self.read(limit, log_offset_bytes=0)
        self.assertEqual(first['next_offset'], limit - 1)
        last = self.read(limit, log_offset_bytes=first['next_offset'])
        self.assertEqual(last['content'], '点击\nMemoryError')
        self.assertIsNone(last['next_offset'])

    def test_invalid_offsets_and_small_limits(self):
        self.path.write_bytes('正常'.encode())
        for offset in (-1, 1, 2, 8):
            with self.assertRaises(logs.LogServiceError):
                self.read(80, log_offset_bytes=offset)
        with self.assertRaises(logs.LogServiceError):
            self.read(2, log_offset_bytes=0)
        self.assertLessEqual(len(self.read(1)['content'].encode()), 1)
        self.assertEqual(self.read(6)['content'], '正常')
        self.assertFalse(self.read(6)['truncated'])

    def test_empty_chunk_and_exact_limit(self):
        self.path.write_bytes(b'')
        self.assertIsNone(self.read(8, log_offset_bytes=0)['next_offset'])
        self.path.write_bytes(b'12345678')
        page = self.read(8, log_offset_bytes=0)
        self.assertEqual(page['content'], '12345678')
        self.assertIsNone(page['next_offset'])
        self.assertFalse(page['truncated'])

    @patch('module.server.api_logger.log_http_access')
    def test_http_preview_and_continuation(self, _access_log):
        """用 ASGI 内存请求核对真实路由和字段序列化，不监听端口。"""
        app = FastAPI()
        app.include_router(log_app)
        text = '标题\n' + '中文🙂' * 28 + '\nGameStuckError'
        self.path.write_bytes(text.encode())

        async def request(query):
            events = []

            async def receive():
                return {'type': 'http.request', 'body': b'', 'more_body': False}

            async def send(event):
                events.append(event)

            await app({
                'type': 'http', 'method': 'GET', 'scheme': 'http', 'http_version': '1.1',
                'path': f'/logs/errors/{self.error_id}', 'query_string': query.encode(),
                'server': ('offline', 80), 'headers': [],
            }, receive, send)
            return events[0]['status'], json.loads(events[-1]['body'])

        status, preview = asyncio.run(request('log_limit_bytes=96'))
        self.assertEqual(status, 200)
        self.assertIsNone(preview['log']['offset'])
        self.assertTrue(preview['log']['has_tail'])
        self.assertIn('GameStuckError', preview['log']['content'])
        offset, parts = 0, []
        while offset is not None:
            status, data = asyncio.run(request(f'log_limit_bytes=96&log_offset_bytes={offset}'))
            self.assertEqual(status, 200)
            self.assertEqual(data['log']['offset'], offset)
            parts.append(data['log']['content'])
            offset = data['log']['next_offset']
        self.assertEqual(''.join(parts), text)
        status, error = asyncio.run(request('log_offset_bytes=1'))
        self.assertEqual(status, 422)
        self.assertEqual(error['detail']['code'], 'LOG_RANGE_INVALID')
