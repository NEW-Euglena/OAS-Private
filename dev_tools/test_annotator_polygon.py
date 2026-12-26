"""截图标注工具的多边形离线回归，仅操作临时任务目录。"""
import ast
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from module.server.annotator_rule_schema import get_rule_types, default_rule

# 导入全局管理器时不要启动会话清理线程。
with patch('threading.Thread.start'):
    from module.server import tool


class PolygonTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        path = root / 'tasks' / 'Example'
        path.mkdir(parents=True)
        paths = patch.multiple(tool, PROJECT_ROOT=root, TASKS_ROOT=root / 'tasks')
        paths.start()
        self.addCleanup(paths.stop)
        self.file = path / 'scatter.json'
        self.asset = path / 'assets.py'
        self.manager = tool.AnnotatorManager.__new__(tool.AnnotatorManager)
        self.manager._get_session = Mock()
        self.rule = dict(default_rule('scatter'), itemName='safe_zone',
                         polygon=[[22, 50], [180, 50], [126, 80], [180, 150], [22, 150]],
                         description='标注测试\n第二行', functional=True)

    def save(self, *rules):
        return self.manager.save_rules_and_generate('offline', 'Example', 'scatter.json', 'scatter', list(rules))

    def test_round_trip_generation_and_edit(self):
        self.assertIn('scatter', get_rule_types())
        report = self.save(self.rule)
        self.assertEqual(report['generate_status'], 'success', report)
        data = self.manager.load_rule_file('Example', 'scatter.json')
        self.assertTrue(data['rule_type_locked'])
        self.assertEqual(data['rule_type'], 'scatter')
        rule, = data['rules']
        self.assertEqual(rule['roiFront'], '22,50,159,101')
        self.assertEqual(rule['roiBack'], rule['roiFront'])
        self.assertEqual(rule['polygon'], self.rule['polygon'])
        self.assertTrue(rule['functional'])
        self.assertEqual(rule['focusCount'], 8)
        rule['polygon'][0] = [20, 50]
        rule['focusCount'] = 4
        self.assertEqual(self.save(rule)['generate_status'], 'success')
        parsed = ast.parse(self.asset.read_text(encoding='utf8'))
        cls = next(node for node in parsed.body if isinstance(node, ast.ClassDef))
        assignment, = cls.body
        self.assertEqual(assignment.targets[0].id, 'C_SAFE_ZONE')
        self.assertEqual(assignment.value.func.id, 'RuleScatter')
        args = {pair.arg: ast.literal_eval(pair.value) for pair in assignment.value.keywords}
        self.assertEqual(args['polygon'][0], (20, 50))
        self.assertEqual(args['focus_count'], 4)
        self.assertTrue(args['functional'])
        self.assertEqual(args['roi_front'], (20, 50, 161, 101))
        self.assertEqual(args['roi_back'], args['roi_front'])

    def test_corrupt_polygon_cannot_replace_good_file(self):
        self.save(self.rule)
        saved = self.file.read_bytes(), self.asset.read_bytes()
        for points in (None, [], [[1, 1], [1, 2]], [[1, 1], [2, 3], [1, 1]],
                       [[0, 0], [2, 2], [5, 5]], [[0, 0], [20, 10], [20, 0], [0, 10]],
                       [[1, 1], [2, 2], [2, 2], [1, 4]], [[0, 0], [1, 1], [1]],
                       [[0, 0], [1, 1], [float('nan'), 1]], [[0, 0], [1, 1], [False, 1]],
                       [[-2, 1], [2, 4], [3, 5]], [[1, 1], [3, 4], [2, 7], [3, 4], [5, 8]]):
            with self.subTest(points=points), self.assertRaises(tool.AnnotatorError) as exc:
                self.save(dict(self.rule, polygon=points))
            self.assertEqual(exc.exception.code, 'invalid_polygon')
            self.assertEqual((self.file.read_bytes(), self.asset.read_bytes()), saved)

    def test_invalid_metadata_and_duplicate_symbol(self):
        for values in ({'focusCount': 0}, {'focusCount': 2.5}, {'focusCount': True},
                       {'itemName': ''}, {'itemName': 'a-b'}, {'functional': 'false'}):
            with self.subTest(values=values), self.assertRaises(tool.AnnotatorError):
                self.save(dict(self.rule, **values))
        with self.assertRaises(tool.AnnotatorError):
            self.save(self.rule, dict(self.rule, itemName='SAFE_ZONE'))
        self.assertFalse(self.file.exists())

    def test_legacy_click_and_empty_file(self):
        rule = default_rule('click')
        self.assertEqual(self.manager._detect_rule_type([rule]), 'click')
        self.assertEqual(self.manager._detect_rule_type([]), 'unknown')
        self.manager.save_rules_and_generate('offline', 'Example', 'click.json', 'click', [rule])
        self.assertEqual(json.loads((self.file.parent / 'click.json').read_text(encoding='utf8')), [rule])
        self.assertEqual(self.save(self.rule)['generate_status'], 'success')
        source = self.asset.read_text(encoding='utf8')
        self.assertIn(' = RuleClick(', source)
        self.assertIn(' = RuleScatter(', source)
