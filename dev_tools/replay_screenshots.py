'''按传入顺序离线回放奖励页和探索票数判断，仅记录预期动作。'''
import argparse
from copy import copy
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from module.exception import TaskEnd
from module.image.runtime import ImageRuntime
from module.ocr.ppocr import TextSystem
from tasks.Exploration.base import BaseExploration, pages
from tasks.Exploration.config import ExplorationConfig, Scrolls
from tasks.GameUi import default_pages as ui


@lru_cache(maxsize=1)
def local_model():
    return TextSystem()


def read_image(path):
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != (720, 1280):
        raise ValueError(f'{path.name} 需要可读取的 1280×720 截图')
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


class Replay:
    '''只向现有判断函数提供离线截图和记录方法，没有设备或调度器。'''

    def __init__(self, images):
        self.images = iter(images)
        self.frame = 0
        self.events = []
        self.device = SimpleNamespace()
        self.navigator = SimpleNamespace(unknown_close_history=[])
        self._record_unknown_close_event = self.navigator.unknown_close_history.append

    def record(self, message):
        self.events.append(f'第 {self.frame} 帧 {message}')

    def screenshot(self):
        self.device.image = next(self.images)
        self.frame += 1

    def prepare_appear_cache(self, rules):
        pass

    def appear(self, rule):
        return self.runtime._match_rule_payload(self.device.image, rule.to_service_payload())['matched']

    def click(self, rule, interval):
        self.record(f'点击 {rule.name} {tuple(rule.roi_front)}')
        return True

    def appear_then_click(self, rule, interval):
        return self.appear(rule) and self.click(rule, interval)

    def goto_page(self, page):
        self.record(f'前往 {page.name}')

    def set_next_run(self, task, **kwargs):
        self.record(f'调度 {task}')

    def get_current_page(self):
        for page in (pages.page_exp_entrance, pages.page_exploration, ui.page_reward):
            if page.recognizer.evaluate(self):
                return page
        return None

    def check_tickets(self, page):
        # 在副本上使用进程内 OCR，保留原规则的裁剪、置信度和数字解析。
        self.O_REALM_RAID_NUMBER = copy(BaseExploration.O_REALM_RAID_NUMBER)
        self.O_REALM_RAID_NUMBER1 = copy(BaseExploration.O_REALM_RAID_NUMBER1)
        self.O_REALM_RAID_NUMBER.model = self.O_REALM_RAID_NUMBER1.model = local_model()
        try:
            changed = BaseExploration.activate_realm_raid(
                self, Scrolls(scrolls_enable=True), ExplorationConfig(), page)
        except StopIteration:
            self.record('缺少下一帧，无法复核突破票')
        except TaskEnd:
            return
        else:
            self.record('复核时页面变化' if changed else '不调整排程')

    def run(self):
        self.runtime = ImageRuntime()
        try:
            while True:
                try:
                    self.screenshot()
                except StopIteration:
                    break
                page = self.get_current_page()
                if page != ui.page_reward:
                    self.navigator.unknown_close_history.clear()
                if page is None:
                    self.record('未命中支持的页面')
                elif page == ui.page_reward:
                    self.record('奖励页')
                    if not ui.handle_battle_reward_page(self):
                        self.record('停止尝试关闭详情')
                else:
                    self.record('探索副本入口' if page == pages.page_exp_entrance else '探索地图')
                    self.check_tickets(page)
            return self.events
        finally:
            self.runtime.shutdown()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', type=Path, nargs='+', help='同一段流程的 1280×720 截图，按先后顺序传入')
    args = parser.parse_args()
    print('离线回放，模拟开启绘卷模式，阈值 25。点击区域依次为左、上、宽、高。')
    for event in Replay(map(read_image, args.images)).run():
        print(event)
