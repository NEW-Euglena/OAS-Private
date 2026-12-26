"""隔离临时目录和模拟 RPC，验证 OCR 调试记录与低配恢复。"""
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image
from pydantic import ValidationError

from module.config.config_model import ConfigModel
from module.ocr import rpc
from module.ocr.debug_log import OcrDebugLog
from tasks.GlobalGame.config import OcrDebug


class OcrDebugTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.image = np.zeros((10, 20, 3), dtype=np.uint8)
        self.image[:, :, 0] = 255
        settings = patch.multiple(rpc, _OCR_DEBUG_SETTINGS=None, _OCR_DEBUG_LOG=None, _OCR_LOW_SPEC_MODE=False)
        settings.start()
        self.addCleanup(settings.stop)

    def test_visible_options_defaults_and_limits(self):
        model = ConfigModel()
        rows = model.script_task('GlobalGame', enhanced=True)['ocr_debug']
        self.assertEqual({r['name']: r['value'] for r in rows},
                         {'save_ocr_log': False, 'ocr_log_max_mb': 100, 'ocr_log_days': 7})
        self.assertEqual([r['minimum'] for r in rows[1:]], [1, 1])
        with self.assertRaises(ValidationError):
            OcrDebug(ocr_log_days=0)
        with self.assertRaises(ValidationError):
            OcrDebug(ocr_log_max_mb=-1)
        options = model.script_task('WantedQuests', enhanced=True)['wanted_quests_config']
        source = next(row for row in options if row['name'] == 'wanted_soul_source')
        self.assertEqual(len(source['enumEnum']), 4)
        self.assertEqual(source['value'], '悬赏独立配置')

    def test_default_no_files_and_opt_in_records_each_request(self):
        network = Mock()
        network.ocr_single_line.return_value = ('文字', 0.875)
        network.detect_and_ocr.return_value = [{'box': [[0, 0], [1, 1]], 'ocr_text': '二', 'score': 0.9}]
        rpc.set_ocr_low_spec_mode(True)
        with patch.object(rpc.zerorpc, 'Client', return_value=network), patch.object(
                rpc, 'OcrDebugLog', side_effect=lambda *args, **kw: OcrDebugLog(*args, root=self.root, **kw)):
            settings = OcrDebug()
            rpc.configure_ocr_debug('测试', settings)
            proxy = rpc.ModelProxy('localhost:1')
            for _ in range(2):
                self.assertEqual(proxy.detect_and_ocr(self.image)[0].ocr_text, '二')
            network.detect_and_ocr.assert_called_once()
            self.assertEqual(list(self.root.iterdir()), [])
            settings.save_ocr_log = True
            rpc.configure_ocr_debug('测试', settings)
            proxy.detect_and_ocr(self.image, vertical=True)
            for _ in range(2):
                self.assertEqual(proxy.ocr_single_line(self.image), ('文字', 0.875))
            settings.save_ocr_log = False
            rpc.configure_ocr_debug('测试', settings)
            proxy.ocr_single_line(self.image)

        logs = sorted((self.root / '测试').glob('*.json'))
        self.assertEqual(len(logs), 3)
        for file in logs:
            info = json.loads(file.read_text(encoding='utf8'))
            self.assertTrue(info['time'])
            self.assertEqual(info['image'], file.with_suffix('.png').name)
            with Image.open(file.with_suffix('.png')) as png:
                np.testing.assert_array_equal(np.asarray(png), self.image)
        self.assertEqual(info['results'], [{'text': '文字', 'score': 0.875}])
        first = json.loads(logs[0].read_text(encoding='utf8'))
        self.assertEqual(first['results'][0]['score'], 0.9)
        self.assertEqual(first['results'][0]['text'], '二')

    def test_expiration_and_capacity_prune_only_own_pairs(self):
        log = OcrDebugLog('甲', 1, 7, enabled=True, root=self.root)
        other = OcrDebugLog('乙', 1, 7, enabled=True, root=self.root)
        now = time.time_ns()
        with patch('module.ocr.debug_log.time.time_ns', return_value=now - 8 * 86400 * 10**9):
            for target in (log, other):
                target.save(self.image, 'ocr_single_line', ('旧', 1.0))
        untouched = log.folder / '我的记录.png'
        untouched.write_bytes(b'keep')
        log = OcrDebugLog('甲', 1, 7, enabled=False, root=self.root)
        log.save(self.image, 'ocr_single_line', ('关闭后不再记录', 1.0))
        self.assertEqual(list(log.folder.iterdir()), [untouched])
        log = OcrDebugLog('甲', 1, 7, enabled=True, root=self.root)
        self.assertEqual(len(list(other.folder.iterdir())), 2)
        # 两张噪点图应分别小于一 MiB，但合并超过限额。
        rng = np.random.default_rng(0)
        noise = rng.integers(0, 256, (480, 480, 3), dtype=np.uint8)
        for i in range(2):
            log.save(noise, 'ocr_single_line', (str(i), 1.0))
        log.save(rng.integers(0, 256, (800, 800, 3), dtype=np.uint8), 'ocr_single_line', ('过大', 1.0))
        logs = list(log.folder.glob('ocr_*.json'))
        self.assertEqual(len(logs), 1)
        self.assertEqual(json.loads(logs[0].read_text(encoding='utf8'))['results'][0]['text'], '1')
        self.assertEqual(list(log.folder.glob('ocr_*.png')), [logs[0].with_suffix('.png')])
        self.assertLessEqual(sum(p.stat().st_size for p in log.folder.glob('ocr_*')), log.limit)
        self.assertEqual(untouched.read_bytes(), b'keep')

    def test_unsafe_names_and_disk_failure_leave_ocr_usable(self):
        for name in ('..', '../a', 'a/b', 'a\\b', 'C:tmp', ''):
            with self.assertRaises(ValueError):
                OcrDebugLog(name, 10, 1, enabled=True, root=self.root)
        rpc._OCR_DEBUG_LOG = OcrDebugLog('乙', 10, 1, enabled=True, root=self.root)
        network = Mock()
        network.ocr_single_line.return_value = ('继续', 0.9)
        with patch.object(rpc.zerorpc, 'Client', return_value=network), patch.object(
                Path, 'open', side_effect=PermissionError('拒绝写入')):
            result = rpc.ModelProxy('localhost:1').ocr_single_line(self.image)
        self.assertEqual(result, ('继续', 0.9))

    def test_reconnect_only_on_low_spec_timeout_and_once(self):
        for low_spec, error, count in ((False, rpc.zerorpc.TimeoutExpired(10), 1),
                                       (True, ValueError('输入错误'), 1),
                                       (True, rpc.zerorpc.TimeoutExpired(30), 2)):
            rpc.set_ocr_low_spec_mode(low_spec)
            first, second = Mock(), Mock()
            first.ocr_single_line.side_effect = second.ocr_single_line.side_effect = error
            with patch.object(rpc.zerorpc, 'Client', side_effect=[first, second]) as create:
                proxy = rpc.ModelProxy('localhost:1')
                with self.assertRaises(type(error)):
                    proxy.ocr_single_line(self.image)
                self.assertEqual(create.call_count, count)
                self.assertEqual(first.close.call_count, count - 1)
                self.assertEqual(second.ocr_single_line.call_count, count - 1)

    def test_retry_preserves_batch_parameters_and_result_type(self):
        rpc.set_ocr_low_spec_mode(True)
        first, second = Mock(), Mock()
        first.detect_and_ocr.side_effect = rpc.zerorpc.TimeoutExpired(30)
        second.detect_and_ocr.return_value = [{'box': [[0, 0]], 'ocr_text': '正常', 'score': 0.75}]
        with patch.object(rpc.zerorpc, 'Client', side_effect=[first, second]):
            proxy = rpc.ModelProxy('localhost:1')
            for _ in range(2):
                result = proxy.detect_and_ocr(self.image, 0.4, 1.2, 0.8, True)
                self.assertEqual(result[0].ocr_text, '正常')
            self.assertEqual(first.detect_and_ocr.call_args, second.detect_and_ocr.call_args)
            second.detect_and_ocr.assert_called_once()
            first.close.assert_called_once()
