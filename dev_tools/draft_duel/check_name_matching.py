import unittest
from tasks.DraftDuel.strategy import normalize_name, _levenshtein_distance


class NameMatchingTests(unittest.TestCase):
    def test_december_cards_keep_their_own_names_and_scores(self):
        from tasks.DraftDuel.strategy import CATALOG, choose_pick, strength_points

        for name, score in [('洛天依', 35), ('言和', 30), ('百羽凤凰火', 35), ('石长姬', 35),
                            ('咲耶', 30), ('大天狗高天铁羽', 35), ('笼梦祸津神', 35)]:
            with self.subTest(name=name):
                self.assertEqual(normalize_name(name), name)
                self.assertEqual(strength_points(CATALOG[name]), score)
                self.assertEqual(choose_pick([name]).name, name)
        self.assertEqual(normalize_name('大天狗·高天铁羽'), '大天狗高天铁羽')
        self.assertEqual(normalize_name('SP百羽凤凰'), '百羽凤凰火')
        for name in CATALOG:
            self.assertEqual(normalize_name(name), name)

    def test_edit_distance_insertion_deletion_and_substitution(self):
        self.assertEqual(_levenshtein_distance('青行灯', '青灯'), 1)
        self.assertEqual(_levenshtein_distance('青行灯', '青行明灯'), 1)
        self.assertEqual(_levenshtein_distance('青行灯', '青行登'), 1)

    def test_short_names_require_exact_match(self):
        catalog = dict.fromkeys(['季', '椒图', '般若', '青行灯'])
        self.assertEqual(normalize_name('椒图', catalog), '椒图')
        self.assertEqual(normalize_name('季', catalog), '季')
        for text in ['般右', '椒困', '青灯', '季风神']:
            self.assertIsNone(normalize_name(text, catalog), text)

    def test_long_names_use_unique_levenshtein_result(self):
        catalog = dict.fromkeys(['青行灯'])
        self.assertEqual(normalize_name('青行登', catalog), '青行灯')
        self.assertEqual(normalize_name('青行明灯', catalog), '青行灯')
        self.assertIsNone(normalize_name('青行天', dict.fromkeys(['青行灯', '青行海'])))

    def test_middle_dot_is_part_of_the_whole_name(self):
        for text in ['妖刀姬·绯夜猎刃', '妖刀姬绯夜猎刃', '天刀姬·绯夜猎']:
            self.assertEqual(normalize_name(text), '妖刀姬·绯夜猎刃')
        self.assertIsNone(normalize_name('妖刀姬·完全未知后缀'))
