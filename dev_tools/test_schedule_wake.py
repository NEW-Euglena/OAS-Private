"""隔离模拟立即执行、空闲准备与同秒修改。"""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.config.config_watcher import ConfigWatcher
from script import Script


class ScheduleWakeTests(unittest.TestCase):
    def test_file_change_within_second_or_replacement(self):
        watcher = ConfigWatcher()
        with patch('module.config.config_watcher.os.stat') as stat:
            def stamp(ns):
                return SimpleNamespace(st_mtime=ns / 1e9, st_mtime_ns=ns)
            stat.side_effect = [stamp(n) for n in (1100000000, 1100000000, 1800000000, 900000000)]
            watcher.start_watching()
            self.assertFalse(watcher.should_reload())
            self.assertTrue(watcher.should_reload())
            self.assertTrue(watcher.should_reload())

    def test_idle_setup_does_not_replace_watch_baseline(self):
        worker = Script.__new__(Script)
        worker.config = Mock()
        worker.config.should_reload.return_value = True
        with patch('script.time.sleep') as sleep:
            self.assertFalse(worker.wait_until(datetime.now() + timedelta(hours=1)))
        worker.config.start_watching.assert_not_called()
        sleep.assert_not_called()

    def test_wake_after_poll_or_finish_unchanged(self):
        worker = Script.__new__(Script)
        worker.config = Mock()
        worker.config.should_reload.side_effect = [False, True, False]
        with patch('script.time.sleep') as sleep:
            self.assertFalse(worker.wait_until(datetime.now() + timedelta(hours=1)))
            self.assertTrue(worker.wait_until(datetime.now() - timedelta(minutes=1)))
        sleep.assert_called_once_with(5)
