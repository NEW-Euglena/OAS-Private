# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import monotonic, sleep

import random
from datetime import time, datetime, timedelta

from module.logger import logger
from module.exception import TaskEnd, GameStuckError, GamePageUnknownError
from module.base.timer import Timer

from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.Component.SwitchOnmyoji.switch_onmyoji import SwitchOnmyoji
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_duel, page_onmyodo, random_click
from tasks.Duel.config import Duel
from tasks.Duel.assets import DuelAssets
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.GameUi.page import page_main, page_shikigami_records

""" 斗技 """


class ScriptTask(GameUi, GeneralBattle, SwitchSoul, DuelAssets, SwitchOnmyoji):
    # TODO: 斗技适配页面模块

    battle_win_count = 0
    battle_lose_count = 0
    current_score = 0
    pre_battle_win_cnt = battle_win_count
    pre_battle_lose_cnt = battle_lose_count
    is_celeb: bool = False  # 是否是名仕
    conf: Duel = None
    score_reached: bool = False  # 本次运行是否因达到目标分数而退出

    def run(self):
        self.conf = self.config.duel
        current_time = datetime.now().time()
        if not self.conf.duel_celeb_config.practice_test and not (time(12, 00) <= current_time < time(23, 00)):
            self.set_next_run(task='Duel', success=True, finish=False)
            raise TaskEnd('Duel')
        self.score_reached = False
        limit_time = self.conf.duel_config.limit_time
        self.limit_time: timedelta = timedelta(hours=limit_time.hour, minutes=limit_time.minute,
                                               seconds=limit_time.second)
        self.prepare_duel()
        while True:
            self.screenshot()
            self._dismiss_entrance_message()
            self.check_and_get_reward()
            if not self.duel_main():
                self.goto_page(page_duel)
                continue
            if not self.can_start_duel():
                break
            if not self.start_duel():
                break
        logger.info('[斗技] 斗技结束')
        self.finish_task_navigation()
        if self.score_reached and self.conf.duel_config.score_next_week and not self.conf.duel_celeb_config.practice_test:
            self.set_next_run_score_next_week()
        else:
            self.set_next_run(task='Duel', success=True, finish=True)
        raise TaskEnd('Duel')

    def set_next_run_score_next_week(self):
        """达到目标分数后，把下次运行安排到下周配置的星期与时刻（精确时间，不叠加浮动/服务器刷新）"""
        cfg = self.conf.duel_config
        finished_at = datetime.now().replace(microsecond=0)
        # 以「下周的星期一」为锚点，保证无论今天星期几，结果都落在下个自然周
        next_monday = finished_at.date() + timedelta(days=7 - finished_at.weekday())
        target_date = next_monday + timedelta(days=cfg.score_next_week_day.to_index())
        target = datetime.combine(target_date, cfg.score_next_week_time)
        self.set_next_run(task='Duel', server=False, target=target)
        logger.info(f'[斗技] 已达到目标分数, 下次运行安排到 {target}')

    def prepare_duel(self):
        """斗技准备工作(切换御魂or阴阳师...), 最后回到斗技主界面"""
        self.goto_page(page_main)
        self.switch_soul()
        if self.conf.duel_config.switch_enabled:
            self.goto_page(page_onmyodo)
            self.switch_onmyoji(self.conf.duel_config.switch_onmyoji)
        self.goto_page(page_duel)
        self.screenshot()
        self._dismiss_entrance_message()
        self.switch_all_soul()
        self.current_score = self.conf.duel_celeb_config.initial_score

    def _dismiss_entrance_message(self):
        """识别入口附属页，点击后用新截图复核，连续遮挡时停止操作。"""
        for _ in range(3):
            if not self.appear(self.I_DUEL_MAIN_UESLESS_MESSAGE):
                return
            logger.info('[斗技] 关闭入口附属消息页')
            self.click(random_click(ltrb=(True, True, False, True)))
            sleep(0.8)
            self.screenshot()
        if self.appear(self.I_DUEL_MAIN_UESLESS_MESSAGE):
            raise GameStuckError('[斗技] 入口消息页连续三次未消失')

    def can_start_duel(self) -> bool:
        """是否可以运行斗技"""
        # 任务执行时间超过限制时间，退出
        if datetime.now() - self.start_time >= self.limit_time:
            logger.info('[斗技] 斗技已超过限定时间')
            return False
        settings = self.conf.duel_celeb_config
        practice = self.appear(self.I_BATTLE_WITH_TRAIN) or self.appear(self.I_BATTLE_WITH_TRAIN2)
        if practice != settings.practice_test:
            logger.info('[斗技] 当前入口与练习模式设置不符，结束本次任务')
            return False
        score = self.get_and_update_cur_score()
        if self.is_celeb and not settings.celeb_battle:
            logger.info('[斗技] 已进入名仕，未开启名仕战斗')
            self.score_reached = True
            return False
        if self.is_celeb and settings.celeb_star:
            if self.current_celeb_star is None:
                logger.warning('[斗技] 未能识别名仕星数，暂停挑战')
                return False
            self.score_reached = self.current_celeb_star >= settings.celeb_star
            logger.info(f'[斗技] 名仕星数 {self.current_celeb_star}/{settings.celeb_star}')
        else:
            self.score_reached = score >= self.conf.duel_config.target_score
        if self.score_reached:
            logger.info('[斗技] 已达到目标')
            return False
        # 荣誉满了，退出
        if self.conf.duel_config.honor_full_exit and self.check_honor():
            logger.info('[斗技] 荣誉已满')
            return False
        return True

    def start_duel(self):
        """进行一次斗技"""
        logger.hr('[斗技] 斗技战斗', 2)
        if not self.enter_battle():
            return False
        self.current_count += 1
        self.battle_prepare()
        battle_ret = self.wait_battle()
        if battle_ret:
            self.pre_battle_win_cnt = self.battle_win_count
            self.battle_win_count += 1
        else:
            self.pre_battle_lose_cnt = self.battle_lose_count
            self.battle_lose_count += 1
        task_run_time_seconds = timedelta(seconds=int((datetime.now() - self.start_time).total_seconds()))
        logger.info(f'战斗结果: {battle_ret}')
        logger.info(f'战斗次数:{self.current_count} | 胜利:{self.battle_win_count} 失败:{self.battle_lose_count}')
        logger.info(f'战斗时间: {task_run_time_seconds} / {self.limit_time}')
        self.goto_page(page_duel)
        return True

    def _battle_entered(self) -> bool:
        return (self.is_in_battle_prepare() or self.is_battle_end()
                or self.is_in_real_battle(is_screenshot=False))

    def _enter_practice(self) -> bool:
        self.screenshot()
        self._dismiss_entrance_message()
        if not (self.appear_then_click(self.I_BATTLE_WITH_TRAIN, interval=1.2)
                or self.appear_then_click(self.I_BATTLE_WITH_TRAIN2, interval=1.2)):
            logger.info('[斗技] 练习入口已消失，取消练习')
            return False
        sleep(2)
        self.screenshot()
        if self._battle_entered():
            return True
        if self.duel_main() or self.appear(self.I_EXIT_WAITING):
            logger.warning('[斗技] 未进入练习模式选择页')
            return False
        self.click(self.C_SELECT_BAN, interval=1.2)
        self.is_celeb = True
        return True

    def enter_battle(self) -> bool:
        """只有在新画面仍为等待页时才取消，取消后重新确认所在页面。"""
        logger.hr('[斗技] 斗技匹配中')
        practice = self.conf.duel_celeb_config.practice_test
        if practice and not self._enter_practice():
            return False
        timeout = self.conf.duel_config.matchmaking_timeout_seconds
        started = monotonic()
        waiting = None
        while True:
            self.screenshot()
            if self._battle_entered():
                return True
            now = monotonic()
            if now - started > 300 and (waiting is None or now - waiting > timeout + 3):
                raise GameStuckError('斗技匹配超时（>300 s）')
            if self.appear(self.I_DUEL_MAIN_UESLESS_MESSAGE):
                self._dismiss_entrance_message()
                continue
            if self.appear(self.I_EXIT_WAITING):
                if waiting is None:
                    waiting = now
                    self.reset_device('PREPARE_BEFORE_BATTLE')
                if now - waiting < timeout:
                    sleep(0.5)
                    continue
                self.screenshot()
                if self._battle_entered():
                    return True
                if not self.appear(self.I_EXIT_WAITING):
                    waiting = None
                    continue
                self.appear_then_click(self.I_EXIT_WAITING, interval=0)
                sleep(0.5)
                self.screenshot()
                if self._battle_entered():
                    return True
                if not self.appear(self.I_EXIT_WAITING):
                    waiting = None
                    logger.info('[斗技] 已离开匹配等待页，重新确认入口')
                continue
            waiting = None
            if practice:
                # 即使练习期间回到了正式大厅也不能按正式战斗按钮。
                if self.duel_main():
                    return False
                sleep(0.5)
                continue
            if datetime.now() - self.start_time >= self.limit_time and self.duel_main():
                return False
            if self.appear(self.I_BATTLE_WITH_TRAIN) or self.appear(self.I_BATTLE_WITH_TRAIN2):
                return False
            for button in (self.I_D_BATTLE, self.I_D_BATTLE2, self.I_D_BATTLE_PROTECT):
                if self.appear(button):
                    if self.ui_click_until_disappear(button, interval=1.2):
                        self.reset_device('PREPARE_BEFORE_BATTLE')
                    break

    @staticmethod
    def _ban_slots(value: str) -> list[tuple[int, str]]:
        parts = ''.join(value.split()).replace('，', ',').split(',')
        if len(parts) == 1:
            return [(5, parts[0])] if parts[0] else []
        if len(parts) == 2 and parts[0] in ('1', '2', '3', '4', '5') and parts[1]:
            return [(int(parts[0]), parts[1])]
        if len(parts) == 5 and all(parts):
            return list(enumerate(parts, 1))
        logger.warning('[斗技] 禁选核对格式无效，跳过本局核对')
        return []

    @staticmethod
    def _ban_name_matches(expected: str, current: str) -> bool:
        # 编辑距离按较长名称归一化，短名字不能仅因一字相同就判为同一式神。
        if not expected or not current:
            return False
        previous = list(range(len(current) + 1))
        for i, left in enumerate(expected, 1):
            row = [i]
            for j, right in enumerate(current, 1):
                row.append(min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (left != right)))
            previous = row
        similarity = 1 - previous[-1] / max(len(expected), len(current))
        return similarity >= (0.75 if len(expected) <= 2 else 0.65)

    def check_celeb_shikigami_banned(self) -> bool:
        """在选人阶段逐位核对。空读、过场和单帧差异均不足以触发退战。"""
        timeout = Timer(12).start()
        for position, expected in self._ban_slots(self.conf.duel_celeb_config.ban_name):
            button = getattr(self, f'C_DUEL_CLICK_{position}')
            name_rule = getattr(self, f'O_D_NAME_{position}')
            mismatch = None
            for _ in range(3):
                if timeout.reached() or not self.appear(self.I_D_WORD_BATTLE):
                    return False
                self.click(button)
                sleep(0.8)
                self.screenshot()
                if (timeout.reached() or self.is_in_real_battle(False) or self.is_battle_end()
                        or not self.appear(self.I_D_WORD_BATTLE)):
                    return False
                name = ''.join(str(name_rule.ocr(self.device.image) or '').split())
                if not name:
                    mismatch = None
                    continue
                if self._ban_name_matches(expected, name):
                    break
                if mismatch == name:
                    logger.warning(f'[斗技] 第 {position} 手两次识别为 {name}，与 {expected} 不符')
                    return True
                mismatch = name
            else:
                logger.warning(f'[斗技] 第 {position} 手无法稳定识别，跳过该位置')
        return False

    def battle_prepare(self):
        """选式神准备斗技阶段"""
        logger.hr('斗技准备阶段')
        not_in_prepare_cnt, max_retry = 0, 3
        ban_confirmed = checked = False
        ban_attempts = 0
        selection_timer = Timer(30)
        while True:
            if not_in_prepare_cnt >= max_retry:  # max_retry次识别不到任何阶段元素(准备,战斗,结算), 退出
                break
            self.screenshot()
            if self.is_battle_end() or self.is_in_real_battle():  # 战斗已经结束或已经开始战斗
                break
            # 优先认已禁选，避免“禁选”模板与已确认按钮重叠时重复点击。
            if not checked and not ban_confirmed and self.appear(self.I_BAN_ENSURE):
                self.is_celeb = ban_confirmed = True
            if not checked and not ban_confirmed and self.appear(self.I_BAN):
                self.is_celeb = True
                if ban_attempts < 3 and self.appear_then_click(self.I_BAN, interval=1.2):
                    ban_attempts += 1
            if self.is_celeb and not checked:
                if not selection_timer.started():
                    selection_timer.start()
                if self.appear(self.I_D_WORD_BATTLE) and not self.appear(self.I_D_CHECK_BAN):
                    checked = True
                    if self.check_celeb_shikigami_banned():
                        self.duel_exit_battle()
                        return
                    continue
                if not selection_timer.reached():
                    sleep(0.5)
                    continue
                logger.warning('[斗技] 等待选人阶段超时，交回战斗等待流程')
                return

            if not self.is_in_battle_prepare():
                not_in_prepare_cnt += 1
                sleep(random.uniform(1.2, 2.4))
                continue
            not_in_prepare_cnt = 0
            # 点击自动上阵或准备
            if self.appear_then_click(self.I_D_AUTO_ENTRY, interval=1.2) or \
                    self.appear_then_click(self.I_D_PREPARE, interval=1.2):
                self.reset_device('PREPARE_BEFORE_BATTLE')

    def wait_battle(self) -> bool:
        """等待战斗结束, 返回战斗结果, 最后会退出到斗技主界面"""
        logger.hr('斗技等待战斗结束')
        battle_operated = False
        battle_timeout_timer = Timer(270).start()
        ret_timer = Timer(5)
        battle_timeout_cnt, max_timeout_cnt = 0, 3
        ret = None
        while True:
            self.screenshot()
            self.check_and_get_reward()
            if self.appear(self.I_CHECK_DUEL) and self.appear(self.I_D_HELP):  # 斗技主界面
                break
            if self.appear(self.I_D_WIN_SHARE,interval= 1.2): #拔得头筹
                self.click(random_click(ltrb=(True, True, False, True)), interval=1.2)
                continue
            if self.appear_then_click(self.I_UI_BACK_RED, interval=1.2):  # 关闭段位上升页面
                ret_timer.reset()
                continue
            if ret_timer.started() and ret_timer.reached():  # 兜底逻辑, 已经结算了但是还没有到斗技主界面
                self.goto_page(page_duel)
                break
            if self.is_battle_win():
                ret = True
                ret_timer.start()
                self.click(random_click(ltrb=(True, True, False, True)), interval=1.2)
                continue
            if self.is_battle_lose():
                ret = False
                ret_timer.start()
                self.click(random_click(ltrb=(True, True, False, True)), interval=1.2)
                continue
            if not ret_timer.started() and battle_timeout_cnt >= max_timeout_cnt:
                logger.warning('[斗技] 战斗超时（超过15分钟），退出')
                self.duel_exit_battle()
                continue
            if ret is None and not battle_operated:  # 进行战斗前的操作
                # 开战瞬间对手秒退时页面会直接跳到拔得头筹展示页，"自动/手动"字样同时消失；
                # 不能阻塞等待"自动"出现（会在这里零点击空转到卡住检测），改为循环内限频切换，
                # 每轮照常执行上方的展示页/胜负/超时检查
                if self.appear(self.O_BATTLE_AUTO, interval=0.8):
                    self.green_mark(self.conf.duel_config.green_enable, self.conf.duel_config.green_mark)
                    battle_operated = True
                    self.reset_device('BATTLE_STATUS_S')
                else:
                    self.ocr_appear_click(self.O_BATTLE_HAND, interval=0.8)
                continue
            if not ret_timer.started() and battle_timeout_timer.reached_and_reset():
                battle_timeout_cnt += 1
                self.reset_device('BATTLE_STATUS_S')
                logger.warning("战斗时间过长，增加等待时间")
        return ret

    def duel_exit_battle(self):
        """退出战斗(选式神界面或战斗内)，有界循环 + 兜底返回斗技主界面"""
        start_time = datetime.now()
        while 1:
            if datetime.now() - start_time > timedelta(seconds=60):
                # 兜底：长时间退不出战斗（如息屏后截图全黑、退出按钮始终不出现），
                # 零点击空转会拖到卡住检测重启游戏；导航回斗技主界面，
                # goto_page 的点击动作同时起到唤醒屏幕的作用
                logger.warning('[斗技] 退出战斗超时（>60 s），尝试返回斗技主界面')
                try:
                    self.goto_page(page_duel)
                except GamePageUnknownError:
                    logger.error('[斗技] 无法返回斗技主界面')
                    raise GameStuckError('退出战斗超时且无法返回斗技主界面')
                return
            self.screenshot()
            if self.appear(self.I_D_FAIL) or self.appear(self.I_FALSE):
                return
            if self.click_exit_ensure():
                continue
            # 选式神界面退出或战斗内退出
            if self.appear_then_click(self.I_DUEL_EXIT, interval=1) or self.appear_then_click(self.I_EXIT, interval=1):
                continue

    def check_honor(self) -> bool:
        """检查荣誉是否满了"""
        if self.is_celeb:
            return self._both_honors_full()
        if not self.appear(self.I_DUEL_HONOR):
            return False
        roi_x = self.I_DUEL_HONOR.roi_front[0] + self.I_DUEL_HONOR.roi_front[2]
        roi_y = self.I_DUEL_HONOR.roi_front[1]
        roi_w = 110
        roi_h = self.I_DUEL_HONOR.roi_front[3]
        self.O_D_HONOR.roi = [roi_x, roi_y, roi_w, roi_h]
        current, remain, total = self.O_D_HONOR.ocr(self.device.image)
        return total > 0 and current == total and remain == 0

    def _both_honors_full(self) -> bool:
        normal, celeb = self.I_DUEL_NORMAL_HONOR, self.I_DUEL_CELEB_HONOR
        if not self.appear(normal) or not self.appear(celeb):
            return False
        counter = self.O_D_CELEB_HONOR
        original = list(counter.roi)
        x, y, width, height = original
        try:
            for icon, right in ((normal, celeb.roi_front[0]), (celeb, x + width)):
                left = max(x, icon.roi_front[0] + icon.roi_front[2])
                if left >= right or right > x + width:
                    return False
                counter.roi = [left, y, right - left, height]
                current, remain, total = counter.ocr(self.device.image)
                if total <= 0 or current != total or remain != 0:
                    return False
            return True
        finally:
            counter.roi = original

    def get_and_update_cur_score(self, skip_screenshot: bool = True) -> int:
        """
        获取并更新当前斗技分数, 要求处于斗技主界面, 同时更新名仕状态
        :param skip_screenshot: 是否跳过截图
        :return: 当前斗技分数
        """
        self.maybe_screenshot(skip_screenshot)
        score = self.current_score
        self.is_celeb = False
        self.current_celeb_star = None
        text = (self.O_D_CELEB.ocr(self.device.image) or '') if self.conf.duel_celeb_config.celeb_star else ''
        title = '名士' in text or '名仕' in text
        if title or self.appear(self.I_D_CELEB_STAR) or self.appear(self.I_D_CELEB_HONOR):
            self.is_celeb = True
            stars = ''.join(char for char in text if char.isdecimal())
            if title and stars:
                self.current_celeb_star = int(stars)
            if self.battle_win_count - self.pre_battle_win_cnt == 1:
                self.pre_battle_win_cnt = self.battle_win_count
                score += 100
            elif self.battle_lose_count - self.pre_battle_lose_cnt == 1:
                self.pre_battle_lose_cnt = self.battle_lose_count
                score -= 100
        else:
            score, remain, total = self.O_D_SCORE.ocr(self.device.image)
            if score > 10000:
                # 识别错误分数超过一万, 去掉最高位
                logger.warning('识别错误，分数过高')
                score = int(str(score)[1:])
        logger.info(f'当前分数: {score}')
        self.current_score = score
        return self.current_score

    def switch_soul(self):
        """从式神录界面切换御魂"""
        if self.conf.switch_soul.enable:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(self.conf.switch_soul.switch_group_team)
        if self.conf.switch_soul.enable_switch_by_name:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul_by_name(self.conf.switch_soul.group_name, self.conf.switch_soul.team_name)

    def duel_main(self, screenshot=False) -> bool:
        """判断是否在斗技主界面"""
        if screenshot:
            self.screenshot()
        return self.appear(self.I_D_HELP) or self.appear(self.I_CHECK_DUEL) or \
            self.appear(self.I_D_CELEB_STAR) or self.appear(self.I_D_CELEB_HONOR)

    def switch_all_soul(self):
        """在斗技式神备选界面一键切换所有御魂"""
        if not self.conf.duel_config.switch_all_soul:
            return
        click_count = 0  # 计数
        while 1:
            self.screenshot()
            self._dismiss_entrance_message()
            if click_count >= 3:
                break
            if self.appear(self.I_WHITE_DOG):
                self.click(random_click(ltrb=(True, False, False, False)), interval=1.5)
                continue
            if self.appear_then_click(self.I_D_TEAM, interval=1):
                continue
            if self.click_ui_confirm(interval=0.6):
                continue
            if self.appear_then_click(self.I_D_TEAM_SWTICH, interval=1):
                click_count += 1
                continue
        logger.info('御魂切换完成')
        self.ui_click(self.I_UI_BACK_YELLOW, self.I_D_TEAM)

    def check_and_get_reward(self):
        """检查并收获奖励"""
        if self.appear(self.I_REWARD) or self.appear(self.I_UI_REWARD):
            if self.click(random_click(ltrb=(True, True, False, True)), interval=0.6):
                logger.info('获得奖励')

    def is_in_battle_prepare(self, skip_screenshot=True) -> bool:
        """是否在战斗准备界面"""
        self.maybe_screenshot(skip_screenshot)
        return self.appear(self.I_D_PREPARE) or \
            self.appear(self.I_D_AUTO_ENTRY) or \
            self.appear(self.I_BAN) or \
            self.appear(self.I_D_WORD_BATTLE) or \
            self.appear(self.I_D_CHECK_BAN)

    def is_battle_win(self) -> bool:
        return self.appear(self.I_WIN) or self.appear(self.I_D_VICTORY)

    def is_battle_lose(self) -> bool:
        return self.appear(self.I_FALSE) or self.appear(self.I_D_FAIL)

    def is_battle_end(self) -> bool:
        return self.is_battle_win() or self.is_battle_lose() or \
            self.appear(self.I_REWARD) or self.appear(self.I_UI_REWARD)

    def reset_device(self, status: str):
        self.device.click_record_clear()
        self.device.stuck_record_clear()
        self.device.stuck_record_add(status)


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas3')
    d = Device(c)
    t = ScriptTask(c, d)

    t.run()

