# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import time
from time import sleep

from enum import Enum
from cached_property import cached_property
from datetime import datetime, timedelta

from module.logger import logger
from module.exception import GameStuckError, TaskEnd
from module.base.timer import Timer

from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.DemonEncounter.config import BossType, DemonEncounter, convert_to_general_battle_config
from tasks.DemonEncounter.page import page_rwt
from tasks.GameUi.default_pages import page_main, settlement_random_click
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_shikigami_records
from tasks.DemonEncounter.assets import DemonEncounterAssets
from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.DemonEncounter.data.answer import Answer


class LanternClass(Enum):
    BATTLE = 0  # 打怪  --> 无法判断因为怪的图片不一样，用排除法
    BOX = 1  # 开宝箱
    MAIL = 2  # 邮件答题
    REALM = 3  # 打结界
    EMPTY = 4  # 空
    MYSTERY = 5  # 神秘任务
    BOSS = 6  # 大鬼王


class ScriptTask(GameUi, GeneralBattle, DemonEncounterAssets, SwitchSoul):
    conf: DemonEncounter = None

    def run(self):
        self.conf = self.config.demon_encounter
        if not self.check_time():
            logger.warning('[逢魔] 当前时间不在活动时间内')
            raise TaskEnd('DemonEncounter')
        # 切换御魂
        soul_config = self.config.demon_encounter.demon_soul_config
        best_soul_config = self.config.demon_encounter.best_demon_soul_config
        if soul_config.enable or best_soul_config.enable:
            self.goto_page(page_shikigami_records)
            self.checkout_soul()
        self.goto_page(page_rwt)
        # 进图先读顶部「今日挑战次数」，确认已用完再跳过灯笼与首领流程
        if not self._check_challenge_count():
            self.finish_task_navigation()
            self.set_next_run(task='DemonEncounter', success=False, finish=True, server=True)
            raise TaskEnd('DemonEncounter')
        self.execute_lantern()
        self.execute_boss()
        self.finish_task_navigation()
        self.set_next_run(task='DemonEncounter', success=True, finish=False)
        raise TaskEnd('DemonEncounter')

    def checkout_soul(self):
        """
        切换御魂
        """
        select_best_demon = getattr(self.conf.best_demon_boss_config, f'{self.boss_type}_select', False)
        if select_best_demon:
            group, team = getattr(self.conf.best_demon_soul_config, self.boss_type).split(",")
        else:
            group, team = getattr(self.conf.demon_soul_config, self.boss_type).split(",")
        if group and team:
            self.run_switch_soul_by_name(group, team)
            return
        logger.error(f'[逢魔] 未知的御魂切换配置: group[{group}], team[{team}]')

    def _check_challenge_count(self) -> bool:
        """
        读地图顶部的「今日挑战次数」，连续三帧确认无剩余次数才返回 False。
        """
        zero_reads = 0
        for attempt in range(3):
            if attempt:
                sleep(1)
            self.screenshot()
            current, _used, total = self.O_DE_CHALLENGE_COUNT.ocr(self.device.image)
            if total > 0:
                logger.info(f'[逢魔] 今日首领挑战次数: {current}/{total}')
                if current > 0:
                    return True
                zero_reads += 1
        if zero_reads == 3:
            logger.info('[逢魔] 连续三帧确认首领挑战次数为 0，结束任务')
            return False
        logger.warning('[逢魔] 未能连续三帧确认挑战次数为 0，继续尝试挑战')
        return True

    def execute_boss(self):
        """
        打boss
        :return:
        """
        logger.hr('开始首领战斗', 1)

        def find_boss():
            search_button = self.I_DE_BOSS_BEST if self.best_demon_enable else self.I_DE_BOSS
            boss_name = '极首领' if self.best_demon_enable else '普通首领'

            # OCR 已确认仍有挑战次数, 搜不到多半是上一场战斗未结束或地图状态卡住。
            # 每轮搜索前若中央有未购买的宝箱展示, 先点左下角定位(小指针)把它挪开;
            # 一轮(2次搜索)没找到则重进逢魔之时清状态, 最多 3 轮。
            for reenter_round in range(1, 4):
                self.screenshot()
                if self.appear(self.I_DE_BOX_CENTER):
                    logger.info(f'[逢魔] 地图中央有宝箱展示，点击定位复位视角 (第 {reenter_round}/3 轮)')
                    self.appear_then_click(self.I_DE_LOCATION, interval=2)
                    time.sleep(1)

                for search_attempt in range(1, 3):
                    self.device.click_record_clear()
                    self.screenshot()
                    if self.appear(self.I_BOSS_FIRE) or self.appear(self.I_BEST_BOSS_FIRE):
                        return True
                    # 点击宝箱误弹 50 勾玉购买界面时, 点寻找按钮点掉(事后补救)
                    if self.appear(self.I_JADE_50):
                        logger.warning('[逢魔] 出现 50 勾玉购买弹窗，点击寻找按钮关闭')
                        self.ui_click_until_smt_disappear(self.I_DE_FIND, self.I_JADE_50, interval=1)
                        continue
                    if not self.appear_then_click(search_button, interval=2):
                        logger.warning(f'[逢魔] 未找到{boss_name}搜寻按钮，本轮作废')
                        break
                    logger.info(f'[逢魔] 正在寻找{boss_name}，第 {search_attempt}/2 次 (第 {reenter_round}/3 轮)')
                    time.sleep(1)

                    # 每轮点击地图中央红色集结区域至多两次，每次等待集结挑战标志 5 秒
                    for center_attempt in range(1, 3):
                        self.click(self.C_DM_BOSS_CLICK, interval=2)
                        deadline = time.monotonic() + 5
                        while time.monotonic() < deadline:
                            self.screenshot()
                            if self.appear(self.I_BOSS_FIRE) or self.appear(self.I_BEST_BOSS_FIRE):
                                logger.info(f'[逢魔] 第 {center_attempt}/2 次点击集结区域后首领集结标志出现')
                                return True
                            time.sleep(0.2)
                        logger.warning(f'[逢魔] 第 {center_attempt}/2 次点击集结区域后未出现集结标志')

                # 本轮失败，返回逢魔地图，重新点击逢魔入口进行下一轮搜寻
                self.screenshot()
                if self.appear(self.I_UI_BACK_RED):
                    self.appear_then_click(self.I_UI_BACK_RED, interval=2)
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        self.screenshot()
                        if self.appear(search_button):
                            break
                        time.sleep(0.2)

            logger.warning('[逢魔] 三轮搜寻后仍未找到首领')
            self.set_next_run(task='DemonEncounter', success=False, finish=True, server=False)
            raise TaskEnd('DemonEncounter')

        def enter_boss():
            logger.info('[逢魔] 正在尝试进入首领战斗...')
            # 点击集结挑战
            boss_fire_count = 0  # 三次没点到就意味着今天已经挑战过了
            ocr_people_item = self.O_DE_BEST_BOSS_PEOPLE if self.best_demon_enable else self.O_DE_BOSS_PEOPLE
            while 1:
                self.screenshot()

                if self.appear(self.I_BOSS_FIRE) or self.appear(self.I_BEST_BOSS_FIRE):
                    current, remain, total = ocr_people_item.ocr(self.device.image)
                    if total == 300 and current >= 290:
                        logger.info('[逢魔] 首领战斗人数已满')
                        if not self.appear(self.I_UI_BACK_RED):
                            logger.warning('[逢魔] 首领战斗人数已满但未找到红色返回按钮')
                            continue
                        self.ui_click_until_disappear(self.I_UI_BACK_RED)
                        # 退出重新选一个没人慢的boss
                        logger.info('[逢魔] 退出并重新选择首领')
                        return False

                logger.info('[逢魔] 首领战斗人数未满')

                if self.appear(self.I_BOSS_CONFIRM):
                    self.ui_click(self.I_BOSS_NO_SELECT, self.I_BOSS_SELECTED)
                    self.ui_click(self.I_BOSS_CONFIRM, self.I_BOSS_GATHER)
                    break
                if self.appear(self.I_BOSS_GATHER):
                    break
                if boss_fire_count >= 3:
                    logger.warning('[逢魔] 今日首领战斗已完成')
                    self.set_next_run(task='DemonEncounter', success=False, finish=True, server=True)
                    self.ui_click_until_disappear(self.I_UI_BACK_RED)
                    raise TaskEnd('DemonEncounter')

                if (self.appear_then_click(self.I_BOSS_FIRE, interval=3)
                        or self.appear_then_click(self.I_BEST_BOSS_FIRE, interval=3)):
                    boss_fire_count += 1
                    continue
            return True

        # 活动期间(截止 9 月 26 日)首领每日可挑战两次：第一次必定挑战,
        # 第二次挑战前回到地图读取顶部「今日挑战次数」, 总数为 2 且有剩余才继续;
        # 活动结束后总数恢复为 1, 或识别失败时, 均保持原来的单次挑战行为
        for challenge in range(1, 3):
            logger.hr(f'首领挑战 第 {challenge} 次', 2)
            if challenge > 1:
                self.screenshot()
                current, remain, total = self.O_DE_CHALLENGE_COUNT.ocr(self.device.image)
                if total != 2 or remain < 1:
                    logger.info(f'[逢魔] 今日首领挑战次数 ({current}/{total}), 不进行额外挑战')
                    break
                logger.info(f'[逢魔] 今日首领挑战次数 ({current}/{total}), 继续挑战')
            fail_count = 0
            while True:
                if fail_count >= 5:
                    return
                if not find_boss():
                    continue
                if enter_boss():
                    break
                fail_count += 1

            logger.info('[逢魔] 确认并进入首领战斗')
            self.device.stuck_record_clear()
            # 等待挑战, 5秒也是等
            time.sleep(5)
            refresh_timer = Timer(280)
            while True:
                self.screenshot()
                # 自动准备可能直接跳到胜利或奖励页，交给有时限的收尾流程。
                if self.appear(self.I_BOSS_DONE_CHECK) or self.appear(self.I_DE_WIN) or self.appear(self.I_REWARD):
                    break
                if self.appear(self.I_BOSS_GATHER):
                    if not refresh_timer.started() or refresh_timer.reached():
                        self.device.stuck_record_clear()
                        self.device.stuck_record_add('BATTLE_STATUS_S')
                        logger.info('[逢魔] 首领集结中...')
                        refresh_timer.reset()
                    sleep(2)
                    continue
                if self.appear(self.I_BOSS_WAIT):
                    logger.info('[逢魔] 首领战斗失败，等待 2 秒...')
                    self.device.stuck_record_clear()
                    self.device.stuck_record_add('BATTLE_STATUS_S')
                    refresh_timer.reset()
                    sleep(2)
                    continue
                if self.appear(self.I_PREPARE_HIGHLIGHT):
                    if self.best_demon_enable:
                        general_battle_config = convert_to_general_battle_config(self.boss_type,
                                                                                 best_demon_battle_conf=self.conf.best_demon_battle_config)
                    else:
                        general_battle_config = convert_to_general_battle_config(self.boss_type,
                                                                                 demon_battle_conf=self.conf.demon_battle_config)
                    self.run_general_battle(config=general_battle_config, battle_key=self.boss_type)
                    continue
                logger.info('[逢魔] 未知场景或首领战斗失败，等待准备按钮出现...')
                self.wait_until_appear(self.I_PREPARE_HIGHLIGHT, wait_time=2)

            self._finish_boss_result()

    def _boss_result_visible(self):
        if not self.appear(self.I_BOSS_DONE_CHECK):
            return False
        title = ''.join(str(self.O_BOSS_RESULT_TITLE.ocr(self.device.image)).split())
        return '通关评价' in title

    def _finish_boss_result(self):
        """主动关闭胜利评价面板并返回地图，避免等待被面板遮挡的集结页。"""
        deadline = time.monotonic() + 60
        first_frame = True
        while time.monotonic() < deadline:
            if not first_frame:
                self.screenshot()
            first_frame = False
            if self._boss_result_visible():
                logger.info('[逢魔] 首领胜利评价面板可见，点击结算区域关闭')
                self.click(settlement_random_click(), interval=0.8)
                continue
            if self.appear(self.I_REWARD):
                self.click(self._reward_exclude_click, interval=0.8)
                continue
            if self.appear(self.I_DE_WIN):
                self.click(self._result_exclude_click, interval=0.8)
                continue
            if self.appear(self.I_DE_LOCATION):
                logger.info('[逢魔] 首领结算完成: 已回到封魔地图')
                return True
            if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1):
                continue
            if self.appear_then_click(self.I_BOSS_BACK_WHITE, interval=1):
                continue
            sleep(0.2)
        raise GameStuckError('[逢魔] 首领结算未在 60 秒内回到封魔地图')

    def execute_lantern(self):
        """
        点灯笼 四次
        :return:
        """
        # 先点四次
        ocr_timer = Timer(0.8)
        ocr_timer.start()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            self.screenshot()
            if not ocr_timer.reached():
                continue
            else:
                ocr_timer.reset()
            cu, re, total = self.O_DE_COUNTER.ocr(self.device.image)
            if total != 4 or cu + re != total or min(cu, re) < 0:
                logger.warning('[逢魔] 灯笼计数识别异常')
                continue
            if cu == 0 and re == 4:
                break

            if self.appear_then_click(self.I_DE_FIND, interval=2.5):
                continue
        else:
            logger.warning('[逢魔] 30 秒内未确认灯笼计数，跳过灯笼')
            self._confirm_lantern_map()
            return
        logger.info('[逢魔] 灯笼计数识别成功')
        # 然后领取红色达摩
        self.screenshot()
        if not self.appear(self.I_DE_AWARD):
            self.ui_get_reward(self.I_DE_RED_DHARMA)
        if not self.wait_until_appear(self.I_DE_AWARD, wait_time=5):
            logger.warning('[逢魔] 未确认达摩奖励状态，跳过灯笼')
            self._confirm_lantern_map()
            return
        initial = self.scan_lantern_types()
        match_click = {
            1: self.C_DE_1,
            2: self.C_DE_2,
            3: self.C_DE_3,
            4: self.C_DE_4,
        }
        for i in range(1, 5):
            logger.hr(f'检查灯笼 {i}', 3)
            lantern_type = self.check_lantern(i)
            if lantern_type != initial[i]:
                logger.info(f'[逢魔] 灯笼 {i} 已变化：{initial[i].name} → {lantern_type.name}，按最新状态处理')
            self.device.click_record_clear()
            match lantern_type:
                case LanternClass.BOX:
                    self._box(match_click[i])
                case LanternClass.MAIL:
                    self._mail(match_click[i])
                case LanternClass.REALM:
                    self._realm(match_click[i])
                case LanternClass.EMPTY:
                    logger.warning(f'[逢魔] 灯笼 {i} 为空')
                case LanternClass.BATTLE:
                    self._battle(match_click[i])
                case LanternClass.MYSTERY:
                    self._mystery(match_click[i])
                case LanternClass.BOSS:
                    self._boss(match_click[i])
            time.sleep(1)
            self._confirm_lantern_map()

    def _confirm_lantern_map(self):
        """复查事件结束后的画面，防止迟到的弹窗挡住下一个灯笼或首领入口。"""
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_UI_REWARD, threshold=0.6):
                self.ui_reward_appear_click()
            elif self.appear(self.I_JADE_50):
                self.click(self.I_DE_FIND, interval=1)
            elif self.appear(self.I_LETTER_CLOSE):
                self.appear_then_click(self.I_LETTER_CLOSE, interval=1)
            elif self.appear(self.I_DE_LOCATION) and not any(self.appear(rule) for rule in (
                    self.I_DE_SMALL_FIRE, self.I_DE_REALM_FIRE, self.I_BOSS_FIRE, self.I_BOSS_KILLED)):
                return
            time.sleep(0.2)
        logger.warning('[逢魔] 未能确认已回到地图，停止本轮点击并按失败间隔重试')
        self.set_next_run(task='DemonEncounter', success=False, finish=True, server=False)
        raise TaskEnd('DemonEncounter')

    def _enter_lantern_event(self, target_click, predicate, event_name):
        """每个灯笼只点一次，在新截图中确认进入对应事件。"""
        self.click(target_click, interval=0)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.screenshot()
            if predicate():
                return True
            time.sleep(0.2)
        logger.warning(f'[逢魔] 5 秒内未进入{event_name}，跳过当前灯笼')
        return False

    def scan_lantern_types(self) -> dict[int, LanternClass]:
        """同一帧记录四个灯笼，仅供对照，执行前逐个重新截图。"""
        self.screenshot()
        snapshot = {i: self.check_lantern(i, screenshot=False) for i in range(1, 5)}
        logger.info('[逢魔] 灯笼初始状态：' + '、'.join(f'{i} {state.name}' for i, state in snapshot.items()))
        return snapshot

    def check_lantern(self, index: int = 1, screenshot: bool = True):
        """
        检查灯笼的类型
        :param index: 四个灯笼，从1开始
        :return:
        """
        # 分类模板的搜索区(须容纳完整灯笼图案), 与点击区 C_DE_* 分离:
        # 点击区只包住内部图形, 模板放不进搜索区会全部误判成 battle
        match_roi = {
            1: self.C_DE_MATCH_1.roi_front,
            2: self.C_DE_MATCH_2.roi_front,
            3: self.C_DE_MATCH_3.roi_front,
            4: self.C_DE_MATCH_4.roi_front,
        }
        match_empty = {
            1: self.I_DE_DEFEAT_1,
            2: self.I_DE_DEFEAT_2,
            3: self.I_DE_DEFEAT_3,
            4: self.I_DE_DEFEAT_4,
        }
        self.I_DE_BOX.roi_back = match_roi[index]
        self.I_DE_LETTER.roi_back = match_roi[index]
        self.I_DE_MYSTERY.roi_back = match_roi[index]
        self.I_DE_REALM.roi_back = match_roi[index]
        self.I_DE_FIND_BOSS.roi_back = match_roi[index]
        target_box = self.I_DE_BOX
        target_letter = self.I_DE_LETTER
        target_mystery = self.I_DE_MYSTERY
        target_realm = self.I_DE_REALM
        target_find_boss = self.I_DE_FIND_BOSS
        target_empty = match_empty[index]

        if screenshot:
            self.screenshot()
        if self.appear(target_empty):
            logger.info(f'[逢魔] 灯笼 {index} 为空')
            return LanternClass.EMPTY
        elif self.appear(target_box):
            logger.info(f'[逢魔] 灯笼 {index} 是逢魔宝箱')
            return LanternClass.BOX
        elif self.appear(target_letter):
            logger.info(f'[逢魔] 灯笼 {index} 是逢魔密信')
            return LanternClass.MAIL
        elif self.appear(target_mystery):
            logger.info(f'[逢魔] 灯笼 {index} 是神秘任务')
            return LanternClass.MYSTERY
        elif self.appear(target_realm):
            logger.info(f'[逢魔] 灯笼 {index} 是结界')
            return LanternClass.REALM
        elif self.appear(target_find_boss):
            logger.info(f'[逢魔] 灯笼 {index} 是首领')
            return LanternClass.BOSS
        else:
            # 无法判断是否是战斗的还是结界的
            logger.info(f'[逢魔] 灯笼 {index} 是战斗')
            return LanternClass.BATTLE

    def _box(self, target_click):
        box_buy_config = self.config.demon_encounter.box_buy_config
        if not self._enter_lantern_event(target_click, lambda: self.appear(self.I_JADE_50), '宝箱'):
            return
        deadline = time.monotonic() + 5
        submitted = reward_seen = False
        while time.monotonic() < deadline:
            self.screenshot()
            # 奖励层也有蓝票和体力，付款后只等结果，不重复支付。
            if self.appear(self.I_UI_REWARD, threshold=0.6):
                reward_seen = True
                self.ui_reward_appear_click()
                continue
            if submitted and not reward_seen:
                continue
            if reward_seen or not self.appear(self.I_JADE_50):
                break
            if self.appear(self.I_MYSTERY_AMULET):
                item = '蓝票'
            elif box_buy_config.box_buy_sushi and self.appear(self.I_SUSHI):
                item = '100 体力'
            else:
                if self.appear_then_click(self.I_DE_FIND, interval=2.5):
                    break
                continue
            if self.click(self.I_JADE_50, interval=1):
                submitted = True
                logger.info(f'[逢魔] 已点击 50 勾玉购买{item}，等待奖励')
        self._close_box_popup()

    def _close_box_popup(self, timeout=5):
        """确认宝箱购买弹窗已关闭；未关闭则点弹窗外侧直到关掉或超时。"""
        timer = Timer(timeout).start()
        while 1:
            self.screenshot()
            if timer.reached():
                logger.warning(f'[逢魔] 宝箱购买弹窗 {timeout} 秒仍未关闭')
                return
            if self.appear(self.I_UI_REWARD, threshold=0.6):
                self.ui_reward_appear_click()
                continue
            if not self.appear(self.I_JADE_50):
                logger.info('[逢魔] 宝箱购买弹窗已关闭')
                return
            logger.info('[逢魔] 宝箱购买弹窗仍在，点击弹窗外侧关闭')
            self.click(self.I_DE_FIND, interval=1)

    def _mail(self, target_click):
        # 答题
        def answer():
            click_match = {
                1: self.C_ANSWER_1,
                2: self.C_ANSWER_2,
                3: self.C_ANSWER_3,
            }
            index = None
            self.screenshot()
            question = self.O_LETTER_QUESTION.detect_text(self.device.image)
            question = question.replace('?', '').replace('？', '')
            answer_1 = self.O_LETTER_ANSWER_1.detect_text(self.device.image)
            answer_2 = self.O_LETTER_ANSWER_2.detect_text(self.device.image)
            answer_3 = self.O_LETTER_ANSWER_3.detect_text(self.device.image)
            if answer_1 == '其余选项皆对':
                index = 1
            elif answer_2 == '其余选项皆对':
                index = 2
            elif answer_3 == '其余选项皆对':
                index = 3
            if not index:
                index = Answer().answer_one(question=question, options=[answer_1, answer_2, answer_3])
            if index is None:
                index = 1
            logger.info(f'[逢魔] 题目: {question}, 答案: {index}')
            return click_match[index]

        if not self._enter_lantern_event(target_click, lambda: self.appear(self.I_LETTER_CLOSE), '密信'):
            return
        logger.info('[逢魔] 开始逢魔密信答题')
        for i in range(1, 4):
            # 还未测试题库无法识别的情况
            logger.hr(f'答题 {i}', 3)
            answer_click = answer()
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                self.screenshot()
                if self.ui_reward_appear_click():
                    time.sleep(0.5)
                    while time.monotonic() < deadline:
                        self.screenshot()
                        # 等待动画结束
                        if not self.appear(self.I_UI_REWARD, threshold=0.6):
                            logger.info('[逢魔] 领取奖励成功')
                            break
                        # 一直点击
                        if self.ui_reward_appear_click():
                            continue
                    else:
                        logger.warning('[逢魔] 密信奖励弹窗未消失，停止答题')
                        return
                    break
                # 如果没有出现红色关闭按钮，说明答题结束
                if not self.appear(self.I_LETTER_CLOSE):
                    time.sleep(2.5)
                    self.screenshot()
                    if not self.appear(self.I_LETTER_CLOSE):
                        # 答题结束后的奖励/答谢弹窗补点领取，避免残留遮挡
                        self.ui_reward_appear_click()
                        logger.warning('[逢魔] 答题已结束')
                        return

                # 一直点击
                self.click(answer_click, interval=1.5)
            else:
                logger.warning('[逢魔] 密信作答超时，停止答题')
                return
            time.sleep(0.5)

    def _battle(self, target_click):
        self._lantern_battle(target_click, self.I_DE_SMALL_FIRE, '战斗', 1)

    def _realm(self, target_click):
        self._lantern_battle(target_click, self.I_DE_REALM_FIRE, '结界', 0.7)

    def _lantern_battle(self, target_click, fire, event_name, interval):
        # 过场黑屏也会丢失地图标志，需看到挑战按钮或战斗画面才能进入后续流程。
        if not self._enter_lantern_event(
                target_click, lambda: self.appear(fire) or self.is_in_battle(False), event_name):
            return
        deadline = time.monotonic() + 10
        while not self.is_in_battle(False):
            if time.monotonic() >= deadline:
                logger.warning(f'[逢魔] {event_name}挑战未能进入战斗，停止点击')
                return
            self.appear_then_click(fire, interval=interval)
            time.sleep(0.2)
            self.screenshot()
        self.current_count = 0
        if self.run_general_battle():
            logger.info('[逢魔] 战斗结束')

    def _mystery(self, target_click):
        # 神秘任务， 不做
        pass

    def _boss(self, target_click):
        # 运气爆表，点灯笼出现大鬼王
        if not self._enter_lantern_event(
                target_click, lambda: self.appear(self.I_BOSS_KILLED) or self.appear(self.I_BOSS_FIRE), '首领'):
            return
        if self.appear(self.I_BOSS_KILLED):
            logger.warning('[逢魔] 首领已被击败')
            self.ui_click_until_disappear(self.I_UI_BACK_RED, timeout=5)
        else:
            self.execute_boss()

    def check_time(self):
        """
        检查时间是否正确，
        如果正确就继续
        如果不在17:00到22:00之间,就推迟到下一个 17:30
        :return:
        """
        now = datetime.now()
        if now.hour < 17:
            # 17点之前，推迟到当天的17点半
            logger.info('[逢魔] 17 点前，推迟到当天 17:30')
            target_time = datetime(now.year, now.month, now.day, 17, 30, 0)
            self.set_next_run(task='DemonEncounter', success=False, finish=False, target=target_time)
            return False
        elif now.hour >= 23:
            # 23点之后，推迟到第二天的17:30
            logger.info('[逢魔] 23 点后，推迟到次日 17:30')
            target_time = datetime(now.year, now.month, now.day, 17, 30, 0) + timedelta(days=1)
            self.set_next_run(task='DemonEncounter', success=False, finish=False, target=target_time)
            return False
        else:
            return True

    @property
    def boss_type(self) -> str:
        boss_name = BossType(datetime.now().weekday()).name
        if self.best_demon_enable:
            return f'best_demon_{boss_name}'
        return f'demon_{boss_name}'

    @property
    def best_demon_enable(self) -> bool:
        boss_name = BossType(datetime.now().weekday()).name
        return getattr(self.conf.best_demon_boss_config, f'best_demon_{boss_name}_select', False)


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('du')
    d = Device(c)
    t = ScriptTask(c, d)

    t.run()
