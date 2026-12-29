"""协同选卡及上阵冲突回放，使用本地模型和固定候选。"""
from unittest import TestCase
from unittest.mock import Mock, patch

from tasks.DraftDuel.config import DraftMatchMode
from tasks.DraftDuel.runtime.cooperation import DraftDuelCooperationMixin
from tasks.DraftDuel.strategy import lineup, runtime_policy as policy
from tasks.DraftDuel.strategy.panel_weights import model, template_for


def make_owner(mode=DraftMatchMode.CAPTAIN):
    t = DraftDuelCooperationMixin()
    t.config = Mock()
    t.config.draft_duel.draft_duel_config.match_mode = mode
    t._sync_draft_state = Mock(return_value=True)
    t._save_draft_checkpoint = Mock()
    t.draft_selected, t.draft_peer_picks = (), ()
    return t


class TestDraftConstraints(TestCase):
    def test_secondary_damage_does_not_fill_main_damage_slots(self):
        helpers = ('浮世青行灯', '鲸汐千姬', '鸦天狗', '海坊主', '食发鬼')
        counts = lineup.composition_counts(helpers)
        self.assertEqual(counts['damage'], 0)
        self.assertEqual(counts['weak_damage'], 0)
        self.assertEqual(lineup.composition_counts(helpers, drafting=True)['damage'], 5)
        self.assertTrue(lineup.is_fire_supplier('鲸汐千姬'))
        self.assertIn('sustain', lineup.role_tags(lineup.CATALOG['海坊主']))
        self.assertIn('control', lineup.role_tags(lineup.CATALOG['食发鬼']))
        self.assertIn('缺少输出', lineup.conflicts(helpers, drafting=True))
        self.assertFalse(lineup.conflicts(('不知火', '鸦天狗')))
        self.assertEqual(lineup.composition_counts((*helpers, '莹草', '季'))['damage'], 2)

    def test_rule_lineup_keeps_fire_and_two_primary_attackers(self):
        own = ('卑弥呼', '苍风一目连', '追月神', '烟烟罗', '麓铭大岳丸')
        peer = ('神无月', '玉藻前', '市加美', '食发鬼', '浮世青行灯')
        left, right = policy.plan_duel_lineup(None, own, peer, field_weights={})
        counts = lineup.composition_counts(left + right)
        self.assertGreaterEqual(counts['fire'], 2)
        self.assertGreaterEqual(counts['damage'], 2)

    def test_joint_plan_requires_real_damage_when_available(self):
        own = ('鲸汐千姬', '辉夜姬', '海坊主', '天照')
        peer = ('追月神', '食发鬼', '浮世青行灯')
        with patch.object(policy, '_rows', side_effect=lambda names, _: {n: {'name': n} for n in names}), \
                patch.object(policy, '_score', return_value=0.):
            weights = {'鲸汐千姬': 100, '海坊主': 100, '辉夜姬': 100}
            left, right = policy.plan_duel_lineup(None, own, peer, field_weights=weights)
            self.assertIn('天照', left)
            self.assertEqual(set(right), set(peer))

    def test_explicit_short_aliases_without_short_fuzzy_match(self):
        for raw, target in [('弈', '奕'), ('萤草', '莹草'), ('晨晖惠比寿', '晨辉惠比寿'),
                            ('晴思日和坊', '情思日和坊'), ('渺念萤草', '渺念萤草')]:
            self.assertEqual(lineup.normalize_name(raw), target)
        for raw in ('升', '弈？', '荧草', '樱草'):
            self.assertIsNone(lineup.normalize_name(raw))
        self.assertEqual(lineup.normalize_name('弈', {'弈': None, '奕': None}), '弈')

    def test_all_panel_names_are_reachable(self):
        for row in model()[0]['templates']:
            name = lineup.normalize_name(row['name'])
            self.assertIn(name, lineup.CATALOG)
            self.assertIs(template_for(name, row['key']), row)
        self.assertIsNone(template_for('凤凰火', 'unknown'))

    def test_shiranui_only_penalized_without_partner(self):
        for partner in ('酒吞童子', '心狩鬼女红叶', '食灵', '吸血姬', '久次良', '化鲸'):
            self.assertFalse(lineup.conflicts(('不知火', partner, '雪女')))
        self.assertTrue(lineup.conflicts(('不知火', '雪女', '辉夜姬')))
        self.assertFalse(lineup.conflicts(('不知火',), drafting=True, late=False))

    def test_kaoru_only_conflicts_with_exact_forms(self):
        for name in ('季', '铃彦姬', '百羽凤凰火'):
            self.assertTrue(lineup.conflicts(('薰', name)))
        for name in ('凤凰火', '天火命铃彦姬', '鬼王酒吞童子'):
            self.assertFalse(lineup.conflicts(('薰', name)))
        self.assertTrue(lineup.is_fire_supplier('薰'))
        self.assertFalse(lineup.is_fire_supplier('初音未来'))

    def test_summon_slots_checked_separately(self):
        self.assertTrue(lineup.conflicts(('猫川', '月读')))
        self.assertTrue(lineup.conflicts(('慧明灯', '金鱼姬')))
        self.assertTrue(lineup.conflicts(('丑时之女', '小袖之手')))
        self.assertFalse(lineup.conflicts(('千姬', '缚骨清姬')))
        self.assertFalse(lineup.conflicts(('鲸汐千姬', '千姬')))
        self.assertFalse(lineup.conflicts(('千姬', '千姬')))

    def test_matrix_choice_keeps_partner_and_early_options(self):
        keys = {'不知火': 'a', '食灵': 'b'}
        rows = {n: dict(key=k, draft=v) for (n, k), v in zip(keys.items(), (.11, .09))}
        with patch.object(policy, 'template_for', side_effect=lambda n, k: rows[n]):
            def pick(team):
                return policy.choose_pick(None, keys, team=team, template_keys=keys).name
            self.assertEqual(pick([]), '不知火')
            self.assertEqual(pick(['追月神', '辉夜姬', '黑童子']), '食灵')
            self.assertEqual(pick(['追月神', '辉夜姬', '酒吞童子']), '不知火')

    def test_matrix_late_fire_preference_respects_no_fire_core(self):
        keys = {'追月神': 'a', '天照': 'b'}
        rows = {n: dict(key=k, draft=v) for (n, k), v in zip(keys.items(), (.08, .10))}
        with patch.object(policy, 'template_for', side_effect=lambda n, k: rows[n]):
            def pick(team):
                return policy.choose_pick(None, keys, team=team, template_keys=keys).name
            self.assertEqual(pick(['雪女', '黑童子', '山兔']), '追月神')
            self.assertEqual(pick(['莹草', '化鲸', '山兔']), '天照')

    def test_matrix_field_keeps_locks_and_uses_captain_weights(self):
        own = ('追月神', '辉夜姬', '铃彦姬', '天照')
        mate = ('薰', '雪女', '椒图')
        with patch.object(policy, '_rows', side_effect=lambda names, _: {n: {'name': n} for n in names}), \
                patch.object(policy, '_score', return_value=0.):
            a, b = policy.plan_duel_lineup(make_owner(), own, mate, locked=own[:2])
            self.assertIn('天照', a)
            self.assertNotIn('铃彦姬', a)
            a, b = policy.plan_duel_lineup(make_owner(), own, mate, locked=('铃彦姬',))
            self.assertIn('铃彦姬', a)
            self.assertIn('薰', b)
            a = policy.plan_lineup(make_owner(), ('追月神', '黑童子', '食灵', '山兔'),
                                   locked=('追月神', '黑童子'), field_weights={'山兔': 3.0})
            self.assertIn('山兔', a)

    def test_missing_templates_still_use_local_tiers(self):
        pick = policy.choose_pick(None, ['百羽凤凰火', '凤凰火'], template_keys={'凤凰火': 'bad'})
        self.assertEqual(pick.name, lineup.choose_pick(['百羽凤凰火', '凤凰火']).name)
        self.assertEqual(policy.choose_pick(None, ['薰'], team=['季']).name, '薰')

    def test_full_matrix_prefers_two_damage_dealers_when_scores_are_close(self):
        own = ('追月神', '辉夜姬', '山兔', '天照')
        mate = ('食灵', '椒图', '黑童子')
        with patch.object(policy, '_rows', side_effect=lambda names, _: {n: n for n in names}), \
                patch.object(policy, '_score', side_effect=lambda rows: .03 if '山兔' in rows else 0.), \
                patch.object(lineup, 'role_diversity_score', return_value=0.):
            a, _ = policy.plan_duel_lineup(make_owner(), own, mate, locked=own[:2])
            self.assertIn('天照', a)


