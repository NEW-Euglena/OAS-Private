"""商店切页未确认时，任何商品都不能进入购买流程。"""
import unittest
from unittest.mock import MagicMock

from tasks.RichMan.mall.charisma import Charisma
from tasks.RichMan.mall.friendship_points import FriendshipPoints
from tasks.RichMan.mall.honor import Honor
from tasks.RichMan.mall.medal import Medal


class MallEntryTests(unittest.TestCase):
    def test_tab_must_be_confirmed(self):
        for cls, tab, purchase in (
            (Charisma, 'charisma', 'buy_mall_more'),
            (FriendshipPoints, 'friendship', 'buy_mall_one'),
            (Honor, 'honor', '_honor_mystery_amulet'),
            (Medal, 'medal', 'buy_mall_one'),
        ):
            for entered in (False, True):
                with self.subTest(tab=tab, entered=entered):
                    task = MagicMock()
                    task.appear.return_value = True
                    getattr(task, '_enter_' + tab).return_value = entered
                    getattr(cls, 'execute_' + tab)(task, MagicMock(enable=True))
                    self.assertEqual(getattr(task, purchase).called, entered)
                    if not entered:
                        self.assertEqual(len(task.method_calls), 1)
