'''用仓库模板和合成票数跑真实图像匹配及 OCR，不依赖用户截图。'''
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

from dev_tools.replay_screenshots import Replay, read_image, ui
from tasks.Exploration.assets import ExplorationAssets


def frame(*rules):
    image = np.zeros((720, 1280, 3), np.uint8)
    for rule in rules:
        x, y, w, h = rule.roi_front
        image[y:y + h, x:x + w] = rule.image
    return image


def ticket(value, entrance=False):
    if entrance:
        image = frame(ExplorationAssets.I_E_EXPLORATION_CLICK)
        x = 937
    else:
        image = frame(ui.GameUiAssets.I_CHECK_EXPLORATION)
        x = 740
    cv2.putText(image, value, (x, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    return image


class ScreenshotReplayTests(unittest.TestCase):
    def test_reward_popup_closes_in_order_then_stops(self):
        assets = ui.GeneralBattleAssets
        image = frame(assets.I_REWARD, assets.I_END_FIX_1)
        with TemporaryDirectory() as directory:
            path = Path(directory) / '奖励详情.png'
            cv2.imencode('.png', cv2.cvtColor(image, cv2.COLOR_RGB2BGR))[1].tofile(path)
            events = Replay(read_image(path) for _ in range(4)).run()
        self.assertEqual(events[1::2], [
            '第 1 帧 点击 reward_detail_close (930, 530, 147, 81)',
            '第 2 帧 点击 reward_detail_close (110, 452, 126, 149)',
            '第 3 帧 点击 reward_detail_close (560, 688, 160, 16)',
            '第 4 帧 停止尝试关闭详情',
        ])

    def test_unknown_image_never_clicks(self):
        self.assertEqual(Replay([frame()]).run(), ['第 1 帧 未命中支持的页面'])

    def test_tickets_out_of_range_or_below_threshold(self):
        events = Replay([ticket('124/30'), ticket('24/30')]).run()
        self.assertEqual(events, ['第 1 帧 探索地图', '第 1 帧 不调整排程',
                                  '第 2 帧 探索地图', '第 2 帧 不调整排程'])

    def test_missing_or_unstable_confirmation(self):
        self.assertIn('缺少下一帧', Replay([ticket('25/30')]).run()[-1])
        self.assertEqual(Replay([ticket('25/30'), ticket('24/30')]).run(),
                         ['第 1 帧 探索地图', '第 2 帧 不调整排程'])
        self.assertEqual(Replay([ticket('25/30'), frame()]).run()[-1], '第 2 帧 复核时页面变化')

    def test_confirmation_on_entrance(self):
        events = Replay([ticket('25/30', True), ticket('25/30', True)]).run()
        self.assertEqual(events[-3:], ['第 2 帧 调度 Exploration', '第 2 帧 调度 RealmRaid',
                                       '第 2 帧 调度 MemoryScrolls'])
