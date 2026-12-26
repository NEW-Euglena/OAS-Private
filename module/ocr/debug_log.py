"""实例本地的 OCR 图像和识别结果，按时间和总字节数淘汰。"""
import json
import os
import re
import time
from collections import deque
from datetime import datetime
from io import BytesIO
from pathlib import Path
from threading import Lock

from PIL import Image

from module.logger import logger


_RECORD = re.compile(r'ocr_(\d{19})_\d+\.(png|json)')


class OcrDebugLog:
    def __init__(self, script: str, max_mb: int, days: int, *, enabled: bool, root: Path = Path('log/ocr')):
        if not script or script in ('.', '..') or script.endswith((' ', '.')) or re.search(r'[<>:"/\\|?*\x00-\x1f]', script):
            raise ValueError('OCR 记录目录的实例名无效')
        self.enabled = enabled
        self.folder = root.absolute() / script
        self.limit = max_mb * 1024 * 1024
        self.retention_ns = days * 86400 * 10 ** 9
        self._records = deque()
        self._size = 0
        self._lock = Lock()
        self._last_scan = 0
        self._warned = False
        self.prune()

    def _check_folder(self):
        # 不沿符号链接或 Windows 目录联接写入及清理其他目录。
        if self.folder.resolve() != self.folder:
            raise ValueError('拒绝在重定向目录保存 OCR 记录')

    def _scan(self):
        records = {}
        if self.folder.is_dir():
            for file in self.folder.iterdir():
                match = _RECORD.fullmatch(file.name)
                if match and not file.is_symlink() and file.is_file():
                    records[file.stem] = records.get(file.stem, 0) + file.stat().st_size
        self._records = deque((int(stem.split('_')[1]), stem, size)
                              for stem, size in sorted(records.items()))
        self._size = sum(records.values())
        self._last_scan = time.monotonic()

    def _prune(self, now, incoming=0):
        while self._records:
            created, stem, size = self._records[0]
            if now - created < self.retention_ns and self._size + incoming <= self.limit:
                break
            for suffix in ('.png', '.json'):
                (self.folder / (stem + suffix)).unlink(missing_ok=True)
            self._records.popleft()
            self._size -= size

    def prune(self):
        with self._lock:
            self._check_folder()
            if not self._last_scan or time.monotonic() - self._last_scan >= 300:
                self._scan()
            self._prune(time.time_ns())

    def save(self, image, method, result):
        """保存原始识别结果，写入异常不得影响游戏任务。"""
        if not self.enabled:
            return
        try:
            if method == 'ocr_single_line':
                items = [{'text': result[0], 'score': float(result[1])}]
            else:
                items = [{'text': item['ocr_text'], 'score': float(item['score']), 'box': item['box']}
                         for item in result]
            buffer = BytesIO()
            Image.fromarray(image).save(buffer, format='PNG', compress_level=1)
            png = buffer.getvalue()
            with self._lock:
                now = time.time_ns()
                stem = f'ocr_{now}_{os.getpid()}'
                info = json.dumps({
                    'time': datetime.fromtimestamp(now / 1e9).astimezone().isoformat(timespec='milliseconds'),
                    'method': method, 'image': stem + '.png', 'results': items,
                }, ensure_ascii=False, allow_nan=False, indent=2).encode('utf-8')
                size = len(png) + len(info)
                self._check_folder()
                if size > self.limit:
                    self._prune(now)
                    return
                self.folder.mkdir(parents=True, exist_ok=True)
                self._prune(now, size)
                image_path = self.folder / (stem + '.png')
                text_path = self.folder / (stem + '.json')
                created = []
                try:
                    for path, data in ((image_path, png), (text_path, info)):
                        with path.open('xb') as fp:
                            created.append(path)
                            fp.write(data)
                except OSError:
                    self._last_scan = 0
                    for path in created:
                        path.unlink(missing_ok=True)
                    raise
                self._records.append((now, stem, size))
                self._size += size
        except Exception as exc:
            if not self._warned:
                logger.warning(f'[OCR] 调试记录保存失败，继续识别：{exc}')
                self._warned = True
