"""验证神赐弹窗的实际落点与标注文件保持一致。"""
import json
import unittest
from pathlib import Path

from tasks.SoulsTidy.assets import SoulsTidyAssets


class GiftRegionTests(unittest.TestCase):
    def test_only_gift_uses_right_background(self):
        rules = json.loads(Path('tasks/SoulsTidy/simple/click.json').read_text(encoding='utf-8-sig'))
        gift = next(row for row in rules if row['itemName'] == 'st_god_prsent')
        target = SoulsTidyAssets.C_ST_GOD_PRSENT
        for key, roi in (('roiFront', target.roi_front), ('roiBack', target.roi_back)):
            self.assertEqual(tuple(map(int, gift[key].split(','))), tuple(roi))
            self.assertEqual(tuple(roi), (926, 165, 100, 54))
        for _ in range(20):
            x, y = target.coord()
            self.assertTrue(926 <= x < 1026 and 165 <= y < 219)
        self.assertEqual(tuple(SoulsTidyAssets.C_ST_SOUL_OFFERING_REWARD.roi_front),
                         (717, 165, 100, 48))
