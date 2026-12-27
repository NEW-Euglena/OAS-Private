"""小号经验妖怪轮换及首次组队的离线回放。"""
from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

from module.exception import GameStuckError, RequestHumanTakeover, TaskEnd
from tasks.AltAccounts.config import AltAccounts
from tasks.AltAccounts.script_task import ScriptTask as Rotation
from tasks.ExperienceYoukai.config import ExperienceYoukai
from tasks.ExperienceYoukai.script_task import ScriptTask as Experience


class RotationTest(TestCase):
    def setUp(self):
        self.data = AltAccounts.model_validate({
            'alt_accounts_config': {'alt_account_count': 2, 'run_daily_trifles': False,
                                    'run_weekly_trifles': False, 'run_area_boss': False,
                                    'run_courtyard_evening': False, 'run_consignment': False},
            'alt_account_list_1': {'character': '甲', 'svr': '一服'},
            'alt_account_list_2': {'character': '乙', 'svr': '二服'},
        })
        t = self.task = object.__new__(Rotation)
        t.config = Mock(alt_accounts=self.data, experience_youkai=ExperienceYoukai())
        t.device, t._costume_manager = Mock(), Mock()
        t._attach_costume_probe = Mock()
        t._report_subtask_error = Mock()
        t._set_next_run = Mock()
        self.snapshots = []
        t.config.save.side_effect = lambda: self.snapshots.append(t.config.alt_accounts.model_dump(mode='json'))
        login = patch('tasks.AltAccounts.script_task._AltAccountsSwitchAccount')
        self.login = login.start()
        self.addCleanup(login.stop)
        self.login.return_value.switchAccount.return_value = True
        costume = patch.object(Experience, 'check_costume')
        costume.start()
        self.addCleanup(costume.stop)

    def test_old_config_stays_disabled(self):
        self.assertFalse(self.data.alt_accounts_config.run_experience_youkai)
        with self.assertRaises(TaskEnd):
            self.task._run_accounts()
        self.login.assert_not_called()

    def test_setting_in_both_protocols_and_hidden_round_progress(self):
        from module.config.config_model import ConfigModel
        from module.server.i18n import Addition

        model = ConfigModel()
        model.alt_accounts = self.data
        for enhanced in (False, True):
            args = model.script_task('AltAccounts', enhanced=enhanced)
            fields = {row['name']: row for row in args['alt_accounts_config']}
            self.assertFalse(fields['run_experience_youkai']['value'])
            for key in ('experience_youkai_time', 'experience_youkai_rounds'):
                self.assertNotIn(key, str(args))
        labels = Addition.load_additions()['zh-CN']
        self.assertEqual(labels['run_experience_youkai'], '经验妖怪')
        self.assertIn('两场', labels['alt_run_experience_youkai_help'])

    def test_first_round_saved_and_failure_does_not_block_next_account(self):
        t = self.task
        settings = self.data.alt_accounts_config
        settings.run_experience_youkai = True
        settings.login_back_enable, settings.login_back_character = True, '主号'
        original = t.config.experience_youkai.model_dump(mode='json')
        calls = []

        def play(child, completed, on_settled):
            self.assertIsNot(child.config.experience_youkai, t.config.experience_youkai)
            calls.append(completed)
            for n in range(completed + 1, 3):
                on_settled(n)
                if len(calls) == 1:
                    self.assertEqual(self.snapshots[-1]['alt_account_list_1']['experience_youkai_rounds'], 1)
                    raise GameStuckError('第二场组队超时')
            return True

        with patch.object(Experience, 'run_challenges', play):
            with self.assertRaises(GameStuckError):
                t._run_accounts()
            self.assertEqual([call.args[2].character for call in self.login.call_args_list], ['甲', '乙', '主号'])
            t._set_next_run.assert_called_once_with(success=False)
            t.config.alt_accounts = AltAccounts.model_validate(self.snapshots[-1])
            with self.assertRaises(TaskEnd):
                t._run_accounts()
            self.assertEqual(calls, [0, 0, 1])
            self.assertEqual([a.experience_youkai_rounds for a in t.config.alt_accounts.alt_account_list], [2, 2])
            self.assertEqual(t._attach_costume_probe.call_args.args[1], ('main', 'shikigami', 'battle'))
            self.assertEqual(t.config.experience_youkai.model_dump(mode='json'), original)
            t.config.task_delay.assert_not_called()
            self.assertTrue(all(a.last_complete_time.year == 2023 for a in t.config.alt_accounts.alt_account_list))

    def test_yesterday_restarts_and_failed_login_never_credits(self):
        t = self.task
        self.data.alt_accounts_config.run_experience_youkai = True
        for a in self.data.alt_account_list:
            a.experience_youkai_rounds = 2
            a.experience_youkai_time = datetime.now() - timedelta(days=1)
        self.login.return_value.switchAccount.side_effect = [False, True]
        with patch.object(Experience, 'run_challenges', return_value=False) as play:
            with self.assertRaises(TaskEnd):
                t._run_accounts()
            self.assertEqual(play.call_count, 1)
            self.assertEqual(play.call_args.args[0], 0)
            self.assertTrue(all(a.experience_youkai_time.date() < datetime.now().date()
                                for a in self.data.alt_account_list))
            t._set_next_run.assert_called_once_with(success=False)

    def test_takeover_stops_further_switching(self):
        self.data.alt_accounts_config.run_experience_youkai = True
        with patch.object(Experience, 'run_challenges', side_effect=RequestHumanTakeover):
            with self.assertRaises(RequestHumanTakeover):
                self.task._run_accounts()
        self.assertEqual(self.login.call_count, 1)
        self.task._set_next_run.assert_not_called()

    def test_midnight_between_settlements_counts_only_todays_battle(self):
        account = self.data.alt_account_list[0]
        first = datetime(2026, 12, 26, 23, 59)
        second = first + timedelta(minutes=2)

        def play(completed, on_settled):
            on_settled(1)
            on_settled(2)
            return True

        with patch.object(Experience, 'run_challenges', side_effect=play), \
                patch('tasks.AltAccounts.script_task.datetime') as clock:
            clock.now.side_effect = [first, second]
            self.assertFalse(self.task._run_experience_youkai(account, 0))
        self.assertEqual(account.experience_youkai_time, second)
        self.assertEqual(account.experience_youkai_rounds, 1)


