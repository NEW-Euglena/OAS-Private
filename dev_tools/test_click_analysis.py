"""离线验证操作图表所用的任务边界、筛选以及随机点击来源。"""
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from module.server import analysis_router as router


def entry(time, text, src='script'):
    return f'2026-01-02 {time}.000 | {src}.py:0123 | INFO | {text}'


class ClickAnalysisTests(unittest.TestCase):
    def test_filtered_and_all_click_counts(self):
        rows = [
            entry('03:59:57', '[脚本] 调度: 开始任务 `Duel`'),
            entry('03:59:58', '任务 `Duel` 仍在执行'),
            entry('03:59:59', '点击 (123, 45) @ SAFE_RANDOM_CLICK', 'control'),
            entry('04:00:00', 'Click (11, 22) @ READY', 'control'),
            entry('04:00:01', '滑动 (1, 2) -> (4, 5)', 'control'),
            entry('04:00:02', '点击 (2, 1) @ random_click'),
            entry('04:00:03', '[脚本] 调度: 任务 `Duel` 执行结束 (result=abnormal)'),
            entry('04:00:04', 'Start task `Orochi`'),
            entry('04:00:05', '[脚本进程] 调度停止 (result=stopped)', 'script_process'),
            entry('04:00:06', 'Click (20, 20) @ EMPTY', 'control'),
            entry('04:00:07', '[脚本] 调度: 开始任务 `Raid`'),
            entry('04:00:08', '[脚本] 调度: 任务 `Raid` 执行结束 (result=waiting)'),
        ]
        with TemporaryDirectory() as tmp, patch.object(router, 'LOG_ROOT', Path(tmp)):
            (Path(tmp) / '2026-01-02_demo.txt').write_text('\n'.join(rows), encoding='utf8')
            day = date(2026, 1, 2)
            all_ops = router.AnalysisDayResponse(**router.build_analysis('demo', day))
            self.assertEqual((all_ops.total_click_count, all_ops.total_swipe_count), (3, 1))
            self.assertEqual(all_ops.operations[-1].task, '')
            self.assertEqual([r.failed for r in all_ops.runs], [False, False, True])
            self.assertEqual([r.duration_seconds for r in all_ops.runs], [1, 1, 6])
            duel = router.AnalysisDayResponse(**router.build_analysis('demo', day, 'Duel'))
            self.assertEqual([op.name for op in duel.operations[:2]], ['SAFE_RANDOM_CLICK', 'READY'])
            self.assertEqual(duel.total_click_count, 2)
            self.assertEqual(duel.runs[0].swipe_count, 1)
