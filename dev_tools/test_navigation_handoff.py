"""连续调度只在可重新导航的稳定页面省略回庭院。"""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from tasks.GameUi.navigator import GameUi
from tasks.GameUi.page import page_battle, page_exploration, page_main
from tasks.GameUi.registry import PageRegistry


class NavigationHandoffTests(TestCase):
    def setUp(self):
        t = self.task = GameUi.__new__(GameUi)
        now = datetime.now()
        active = SimpleNamespace(command='Orochi', next_run=now)
        self.next = SimpleNamespace(command='TrueOrochi', next_run=now)
        t.config = SimpleNamespace(model=SimpleNamespace(running_task='Orochi'), task=active,
                                   pending_task=[active, self.next])
        t.goto_page = Mock(return_value=True)
        t.get_current_page = Mock(return_value=page_exploration)
        t._build_path = Mock(return_value=[object()])

    def test_pending_and_navigable_skips_courtyard(self):
        t = self.task
        self.assertIsNotNone(PageRegistry.get(page_exploration.key))
        self.assertTrue(t.finish_task_navigation())
        t.get_current_page.assert_called_once_with(skip_first_screenshot=False)
        t.goto_page.assert_not_called()

    def test_pets_to_delegation_uses_registered_route(self):
        from tasks.GameUi.page import page_pet
        from tasks.GameUi.session import NavigatorSession

        t = self.task
        t.config.task.command = t.config.model.running_task = 'Pets'
        self.next.command = 'Delegation'
        t.get_current_page.return_value = page_pet
        t.navigator = NavigatorSession(task_category='pets')
        t.navigator.bootstrap(PageRegistry.all())
        del t._build_path
        self.assertTrue(t.finish_task_navigation())
        t.goto_page.assert_not_called()

    def test_cleanup_even_if_next_task_pending(self):
        t = self.task
        t.finish_task_navigation(force_courtyard=True)
        t.goto_page.assert_called_once_with(page_main)
        t.get_current_page.assert_not_called()

    def test_no_automatic_handoff_for_special_modes(self):
        t = self.task
        for command in ['Restart', 'SwitchAccount', 'CustomTask', 'GotoMain', 'Unknown']:
            self.next.command = command
            t.finish_task_navigation()
        self.next.command = 'TrueOrochi'
        self.next.next_run = datetime.now() + timedelta(minutes=1)
        t.finish_task_navigation()
        t.config.pending_task.pop()
        t.finish_task_navigation()
        t.config.task = None
        t.finish_task_navigation()
        self.assertEqual(t.goto_page.call_count, 8)
        t.get_current_page.assert_not_called()

    def test_fallback_on_unknown_or_combat(self):
        t = self.task
        for page in (None, page_battle, SimpleNamespace(key='unregistered')):
            t.get_current_page.return_value = page
            t.finish_task_navigation()
        t.get_current_page.return_value = page_exploration
        t._build_path.return_value = None
        t.finish_task_navigation()
        self.assertEqual(t.goto_page.call_count, 4)
