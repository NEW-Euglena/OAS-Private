"""校验工作台新旧参数协议、任务链草稿和多选配置。"""
import asyncio
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder

from module.config.config_model import ConfigModel
from module.server import script_router as api
from tasks.CustomTask.config import TASK_TYPES


class SettingsEditorTests(TestCase):
    def setUp(self):
        self.model = ConfigModel()
        cache = patch.object(api.mm, 'config_cache', return_value=SimpleNamespace(model=self.model))
        cache.start()
        self.addCleanup(cache.stop)
        save = patch.object(ConfigModel, 'save')
        self.save = save.start()
        self.addCleanup(save.stop)

    def test_private_chain_http_body_and_access_log(self):
        app = FastAPI()
        app.include_router(api.script_app)

        async def send_request(method, path, payload=None, query=b''):
            body = json.dumps(payload).encode() if payload else b''
            received = []
            scope = {'type': 'http', 'method': method, 'path': path, 'query_string': query,
                     'scheme': 'http', 'headers': [(b'content-type', b'application/json')]}
            async def receive():
                return {'type': 'http.request', 'body': body}
            async def send(message):
                received.append(message)
            await app(scope, receive, send)
            self.assertEqual(received[0]['status'], 200)
            return json.loads(received[-1]['body'])

        entry = {'id': 'x', 'type': 'AccountSwitch', 'settings': {'account': {'account': 'test-private-value'}}}
        with patch('module.server.api_logger.log_http_access') as logs:
            self.assertTrue(asyncio.run(send_request('PUT', '/demo/CustomTask/list', {'entries': [entry]})))
            data = asyncio.run(send_request('GET', '/demo/CustomTask/args', query=b'enhanced=true'))
            self.assertEqual(data['task_list'][0]['value']['entries'][0]['settings']['account']['account'],
                             'test-private-value')
            self.assertEqual(logs.call_count, 2)
            self.assertNotIn('test-private-value', str(logs.call_args_list))
            self.assertTrue(asyncio.run(send_request('PUT', '/demo/Orochi/orochi_config/custom_days/value',
                                                    query=b'types=multi_enum&value=%5B%222%22%2C%225%22%5D')))
            self.assertEqual(self.model.orochi.orochi_config.custom_days, '2,5')

    def test_legacy_controls_unchanged(self):
        self.model.custom_task.add('Exploration')
        result = self.model.script_task('CustomTask')
        self.assertEqual(result['task_list'][0]['name'], 'add_task')
        self.assertIn('exploration_config', result)
        self.assertNotIn('settings_layout_config', self.model.script_task('MetaDemon'))
        self.assertNotIn('ui_task_list', result['task_list'][0])

    def test_chain_preview_and_single_save(self):
        group = self.model.custom_task
        data = self.model.script_task('CustomTask', enhanced=True)
        self.assertEqual(set(data), {'scheduler', 'task_list'})
        field = data['task_list'][0]
        self.assertEqual(field['type'], 'task_list')
        self.assertIn('ui_task_list', field)
        self.assertEqual(len(field['value']['choices']), len(TASK_TYPES))
        entries = []
        for kind in TASK_TYPES:
            change = api.TaskListChange(action='add', type=kind, preview=True, entries=entries)
            data = asyncio.run(api.change_task_list('demo', 'CustomTask', change))
            entries = jsonable_encoder(data['entries'])
            child = asyncio.run(api.preview_custom_task_entry('demo', entries[-1]))
            self.assertNotIn('scheduler', child)
            self.assertTrue(child)
            json.dumps(jsonable_encoder(child))
            if kind == 'AccountSwitch':
                self.assertNotIn('last_complete_time', [row['name'] for row in child['account']])
        ids = [e['id'] for e in reversed(entries)]
        ordered = api.TaskListChange(action='reorder', preview=True, ids=ids, entries=entries)
        data = asyncio.run(api.change_task_list('demo', 'CustomTask', ordered))
        remove = api.TaskListChange(action='remove', preview=True, id=ids[1], entries=data['entries'])
        data = asyncio.run(api.change_task_list('demo', 'CustomTask', remove))
        self.assertFalse(group.entries)
        self.save.assert_not_called()
        self.assertTrue(asyncio.run(api.save_custom_task_list('demo', data)))
        self.save.assert_called_once()
        self.assertEqual([e.id for e in group.entries], [x for x in ids if x != ids[1]])

    def test_bad_chain_does_not_mutate(self):
        group = self.model.custom_task
        group.add('Exploration')
        entry = group.list_payload()['entries'][0]
        for entries in ([entry, entry], [{'id': 'x', 'type': 'bad'}], [{'type': 'MetaDemon', 'settings': {
                'meta_demon_config': {'mode': ['鬼王战斗', '鬼王协助']}}}]):
            self.assertFalse(asyncio.run(api.save_custom_task_list('demo', {'entries': entries})))
        self.save.assert_not_called()
        self.assertEqual([e.id for e in group.entries], [entry['id']])

    def test_layout_and_exclusion_round_trip(self):
        for name in ('MetaDemon', 'MetaDemonTicket', 'ActivityShikigami'):
            result = self.model.script_task(name, enhanced=True)
            switch = result['settings_layout_config'][0]
            self.assertEqual(switch['ui_layout']['version'], 1)
            self.assertTrue(switch['ui_layout']['sections'])
            self.assertFalse(switch.get('ui_hidden', False))
        args = ('MetaDemon', 'meta_demon_config', 'mode')
        mode = self.model.script_task(args[0], enhanced=True)[args[1]][0]
        self.assertEqual(mode['type'], 'multi_enum')
        self.assertTrue(mode['ui_exclusive_groups'])
        self.assertFalse(self.model.script_set_arg(*args, ['鬼王战斗', '鬼王协助']))
        self.assertTrue(self.model.script_set_arg(*args, ['鬼王协助']))
        self.assertEqual(self.model.script_task(args[0])[args[1]][0]['value'], '鬼王协助')

    def test_weekday_multiselect_preserves_string_storage(self):
        args = ('Orochi', 'orochi_config', 'custom_days')
        def field(enhanced):
            return next(row for row in self.model.script_task(args[0], enhanced=enhanced)[args[1]]
                        if row['name'] == args[2])
        self.assertEqual(field(False)['type'], 'string')
        self.assertEqual(field(True)['type'], 'multi_enum')
        self.assertTrue(self.model.script_set_arg(*args, ['7', '2', '7']))
        self.assertEqual(field(False)['value'], '2,7')
        self.assertEqual(field(True)['value'], ['2', '7'])
        self.assertFalse(self.model.script_set_arg(*args, ['8']))

    def test_numeric_bounds_and_internal_fields(self):
        fields = self.model.script_task('Duel', enhanced=True)['duel_config']
        limit = next(f for f in fields if f['name'] == 'matchmaking_timeout_seconds')
        self.assertEqual((limit['minimum'], limit['maximum']), (10, 300))
        self.assertNotIn('ui_hidden', json.dumps(self.model.script_task('AltAccounts', enhanced=True)))