class TestJointChoice(TestCase):
    def test_joint_selection_respects_three_choices_and_uses_member_decision(self):
        captain = make_owner()
        captain.draft_selected = ('龙珏', '判官', '申屠子夜')
        captain.draft_peer_picks = ('蝴蝶精', '因幡辉夜姬', '樱花妖')
        a, b = ['荒骷髅', '迦楼罗', '入殓师'], ['荒骷髅', '以津真天', '炼狱茨木童子']
        captain._draft_peer_offer = dict(number=4, picks=list(captain.draft_peer_picks), names=b)
        pick = captain._captain_selection(4, a)
        self.assertIn(pick.name, a)
        member = make_owner(DraftMatchMode.MEMBER)
        member.draft_selected = captain.draft_peer_picks
        member.draft_peer_picks = captain.draft_selected
        member._draft_peer_decision = captain._draft_pick_decision
        other = member._captain_selection(4, b)
        self.assertIn(other.name, b)
        self.assertNotEqual(pick.name, other.name)
        self.assertIsNone(member._captain_selection(4, list(reversed(b))))
        self.assertEqual(captain._captain_selection(4, a).name, pick.name)
        captain._save_draft_checkpoint.assert_called_once()

    def test_double_template_conflict_crosses_account_boundary(self):
        t = make_owner()
        a, b = ['千姬', '辉夜姬', '食灵'], ['猫川', '大天狗', '夜叉']
        values = dict(zip(a + b, (.11, .10, -.1, .30, .01, .02)))
        t._draft_peer_offer = dict(number=1, picks=[], names=b, template_keys={n: n for n in b})
        with patch.object(policy, 'template_for', side_effect=lambda n, k: dict(draft=values[n], key=k)):
            choice = t._captain_selection(1, a, template_keys={n: n for n in a})
        self.assertEqual(choice.name, '辉夜姬')
        self.assertEqual(t._draft_pick_decision['member_pick'], '猫川')

    def test_mandatory_single_visible_option_never_deadlocks(self):
        t = make_owner()
        t._draft_peer_offer = dict(number=1, picks=[], names=[None, '季', None])
        self.assertEqual(t._captain_selection(1, ['季', None, None]).name, '季')
        self.assertEqual(t._draft_pick_decision['member_pick'], '季')

    def test_member_rejects_an_outdated_captain_prefix_or_blank_selection(self):
        member = make_owner(DraftMatchMode.MEMBER)
        member.draft_selected = ('天照',)
        member.draft_peer_picks = ('追月神',)
        hand = ['季', None, '山兔']
        decision = member._draft_peer_decision = dict(
            member_offer=dict(number=2, picks=['天照'], names=hand),
            captain_offer=dict(number=2, picks=['千姬'], names=['食灵', '妖琴师', '雪女']),
            member_pick='季', captain_pick='食灵', score=20)
        self.assertIsNone(member._captain_selection(2, hand))
        decision['captain_offer']['picks'] = ['追月神']
        decision['member_pick'] = None
        self.assertIsNone(member._captain_selection(2, hand))
        decision['member_pick'] = '季'
        member.draft_peer_picks = ('追月神', '食灵')
        self.assertEqual(member._captain_selection(2, hand).name, '季')
        member._sync_draft_state.return_value = False
        self.assertIsNone(member._captain_selection(2, hand))

    def test_duplicate_ocr_slots_still_allow_a_different_pick(self):
        t = make_owner()
        t._draft_peer_offer = dict(number=1, picks=[], names=['季', '季', None],
                                   template_keys={'季': '季'})
        with patch.object(policy, 'template_for', side_effect=lambda n, k: dict(draft=1., key=k)):
            result = t._captain_selection(1, ['季', '季', '山兔'], template_keys={'季': '季', '山兔': '山兔'})
        self.assertEqual(result.name, '山兔')
        self.assertEqual(t._draft_pick_decision['member_pick'], '季')

    def test_member_checks_all_six_cards_not_just_each_side(self):
        t = make_owner(DraftMatchMode.MEMBER)
        t.draft_selected = ('天照', '季', '山兔', '千姬', '鬼切')
        t.draft_peer_picks = ('食灵', '季', '妖琴师', '薰', '鸦天狗')
        t._draft_peer_lineup_plan = dict(member=['天照', '季', '千姬'], captain=['食灵', '季', '薰'])
        self.assertFalse(t._prepare_captain_lineup())
        t._draft_peer_lineup_plan['captain'][1] = '鸦天狗'
        self.assertTrue(t._prepare_captain_lineup())
