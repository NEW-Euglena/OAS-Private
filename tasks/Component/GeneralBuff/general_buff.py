# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import time

import cv2

from tasks.Component.GeneralBuff.assets import GeneralBuffAssets
from module.atom.ocr import RuleOcr
from module.atom.image import RuleImage
from tasks.base_task import BaseTask
from module.logger import logger
from module.base.timer import Timer
from typing import Optional

# 加成面板开/关与滑动的有界等待上限, 需小于设备 60 秒卡死检测阈值
BUFF_SWITCH_TIMEOUT = 30
# 聊天面板收起的最大尝试次数
CHAT_CLOSE_LIMIT = 3


class GeneralBuff(BaseTask, GeneralBuffAssets):

    def open_buff(self) -> bool:
        """
        打开buff的总界面
        :return: 成功打开返回True; 超时未打开返回False, 调用方应跳过本次加成设置
        """
        logger.info('[通用加成] 打开加成界面')
        open_timer = Timer(BUFF_SWITCH_TIMEOUT).start()
        chat_close_left = CHAT_CLOSE_LIMIT
        while 1:
            self.screenshot()
            if self.appear(self.I_CLOUD):
                break
            if open_timer.reached():
                logger.warning('[通用加成] 打开加成界面等待超时, 跳过本次加成设置')
                return False
            if self.appear_then_click(self.I_BUFF_1, interval=2):
                continue
            # 聊天面板展开会盖住庭院左上角的加成入口, 点击右缘三角收起
            if chat_close_left > 0 and self.appear_then_click(self.I_CHAT_CLOSE, interval=1):
                chat_close_left -= 1
                logger.info('[通用加成] 检测到聊天面板, 点击收起')
                continue

        check_image = self.I_AWAKE
        swipe_left = 4
        swipe_timer = Timer(BUFF_SWITCH_TIMEOUT).start()
        while 1:
            self.screenshot()
            if self.appear(check_image):
                break
            if swipe_left <= 0 or swipe_timer.reached():
                logger.warning('[通用加成] 滑动后仍未找到觉醒加成行, 跳过本次加成设置')
                return False
            self.swipe(self.S_BUFF_UP, interval=2)
            swipe_left -= 1
        return True

    def close_buff(self):
        """
        关闭buff的总界面, 但是要确保buff界面已经打开了
        :return:
        """
        logger.info('[通用加成] 关闭加成界面')
        close_timer = Timer(BUFF_SWITCH_TIMEOUT).start()
        while 1:
            self.screenshot()
            if not self.appear(self.I_CLOUD):
                break
            if close_timer.reached():
                logger.warning('[通用加成] 关闭加成界面等待超时, 继续后续流程')
                break
            if self.appear_then_click(self.I_BUFF_1, interval=2):
                continue

    def get_area(self, buff: RuleOcr) -> Optional[tuple[int, int, int, int]]:
        """
        获取要点击的开关buff的区域
        :param cls:
        :param image:
        :param buff:
        :return:  如果没有就返回None
        """
        # 防止邀请框挡住BUFF框架
        if not self.reject_invite():
            return None
        self.screenshot()
        result_list = buff.detect_and_ocr(self.device.image)
        area = None
        for result in result_list:
            if result.ocr_text == buff.keyword:
                area = (buff.roi[0] + result.box[0, 0], buff.roi[1] + result.box[0, 1],
                        result.box[1, 0] - result.box[0,0], result.box[2, 1] - result.box[0,1])
                break
        if area is None:
            return None
        # 开始的x坐标就是文字的右边
        start_x = area[0] + area[2] + 10  # 10是文字和开关之间的间隔
        start_y = area[1] - 10
        width = 80  # 开关的宽度 80够了
        height = 45
        return int(start_x), int(start_y), int(width), int(height)

    def _detect_buff_switch_state(self, area):
        """按开关色块识别开关状态和点击中心，区域不明确时不操作。"""
        image = self.device.image
        if not area or image is None:
            return None, None
        x, y, w, h = area
        left, top = max(0, x), max(0, y)
        right, bottom = min(image.shape[1], x + w), min(image.shape[0], y + h)
        if right <= left or bottom <= top:
            return None, None

        hsv = cv2.cvtColor(image[top:bottom, left:right], cv2.COLOR_RGB2HSV)
        red = (cv2.inRange(hsv, (0, 140, 120), (10, 255, 255)) |
               cv2.inRange(hsv, (165, 140, 120), (179, 255, 255)))
        yellow = cv2.inRange(hsv, (12, 140, 150), (32, 255, 255))
        # 两种颜色同时明显、或只有分散的文字和装饰时，避免点到错误位置。
        candidates = []
        for opened, mask in ((False, red), (True, yellow)):
            _, _, stats, centers = cv2.connectedComponentsWithStats(mask)
            for region, center in zip(stats[1:], centers[1:]):
                if region[cv2.CC_STAT_AREA] >= 150:
                    candidates.append((opened, (left + int(center[0]), top + int(center[1]))))
        return candidates[0] if len(candidates) == 1 else (None, None)

    def _set_buff_switch(self, area, is_open: bool, name: str) -> bool:
        """仅在识别出相反状态时点击，以后续截图确认是否成功。"""
        if not area:
            logger.warning(f'[通用加成] 未找到{name}加成')
            return False
        deadline = time.monotonic() + 10
        next_click = 0
        while time.monotonic() < deadline:
            self.screenshot()
            state, center = self._detect_buff_switch_state(area)
            if state is is_open:
                return True
            now = time.monotonic()
            if center is not None and next_click <= now < deadline:
                self.device.click(*center, control_name=f'加成_{name}')
                next_click = now + 1
        logger.warning(f'[通用加成] {name}加成开关状态未确认，已超时')
        return False

    def gold_50(self, is_open: bool = True) -> bool:
        return self._set_buff_switch(self.get_area(self.O_GOLD_50), is_open, '金币50')

    def gold_100(self, is_open: bool = True) -> bool:
        return self._set_buff_switch(self.get_area(self.O_GOLD_100), is_open, '金币100')

    def _set_exp_buff(self, rule: RuleOcr, is_open: bool, name: str) -> bool:
        for attempt in range(3):
            area = self.get_area(rule)
            if area and self._detect_buff_switch_state(area)[0] is not None:
                return self._set_buff_switch(area, is_open, name)
            if attempt < 2:
                self.device.swipe(p2=(530, 240), p1=(580, 320))
                time.sleep(1)
        logger.warning(f'[通用加成] 未找到{name}加成开关')
        return False

    def exp_50(self, is_open: bool = True) -> bool:
        return self._set_exp_buff(self.O_EXP_50, is_open, '经验50')

    def exp_100(self, is_open: bool = True) -> bool:
        return self._set_exp_buff(self.O_EXP_100, is_open, '经验100')

    def get_area_image(self, target: RuleImage) -> Optional[tuple[int, int, int, int]]:
        """
        获取觉醒加成或者是御魂加成所要点击的区域
        因为实在的图片比ocr快
        :param image:
        :param target:
        :return:
        """
        if not self.reject_invite():
            return None
        self.screenshot()

        if not self.appear(target):
            logger.warning(f'[通用加成] 未找到 {target.name} 加成')
            return None
        start_x = int(target.roi_front[0] + 390)
        start_y = int(target.roi_front[1])
        width = 80
        height = int(target.roi_front[3])
        return start_x, start_y, width, height

    def awake(self, is_open: bool = True) -> bool:
        return self._set_buff_switch(self.get_area_image(self.I_AWAKE), is_open, '觉醒')

    def soul(self, is_open: bool = True) -> bool:
        return self._set_buff_switch(self.get_area_image(self.I_SOUL), is_open, '御魂')

    def reject_invite(self) -> bool:
        from tasks.Component.GeneralInvite.assets import GeneralInviteAssets as gia
        timer = Timer(10).start()
        while 1:
            self.screenshot()
            if not (self.appear(gia.I_I_REJECT_1) or self.appear(gia.I_I_REJECT_2) or self.appear(gia.I_I_REJECT_3)):
                return True
            if timer.reached():
                logger.warning('[通用加成] 邀请弹窗未消失，跳过本次加成设置')
                return False
            if self.appear(gia.I_I_REJECT_3):
                self.click(gia.I_I_REJECT_3, 6)
                continue
            if self.appear(gia.I_I_REJECT_2):
                self.click(gia.I_I_REJECT_2, 6)
                continue
            if self.appear(gia.I_I_REJECT_1):
                self.click(gia.I_I_REJECT_1, 6)
                continue


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('日常2')
    d = Device(c)
    t = GeneralBuff(c, d)

    t.awake(is_open=True)
