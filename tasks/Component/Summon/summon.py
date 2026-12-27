# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import random
import re
import time

from tasks.Component.Summon.assets import SummonAssets
from tasks.base_task import BaseTask
from module.logger import logger
from module.exception import GameStuckError


class Summon(BaseTask, SummonAssets):

    def summon(self):
        """
        召唤, 就是随机画一个， 划线
        :return:
        """
        random_swipe = random.randint(0, 3)
        target_swipe = None
        match random_swipe:
            case 0: target_swipe = self.S_RANDOM_SWIPE_1
            case 1: target_swipe = self.S_RANDOM_SWIPE_2
            case 2: target_swipe = self.S_RANDOM_SWIPE_3
            case 3: target_swipe = self.S_RANDOM_SWIPE_4
            case _: target_swipe = self.S_RANDOM_SWIPE_1
        return self.swipe(target_swipe, interval=0.5)

    def summon_mystery_pattern(self):
        """
        每月神秘图案
        :return:
        """
        # 目前只测试了7月的，其他月份的我是根据截图描的，可能需要调整
        # 一月
        jan = [(400, 119), (406, 525), (862, 123), (864, 521), (402, 121)]
        # 二月、八月
        febAndAug = [(450, 105), (453, 525)]
        # 三月、九月
        marAndSep = [(390, 304), (886, 302)]
        # 四月、十月
        aprAndOct = [(402, 526), (862, 125)]
        # 五月、十一月
        mayAndNov = [(414, 207), (648, 550), (870, 209)]
        # 六月、十二月
        junAndDec = [(413, 138), (850, 133), (856, 226), (415, 239), (416, 140), (531, 136), (535, 590), (791, 586),
                     (760, 131)]
        # 七月
        jul = [(418, 124), (421, 504), (853, 511), (855, 128)]
        # 月份字典
        month_dict = {
            1: jan,
            2: febAndAug,
            3: marAndSep,
            4: aprAndOct,
            5: mayAndNov,
            6: junAndDec,
            7: jul,
            8: febAndAug,
            9: marAndSep,
            10: aprAndOct,
            11: mayAndNov,
            12: junAndDec
        }
        # 获取当前月份
        current_month = time.localtime().tm_mon
        current_pattern = month_dict.get(current_month, None)
        if current_pattern is None:
            logger.warning(f'不支持的月份: {current_month}')
            return
        if self.device.is_desktop:
            from module.device.method.minitouch import smooth_path
            points = smooth_path(current_pattern)
            self.device.handle_control_check('summon_mystery_pattern')
            self.device.press_and_drag_window_message(
                points[0], [(point, 0.01) for point in points[1:]], 0.05, 0.05)
        else:
            self.device.draw_adb(current_pattern)
        return True

    def summon_one(self, draw_mystery_pattern=False) -> bool:
        """提交一次普通召唤，结果页由每日任务统一收尾。"""
        return self._draw_one(self.I_BLUE_TICKET, self.O_ONE_TICKET, self.I_ONE_TICKET, draw_mystery_pattern)

    def _draw_one(self, ticket, counter, single, draw_mystery_pattern=False) -> bool:
        """普通和今忆召唤共用单抽流程。发出手势后不再读余票或重画。"""
        if not self.wait_until_appear(ticket, wait_time=8):
            return False
        count = counter.ocr(self.device.image)
        match = re.fullmatch(r'\s*[xX×]?\s*(\d+)\s*', count or '')
        if not match or int(match[1]) <= 0:
            logger.warning(f'[召唤] 无可用票或票数未识别，跳过本次召唤：{count!r}')
            return False
        if not self.ui_click_until_appear_or_timeout(ticket, single, interval=1, timeout=8):
            return False
        for _ in range(3):
            time.sleep(0.5)
            self.screenshot()
            if self.appear(self.I_UI_CANCEL):
                self.click(self.I_UI_CANCEL, interval=0.8)
                continue
            if self.appear(single):
                return self.summon_mystery_pattern() if draw_mystery_pattern else self.summon()
        return False

    def _click_summon_continue(self) -> bool:
        """限定结果页完整文案，避免子串匹配到“继续召唤”。"""
        rule = self.O_SM_CONTINUE
        results = rule.detect_and_ocr(self.device.image)
        if len(results) != 1 or ''.join(results[0].ocr_text.split()) not in ('继续', '点击继续', '点击屏幕继续'):
            return False
        x, y = results[0].box[0]
        right, bottom = results[0].box[2]
        if not (0 <= x < right <= rule.roi[2] and 0 <= y < bottom <= rule.roi[3]):
            return False
        rule.area = (int(x + rule.roi[0]), int(y + rule.roi[1]), int(right - x), int(bottom - y))
        return self.click(rule, interval=1)

    def back_summon_main(self, confirm=None, single=None):
        """只关闭结果、返回召唤主界面，不再进入抽卡。"""
        deadline = time.monotonic() + 45
        result_closed = False
        while time.monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_BLUE_TICKET):
                return
            if confirm is not None:
                button = next((rule for rule in (confirm, self.I_SM_CONFIRM_2) if self.appear(rule)), None)
                if button is not None:
                    if self.click(button, interval=1):
                        result_closed = True
                    continue
                if self.appear(single):
                    # 出结果前等待动画，关闭结果后若又回到画符页则只点返回。
                    if not result_closed:
                        time.sleep(0.3)
                        continue
                elif self._click_summon_continue():
                    result_closed = True
                    continue
            if self.appear_then_click(self.I_UI_BACK_BLUE, interval=1):
                continue
            if self.appear_then_click(self.I_UI_BACK_YELLOW, interval=1):
                continue
            time.sleep(0.3)
        raise GameStuckError('[召唤] 结果页未能返回召唤主界面')