class ExperienceTest(TestCase):
    def setUp(self):
        t = self.task = object.__new__(Experience)
        t.config = Mock(experience_youkai=ExperienceYoukai())
        t.device = Mock()
        t.before_run, t.goto_page, t.screenshot = Mock(), Mock(), Mock()
        t.check_zones, t.create_room = Mock(return_value=True), Mock(return_value=True)
        t.ensure_public, t.create_ensure = Mock(return_value=True), Mock(return_value=True)
        t.is_in_room, t.appear = Mock(return_value=True), Mock(return_value=False)
        t.click_fire, t.run_general_battle = Mock(return_value=None), Mock(return_value=True)
        t.finish_task_navigation, t.set_next_run = Mock(), Mock()
        self.saved = []

    def test_standalone_still_schedules_itself(self):
        t = self.task
        with self.assertRaises(TaskEnd):
            t.run()
        self.assertEqual(t.run_general_battle.call_count, 2)
        t.set_next_run.assert_called_once_with(task='ExperienceYoukai', success=True, finish=False)

    def test_resume_last_challenge_without_main_schedule(self):
        t = self.task
        self.assertTrue(t.run_challenges(1, self.saved.append))
        t.check_zones.assert_called_once_with('经验妖怪')
        t.run_general_battle.assert_called_once()
        self.assertEqual(self.saved, [2])
        t.set_next_run.assert_not_called()

    def test_wrong_zone_cannot_create_room(self):
        t = self.task
        t.check_zones.return_value = False
        self.assertFalse(t.run_challenges(0, self.saved.append))
        t.create_room.assert_not_called()
        self.assertFalse(self.saved)

    def test_creation_failures_never_count(self):
        t = self.task
        for stage in ('create_room', 'ensure_public', 'create_ensure', 'click_fire'):
            fn = getattr(t, stage)
            fn.return_value = False
            self.assertFalse(t.run_challenges(0, self.saved.append), stage)
            fn.return_value = True
        self.assertFalse(self.saved)
        t.run_general_battle.assert_not_called()

    def test_no_room_after_timeout_does_not_start_a_battle(self):
        t = self.task
        t.is_in_room.return_value = False
        with patch('tasks.ExperienceYoukai.script_task.Timer') as timer:
            timer.return_value.start.return_value.reached.return_value = True
            self.assertFalse(t.run_challenges(0, self.saved.append))
        t.click_fire.assert_not_called()
        t.run_general_battle.assert_not_called()

    def test_room_wait_timeout_still_allows_solo(self):
        t = self.task
        t.appear.return_value = True
        with patch('tasks.ExperienceYoukai.script_task.Timer') as timer:
            timer.return_value.start.return_value.reached.return_value = True
            self.assertTrue(t.run_challenges(1, self.saved.append))
        t.click_fire.assert_called_once()

    def test_battle_failure_does_not_mark_an_unconfirmed_round(self):
        t = self.task
        t.run_general_battle.side_effect = [True, GameStuckError('战斗超时')]
        with self.assertRaises(GameStuckError):
            t.run_challenges(0, self.saved.append)
        self.assertEqual(self.saved, [1])

    def test_error_closes_enabled_buffs_only(self):
        t = self.task
        t.config.experience_youkai.experience_youkai.buff_exp_50_click = True
        t.open_buff, t.close_buff, t.exp_50, t.exp_100 = Mock(return_value=True), Mock(), Mock(), Mock()
        t.run_general_battle.side_effect = GameStuckError('等待超时')
        with self.assertRaises(GameStuckError):
            t.run_challenges(0, self.saved.append)
        self.assertEqual([call.args for call in t.exp_50.call_args_list], [(), (False,)])
        t.exp_100.assert_not_called()
        t.finish_task_navigation.assert_called_once_with(force_courtyard=True)


