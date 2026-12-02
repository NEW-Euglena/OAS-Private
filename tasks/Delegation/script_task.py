# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import sleep
from datetime import time, datetime, timedelta

from module.logger import logger
from module.exception import TaskEnd
from module.base.timer import Timer

from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_delegation
from tasks.Delegation.config import DelegationConfig
from tasks.Delegation.assets import DelegationAssets


class ScriptTask(GameUi, DelegationAssets):

    def run(self):
        self.goto_page(page_delegation)
        retry = self.check_reward()
        if not self.appear(self.I_REWARDS_MIN):
            self.set_next_run(task='Delegation', success=False, finish=True, server=False)
            raise TaskEnd
        con: DelegationConfig = self.config.delegation.delegation_config
        for enabled, name in ((con.miyoshino_painting, '画'), (con.bird_feather, '鸟羽'),
                              (con.find_earring, '寻找耳环'), (con.cat_boss, '猫老大'),
                              (con.miyoshino, '接送'), (con.strange_trace, '痕迹')):
            if enabled:
                retry = self.delegate_one(name) or retry

        self.set_next_run(task='Delegation', success=not retry, finish=True, server=not retry)
        raise TaskEnd

    def delegate_one(self, name: str) -> bool:
        """尝试派发指定任务，遇到已进行中的委派时返回 True 以安排复查。"""
        def ui_click(click, stop):
            # 选式神：目标没出现最多等 10 秒，页面已变时不再空转
            if not self.ui_click_until_appear_or_timeout(click, stop, interval=1.5, timeout=10):
                logger.warning('式神委派: 选择式神超时，跳过该位置')
        logger.hr('式神委派一', 2)
        self.O_D_NAME.keyword = name
        self.screenshot()
        if not self.ocr_appear(self.O_D_NAME):
            logger.warning(f'式神委派: 未找到 {name}')
            return False
        enter_timer = Timer(15).start()
        while 1:
            self.screenshot()
            if self.appear(self.I_D_START):
                break
            if enter_timer.reached():
                logger.warning(f'式神委派: {name} 进入超时')
                return False
            # 弹出的勾玉确认框优先取消，既保护勾玉也避免它挡住后续点击
            if self.appear_then_click(self.I_UI_CANCEL, interval=1):
                continue
            # 如果出现’召回‘ ’返回‘ 说明这个是现在委派中
            # 需要退出
            if self.appear(self.I_D_BACK):
                logger.warning(f'式神委派: {name} 已在委派中')
                back_timer = Timer(6).start()
                while 1:
                    self.screenshot()
                    if not self.appear(self.I_D_BACK):
                        break
                    if back_timer.reached():
                        logger.warning('式神委派: 退出委派详情超时')
                        break
                    # 返回按钮被取消弹窗挡住时先关弹窗
                    if self.appear_then_click(self.I_UI_CANCEL, interval=1):
                        continue
                    if self.appear_then_click(self.I_D_BACK, interval=1.2):
                        continue
                self.wait_until_appear(self.I_REWARDS_MIN, wait_time=3)
                return True
            if self.appear_then_click(self.I_D_SKIP, interval=0.8):
                continue
            if self.appear_then_click(self.I_D_CONFIRM, interval=0.8):
                continue
            # 点委派任务名：防抖 3 秒，避免跨页过渡时误触右上角"完成(30勾玉)"
            if self.ocr_appear_click(self.O_D_NAME, interval=3):
                continue
        # 进入委派  fefe e  fe
        logger.info(f'进入式神委派: {name}')
        ui_click(self.C_D_1, self.I_D_SELECT_1)
        ui_click(self.C_D_2, self.I_D_SELECT_2)
        ui_click(self.C_D_3, self.I_D_SELECT_3)
        ui_click(self.C_D_4, self.I_D_SELECT_4)
        # 委派开始
        logger.info(f'式神委派: {name} 开始')
        start_timer = Timer(10).start()
        while 1:
            self.screenshot()
            if not self.appear(self.I_D_START):
                break
            if start_timer.reached():
                logger.warning(f'式神委派: {name} 开始超时')
                break
            if self.click(self.C_D_5, interval=0.8):
                continue
            if self.appear_then_click(self.I_D_START, interval=1.8):
                continue
        # ui_click(self.C_D_5, self.I_D_SELECT_5)
        # self.ui_click_until_disappear(self.I_D_START)
        return False

    def check_reward(self) -> bool:
        """逐条处理完成的委派，返回是否需要按失败间隔复查。"""
        check_timer = Timer(3).start()
        reward_timer = Timer(15).start()
        skipped_rows = []
        row = None
        opened = received = retry = False
        clicks = {}
        while True:
            self.screenshot()
            in_progress = self.appear(self.I_D_BACK)
            if not in_progress and self.appear(self.I_REWARDS_MIN):
                if row is not None:
                    if not opened and not check_timer.reached():
                        continue
                    if received:
                        # 领奖后列表可能重排，重新检查当前可见的条目。
                        skipped_rows.clear()
                    else:
                        skipped_rows.append(row)
                        retry = True
                    row = None
                    check_timer.reset()

                results = self.O_D_DONE.detect_and_ocr(self.device.image, logDisplay=False)
                rows = sorted(int(result.box[0][1]) for result in results if result.ocr_text.strip() == '完成')
                row = next((y for y in rows if all(abs(y - skipped) > 12 for skipped in skipped_rows)), None)
                if row is not None:
                    x, y, width, height = self.C_D_DONE.roi_front
                    # 首条「完成」文字距识别区顶部约 8 像素，其它条目沿用同一列点击区。
                    self.device.click_record_clear()
                    self.device.click(x=x + width // 2, y=y + height // 2 + row - 8,
                                      control_name=self.C_D_DONE.name)
                    opened = received = False
                    clicks.clear()
                    check_timer.reset()
                    reward_timer.reset()
                elif check_timer.reached():
                    return retry
                continue

            if check_timer.reached() or reward_timer.reached():
                logger.warning('式神委派: 领奖界面未恢复，下轮复查')
                return True
            opened = True
            if in_progress:
                if not retry:
                    logger.info('式神委派: 当前详情仍在进行，返回检查其它条目')
                retry = True
                actions = (self.I_UI_CANCEL, self.I_D_BACK)
            else:
                actions = (self.I_UI_CANCEL, self.I_REWARDS_GET, self.I_REWARDS_FALSE, self.I_REWARDS_DONE,
                           self.I_CHAT_1, self.I_CHAT_2, self.I_REWARDS_CHAT)
            for action in actions:
                limit = 8 if action is self.I_REWARDS_CHAT else 4
                if clicks.get(action.name, 0) < limit and self.appear_then_click(action, interval=1):
                    clicks[action.name] = clicks.get(action.name, 0) + 1
                    received = received or action in (self.I_REWARDS_GET, self.I_REWARDS_FALSE)
                    check_timer.reset()
                    break

if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device
    from memory_profiler import profile
    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)

    # t.delegate_one('弥助的画')
    t.run()