class TeamGuideTest(TestCase):
    def setUp(self):
        t = self.task = object.__new__(Experience)
        t.config, t.device = Mock(cooperation_runtime=None), Mock()
        t.click = Mock(return_value=True)
        self.frames = []
        self.visible = ()
        t.appear = lambda rule, **kwargs: rule in self.visible
        screenshot = patch('tasks.base_task.BaseTask.screenshot', side_effect=self.screenshot)
        screenshot.start()
        self.addCleanup(screenshot.stop)

    def screenshot(self):
        self.assertTrue(self.frames)
        self.visible = self.frames.pop(0)
        return self.visible

    def test_real_page_matchers_are_scoped_to_this_task(self):
        import tasks.GameUi.page as pages

        with patch.object(Experience, 'check_costume'):
            t = Experience(self.task.config, self.task.device)
        originals = [p.recognizer for p in (pages.page_team, pages.page_battle_result)]
        t.before_run()
        team = t.navigator.resolve_page(pages.page_team)
        result = t.navigator.resolve_page(pages.page_battle_result)
        t.prepare_appear_cache = Mock()
        visible = {t.I_CREATE_ENSURE}
        t.appear = lambda rule, **kw: rule in visible
        self.assertFalse(t.match_page_once(team))
        t._guide_created = True
        self.assertTrue(t.match_page_once(team))
        t._guide_created = False
        visible.clear()
        visible.update({t.I_FIRST_TEAM_PAGE, t.I_CREATE_ROOM})
        self.assertTrue(t.match_page_once(team))
        visible.clear()
        visible.add(t.I_EXP_WIN)
        self.assertTrue(t.match_page_once(result))
        self.assertIs(pages.page_team.recognizer, originals[0])
        self.assertIs(pages.page_battle_result.recognizer, originals[1])

    def test_first_team_only_creates_one_room(self):
        t = self.task
        t.goto_page = Mock(side_effect=lambda page: t.screenshot())
        t.check_zones, t.create_room = Mock(), Mock()
        t.ensure_public, t.create_ensure = Mock(return_value=True), Mock(return_value=True)
        t.is_in_room = Mock(return_value=True)
        t.click_fire = Mock(return_value=None)
        self.frames = [(t.I_FIRST_TEAM_DIALOG,), (t.I_FIRST_TEAM_PAGE, t.I_FIRST_TEAM_GUIDE),
                       (t.I_FIRST_TEAM_PAGE, t.I_FIRST_TEAM_CREATE_GUIDE), (t.I_CREATE_ENSURE_2,), ()]
        self.assertTrue(t._start_challenge())
        t.check_zones.assert_not_called()
        t.create_room.assert_not_called()
        t.ensure_public.assert_called_once()
        t.create_ensure.assert_called_once()
        self.assertFalse(t._entering_team)
        self.assertFalse(t._guide_created)
        clicks = [call.args[0] for call in t.click.call_args_list]
        self.assertEqual(clicks[0], t.C_FIRST_TEAM_DIALOG_DISMISS)
        self.assertEqual(clicks[1].name, 'first_team_guide_tip')
        self.assertEqual(clicks[2:], [t.C_FIRST_TEAM_CREATE])

    def test_guide_and_dialog_ignored_outside_team(self):
        t = self.task
        self.frames = [(t.I_FIRST_TEAM_DIALOG, t.I_FIRST_TEAM_PAGE, t.I_FIRST_TEAM_CREATE_GUIDE),
                       (t.I_FIRST_TEAM_GUIDE,)]
        t.screenshot()
        t._entering_team = True
        t.screenshot()
        t.click.assert_not_called()

    def test_sticky_guide_cannot_wait_forever(self):
        t = self.task
        t._room_deadline = 20
        self.frames = [(t.I_FIRST_TEAM_DIALOG,)]
        t.goto_page = Mock(side_effect=lambda page: t.screenshot())
        with patch('tasks.ExperienceYoukai.script_task.monotonic', side_effect=[19, 21]):
            with self.assertRaises(GameStuckError):
                t._start_challenge()
        self.assertFalse(t._entering_team)
        t.click.assert_called_once()

    def test_actual_templates_at_expected_screen_locations(self):
        from copy import deepcopy
        import numpy as np

        t = self.task
        for rule in (t.I_FIRST_TEAM_DIALOG, t.I_FIRST_TEAM_GUIDE, t.I_FIRST_TEAM_PAGE,
                     t.I_FIRST_TEAM_CREATE_GUIDE):
            image = np.zeros((720, 1280, 3), dtype=np.uint8)
            self.assertFalse(deepcopy(rule).template_match(image))
            x, y, w, h = rule.roi_front
            image[y:y + h, x:x + w] = rule.image
            self.assertTrue(deepcopy(rule).template_match(image))
