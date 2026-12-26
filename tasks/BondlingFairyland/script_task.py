# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey

from time import sleep

import random
from cached_property import cached_property
from datetime import datetime
from datetime import timedelta, time
from module.base.timer import Timer
from module.exception import GamePageUnknownError, GameStuckError, ScriptError, TaskEnd
from module.logger import logger
from tasks.BondlingFairyland.assets import BondlingFairylandAssets
from tasks.BondlingFairyland.config import BondlingMode, BondlingClass, BondlingSwitchSoul, BondlingConfig, UserStatus
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralBattle.general_battle import BattleAction, BattleContext, ExitMatcher, GeneralBattle
from tasks.Component.GeneralInvite.general_invite import GeneralInvite
from tasks.Component.GeneralRoom.general_room import GeneralRoom
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul, switch_parser
from tasks.GameUi.default_pages import page_battle, page_battle_result, page_reward, random_click
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.matcher import any_of
from tasks.GameUi.page import page_main, page_bondling_fairyland, page_shikigami_records, page_mall
from tasks.RichMan.assets import RichManAssets


class BondlingNumberMax(Exception):
    pass


class ScriptTask(GameUi, GeneralInvite, GeneralRoom, GeneralBattle, SwitchSoul, BondlingFairylandAssets, RichManAssets):
    """ 契灵 """

    _bondling_peer = ''

    def _exit_matcher(self) -> ExitMatcher | None:
        return any_of(self.I_BALL_FIRE, self.I_CHECK_BONDLING_FAIRYLAND, self.I_GI_EMOJI_1, self.I_GI_EMOJI_2)

    def _solo_capture_can_exit(self) -> bool:
        """单刷结契进入战斗或结算后，才用挑战界面的标志判断退出。"""
        context = self._battle_context
        return (context is not None
                and context.last_page in (page_battle, page_battle_result, page_reward)
                and self._evaluate_exit_matcher(self._exit_matcher()))

    def _register_custom_pages(self) -> None:
        page_result = self.navigator.resolve_page(page_battle_result)
        if page_result is None:
            return
        logger.info('[契灵之境] 更新战斗结算页面')
        page_result.recognizer = any_of(self.I_BATTLE_FAIL_ABANDON, self.I_CAP_AGAIN, self.I_CAP_SUCCESS,
                                        self.I_CAP_FAILURE, self.I_BATTLE_FAIL, self.I_BATTLE_SUCCESS,
                                        page_result.recognizer)
        # 契灵结算弹窗会叠在战斗页面上，需要更高优先级避免被底层战斗页抢先识别。
        page_result.priority = 50

    def _handle_result(self, context: BattleContext, cfg: GeneralBattleConfig) -> BattleAction:
        context.reward_no_battle_ts = None
        bondling_mode = self.config.bondling_fairyland.bondling_config.bondling_mode
        cap_again = bondling_mode in [BondlingMode.MODE3, BondlingMode.MODE4]
        clicked = False
        if cap_again:
            # 开启连续结契需要重置点击记录(连点10次)
            if self.appear_then_click(self.I_CAP_AGAIN, interval=1):
                clicked = True
            self.device.click_record_clear()
        else:
            clicked = self._handle_battle_fail_abandon()
        # 等待中可能已经切到通用结算页，统计插页沿用通用战斗的固定继续按钮。
        if not clicked and not cap_again and self.appear(self.I_BATTLE_STATE_INFO):
            self.click(self.C_BATTLE_STATE_CONTINUE, interval=1.5)
            return BattleAction.CONTINUE
        context.is_win = self.appear(self.I_CAP_SUCCESS) or self.appear(self.I_BATTLE_SUCCESS)
        if not clicked and (cap_again or context.is_win or self.appear(self.I_CAP_FAILURE)
                            or self.appear(self.I_BATTLE_FAIL) or page_battle_result.recognizer.evaluate(self)):
            self.click(random_click(), interval=1.2)
        return BattleAction.CONTINUE

    def _handle_battle_fail_abandon(self) -> bool:
        """非连续结契等待放弃按钮，处理过弹窗后阻止同轮追加随机点击。"""
        timer = Timer(3).start()
        attempts = 0
        while not timer.reached():
            if not attempts and (self.appear(self.I_CAP_SUCCESS) or self.appear(self.I_BATTLE_SUCCESS)
                                 or self.appear(self.I_BATTLE_STATE_INFO)):
                return False
            if self.appear(self.I_BATTLE_FAIL_ABANDON):
                if attempts < 3 and self.appear_then_click(self.I_BATTLE_FAIL_ABANDON, interval=0.5):
                    attempts += 1
            elif attempts:
                return True
            self.screenshot()

        # 超时边界也可能刚好出现按钮，留给下一帧处理。
        if self.appear(self.I_BATTLE_FAIL_ABANDON):
            logger.warning(f'[契灵之境] 放弃结契按钮仍在，已点击 {attempts} 次')
            return True
        return attempts > 0

    def _handle_reward(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        is_win = context.is_win
        # 抓捕成功才算成功, 奖励不算成功
        ret = super()._handle_reward(context, config)
        context.is_win = is_win
        return ret

    def click_fire(self):
        # 队友进房后、点开始挑战前, 采样房间锁定状态(契灵锁定后系统会自动开战)
        self.screenshot()
        self._room_locked = self.is_in_room(False) and \
            bool(self.appear(self.I_LOCK)) and not bool(self.appear(self.I_UNLOCK))
        logger.info(f'Bondling room locked: {self._room_locked}')
        return super().click_fire()

    def _prepare_click_ready(self, context: BattleContext, config: GeneralBattleConfig) -> bool:
        # 已锁定则跳过准备按钮点击(避免误匹配点到右侧式神), 等系统自动开战
        if getattr(self, '_room_locked', False):
            return False
        return super()._prepare_click_ready(context, config)

    def run(self):
        cong = self.config.bondling_fairyland
        self._begin_bondling_completion_phase()

        if cong.bondling_config.check_enable:
            logger.hr('第一步, 检查契忆数量', 2)
            self.goto_page(page_mall, confirm_wait=2.5)
            self.ui_click(self.I_MALL_SCCALES, self.I_MALL_SCCALES_CHECK)
            self.ui_click(self.I_MALL_BONDLINGS_SURE, self.I_MALL_BONDLINGS_ON)
            MAX_COUNT = cong.bondling_config.limit_num
            cu, re, total = self.O_BL_CHECK_MONEY.ocr_digit_counter(self.device.image)
            if cu > 10000:  # 识别出现问题进行补正
                cu = int(str(cu)[1:])
            if cu >= MAX_COUNT:
                logger.info(f'契忆数量: {cu} 大于 {MAX_COUNT}')
                self._notify_bondling_completion('memory_limit_reached')
                self.finish_task_navigation()
                self.set_next_run(task='BondlingFairyland', finish=True, success=True)
                raise TaskEnd
            logger.info(f'契忆数量: {cu} 小于 {MAX_COUNT}, 继续任务')
        logger.hr('第二步, 切换御魂', 2)
        self.switch_soul()
        logger.hr('第三步, 前往契灵主界面', 2)
        self.goto_page(page_bondling_fairyland)
        logger.hr('第四步, 开始战斗准备', 2)
        self.current_count = 0
        self.limit_count = cong.bondling_config.limit_count  # 默认limit_count值
        logger.hr('[契灵之境] 前往契灵地域')
        self.goto_ball_area(BondlingClass.get_index(cong.bondling_config.bondling_stone_class))

        if cong.bondling_config.bondling_mode == BondlingMode.MODE1:  # model1只刷探查
            if cong.bondling_config.user_status != UserStatus.ALONE:
                raise ValueError(
                    f'Now is model1, but user status is not alone, current: {cong.bondling_config.user_status.value}')
            self.run_search(cong.bondling_config)
            self.finish_task_navigation()
            self.set_next_run(task='BondlingFairyland', finish=True, success=True)
            raise TaskEnd
        match cong.bondling_config.user_status:
            case UserStatus.handoff1:
                self.limit_count //= 2
                self.switch_ball()
            case UserStatus.handoff2:
                self.limit_count //= 2
                self.run_member()
                self.current_count = 0
                self.goto_page(page_bondling_fairyland)
                self.switch_ball()
            case UserStatus.LEADER | UserStatus.ALONE:
                self.switch_ball()
            case UserStatus.MEMBER:
                self.run_member()
            case _:
                logger.error(f'[契灵之境] 未知的用户身份: {cong.bondling_config.user_status}')

    def _create_private_bond_team(self):
        if not self.ensure_private():
            raise ScriptError('[契灵之境] 建房失败: 未能确认不公开，取消创建房间')
        logger.info('[契灵之境] 不公开已确认，点击创建队伍')
        return self.create_ensure(ensure_rules=[self.I_CREATE_TEAM])

    def _begin_bondling_completion_phase(self):
        """沿用调度器已验证的配对，切御魂、选契灵期间收到的通知也属于本轮。"""
        self._bondling_peer = ''
        role = self.config.bondling_fairyland.bondling_config.user_status
        runtime = getattr(self.config, 'cooperation_runtime', None)
        if runtime is None or role not in (UserStatus.LEADER, UserStatus.MEMBER):
            return
        self._bondling_peer = runtime.peers.get('BondlingFairyland', '')
        if self._bondling_peer:
            self._bondling_completion_since = runtime.begin_completion_phase('BondlingFairyland', self._bondling_peer)

    def _notify_bondling_completion(self, reason):
        """仅队长向本轮协同队员发结束通知，普通组队仍使用原邀请流程。"""
        if not self._bondling_peer or self.config.bondling_fairyland.bondling_config.user_status != UserStatus.LEADER:
            return False
        self.config.cooperation_runtime.notify_task_completion('BondlingFairyland', self._bondling_peer, reason)
        return True

    def _bondling_peer_finished(self):
        if not self._bondling_peer:
            return False
        reason = self.config.cooperation_runtime.peer_task_completion(
            'BondlingFairyland', self._bondling_peer, self._bondling_completion_since)
        if reason:
            logger.info(f'[契灵之境] 队长已结束本轮任务，队员收尾退出：{reason}')
        return bool(reason)

    def run_leader(self):
        """  点击 求援， 组队模式  """
        logger.hr('[契灵之境] 开始队长流程', 2)
        success = True
        is_first = True
        no_plate = False
        completion_reason = 'invite_failed'
        while 1:
            def create_bond_team():
                nonlocal no_plate
                click_count = 0
                while 1:
                    self.screenshot()
                    if self.appear(self.I_GI_IN_ROOM):
                        return True
                    if self.appear_then_click(self.I_C_PLATE_LESS, interval=1):
                        no_plate = True
                        return False
                    if click_count >= 6:
                        logger.error('[契灵之境] 点击挑战失败')
                        logger.error(
                            '[契灵之境] 请检查契忆数量，可能已达到上限500')
                        raise BondlingNumberMax
                    if self.check_and_invite(True):
                        continue
                    # 某些活动的时候出现 “选择共鸣的阴阳师”
                    if self.click_ui_confirm(interval=1):
                        continue
                    if self.appear(self.I_CREATE_TEAM, interval=1):
                        self._create_private_bond_team()
                        continue
                    # 求援
                    if self.appear(self.I_BALL_AREA, interval=1):
                        return False
                    if self.appear(self.I_BALL_HELP, interval=1):
                        cu, res, total = self.O_B_BALL_NUMBER.ocr(self.device.image)
                        logger.info(f'[契灵之境] 契灵数量: {cu}, 总数: {total}')
                        if cu <= 0 and total == 99:
                            logger.info('[契灵之境] 契灵数量不足')
                            return False
                        if self.appear_then_click(self.I_BALL_HELP, interval=2):
                            sleep(1)
                            click_count += 1
                            continue

            self.screenshot()
        
            
            if success:
                is_first = True
                if not create_bond_team() and not no_plate:
                    return True
            
            if no_plate:
                logger.info('[契灵之境] 百物式盘不足，停止组队结契')
                return False

            self.check_and_invite(True)

            if self.current_count >= self.limit_count:
                if self.appear(self.I_GI_IN_ROOM):
                    completion_reason = 'count_limit_reached'
                    logger.info(f'契灵次数:{self.current_count}已完成,退出')
                    break

            if datetime.now() - self.start_time >= self.limit_time:
                if self.appear(self.I_GI_IN_ROOM):
                    logger.info('[契灵之境] 达到时间限制，退出')
                    completion_reason = 'time_limit_reached'
                    break

            if self.appear(self.I_GI_IN_ROOM):
                # 点击挑战
                if not is_first:
                    if self.run_invite(config=self.config.bondling_fairyland.invite_config):
                        success = self.run_general_battle(self.config.bondling_fairyland.battle_config)
                        is_first = False
                    else:
                        # 邀请失败，退出任务
                        logger.warning('[契灵之境-邀请] 邀请失败，退出本次任务')
                        success = False
                        break

                # 第一次会邀请队友
                elif is_first:
                    if not self.run_invite(config=self.config.bondling_fairyland.invite_config, is_first=is_first):
                        logger.warning('[契灵之境-邀请] 邀请失败，退出本次任务')
                        success = False
                        break
                    else:
                        is_first = False
                        success = self.run_general_battle(self.config.bondling_fairyland.battle_config)
                        continue
        notified = self._notify_bondling_completion(completion_reason)
        if not notified and completion_reason == 'count_limit_reached':
            # 非协同队员仍需通过最后一次邀请和房间解散感知任务结束。
            self.invite_friends(self.config.bondling_fairyland.invite_config)
            sleep(3)
        # 当结束或者是失败退出循环的时候只有两个UI的可能，在房间或者是在组队界面
        # 如果在房间就退出
        if self.exit_room():
            pass
        # 如果在组队界面就退出
        if self.exit_team():
            pass

        self.goto_page(page_bondling_fairyland)
        # 引用配置
        if UserStatus.handoff1 == self.config.bondling_fairyland.bondling_config.user_status:
            self.current_count = 0
            self.run_member()
        self.finish_task_navigation()
        self.set_next_run(task='BondlingFairyland', finish=True, success=True)
        raise TaskEnd

    def run_member(self):
        logger.hr('[契灵之境] 开始队员流程', 2)
        # 开始等待队长拉人
        wait_time = self.config.bondling_fairyland.invite_config.wait_time
        wait_timer = Timer(wait_time.minute * 60 + wait_time.second)
        wait_timer.start()

        # 进入战斗流程
        self.device.stuck_record_add('BATTLE_STATUS_S')

        while 1:
            self.screenshot()

            if self._bondling_peer_finished():
                break
            if wait_timer.reached():
                logger.info(f"队员等待超时:{wait_timer.current()}, 退出")
                break

            if datetime.now() - self.start_time >= self.limit_time:
                logger.info('[契灵之境] 达到时间限制，退出')
                break

            # 邀请弹窗消失后可能一直等不到房间，定期回到外层读取结束通知。
            if self.check_then_accept(timeout=3 if self._bondling_peer else None):
                continue

            if self.is_in_room(False):
                logger.info("契灵：已经在组队房间中")
                # 开战前采样锁定状态(锁定后全员自动准备, 准备页可跳过点击)
                self._room_locked = bool(self.appear(self.I_LOCK)) and not bool(self.appear(self.I_UNLOCK))
                logger.info(f'Bondling room locked: {self._room_locked}')
                if self.wait_battle(wait_time=self.config.bondling_fairyland.invite_config.wait_time):
                    self.run_general_battle(self.config.bondling_fairyland.battle_config)
                    wait_timer.reset()
                    # 进入战斗流程
                    self.device.stuck_record_add('BATTLE_STATUS_S')
                else:
                    break
            # 队长秒开的时候，检测是否进入到战斗中
            elif self.is_in_battle(False):
                self.run_general_battle(self.config.bondling_fairyland.battle_config)
                wait_timer.reset()
                # 进入战斗流程
                self.device.stuck_record_add('BATTLE_STATUS_S')
                continue

        while 1:
            # 有一种情况是本来要退出的，但是队长邀请了进入的战斗的加载界面
            self.screenshot()
            if self.appear(self.I_CHECK_MAIN) or self.appear(self.I_CHECK_EXPLORATION) or self.appear(
                    self.I_BALL_AREA) or self.appear(self.I_BALL_HELP) or self.appear(self.I_CHECK_BONDLING_FAIRYLAND):
                break
            # 如果可能在房间就退出
            if self.exit_room():
                pass
            # 如果还在战斗中，就退出战斗
            if self.exit_battle():
                pass
                # 引用配置
        if UserStatus.MEMBER == self.config.bondling_fairyland.bondling_config.user_status:
            self.finish_task_navigation()
            self.set_next_run(task='BondlingFairyland', finish=True, success=True)
            raise TaskEnd

    def switch_ball(self):
        logger.hr('[契灵之境] 开始选择契灵', 2)
        cong = self.config.bondling_fairyland

        bondling_config = cong.bondling_config
        battle_config = cong.battle_config

        logger.info(f'抓捕契灵: [{bondling_config.bondling_stone_class}] ')
        idx = BondlingClass.get_index(bondling_config.bondling_stone_class)
        current_ball_index = idx if idx is not None else 1
        capture_setting_checked = False
        completion_reason = 'leader_stopped'
        while 1:
            if not self.in_search_ui(screenshot=True):
                self.goto_page(page_bondling_fairyland)
                continue
            if bondling_config.bondling_mode != BondlingMode.MODE1:
                if self.ball_click(current_ball_index):
                    logger.info(f'[契灵之境] 当前契灵序号: {current_ball_index}')
                else:
                    if self.run_stone(bondling_config.bondling_stone_enable):
                        continue
                    elif bondling_config.bondling_search_enable and bondling_config.user_status == UserStatus.ALONE:
                        if self.run_search(bondling_config, limit_cnt=random.randint(5, 20)):
                            logger.info('[契灵之境] 探查完成，开始结契')
                            continue
                        else:
                            break  # 时间到了或次数到了直接退出
                    else:
                        logger.info('[契灵之境] 没有鸣契石，退出')
                        completion_reason = 'no_bondling_available'
                        break
                # 检查结契设置
                if not capture_setting_checked:
                    self.capture_setting(bondling_config.bondling_mode)
                    capture_setting_checked = True
                try:
                    # 执行捕捉
                    if self.run_catch(bondling_config, battle_config):
                        logger.info(f'[契灵之境] 捕捉成功，当前契灵序号: {current_ball_index}')
                    else:
                        break
                except BondlingNumberMax:
                    logger.error('[契灵之境] 契忆数量已达上限，退出')
                    completion_reason = 'memory_limit_reached'
                    break
            else:
                # 否则就是模式1
                break

        # 单次捕捉结束可能还要切换契灵，只有真正退出选取循环才通知队员。
        self._notify_bondling_completion(completion_reason)
        logger.info('[契灵之境] 任务完成')
        self.finish_task_navigation()
        self.set_next_run(task='BondlingFairyland', finish=True, success=True)
        raise TaskEnd

    def _read_stone_stock(self) -> int:
        """连续两次读到相同的有效计数才采用，空识别不能当作零库存。"""
        previous = None
        for attempt in range(5):
            if attempt:
                sleep(0.3)
            self.screenshot()
            if not self.appear(self.I_STONE_SURE):
                raise GamePageUnknownError('读取鸣契石时召唤界面已消失')
            value = self.O_B_STONE_NUMBER.ocr(self.device.image)
            current, remaining, total = value
            if total <= 0 or not 0 <= current <= total or current + remaining != total:
                previous = None
                continue
            if value == previous:
                return current
            previous = value
        raise GameStuckError('无法确认鸣契石数量，停止本次召唤')

    def run_stone(self, bondling_stone_enable: bool):
        """
        使用结契石 进行召唤 契灵
        :param bondling_stone_enable:
        :return:
        (0) 不开启使用结契石，(探查界面)返回False
        (1) 没有结契石了，(探查界面)返回False
        """
        # 没有启用使用石头购买契灵或者当前不在购买界面则直接退出
        if not bondling_stone_enable or not self.appear(self.I_STONE_SURE):
            self.ui_click_until_disappear(self.I_STONE_CLOSE, interval=1.2)
            return False
        if self._read_stone_stock() == 0:
            self.ui_click_until_disappear(self.I_STONE_CLOSE, interval=1.2)
            logger.warning(f'已经没有鸣契石召唤契灵了')
            return False
        while 1:
            self.screenshot()
            if not self.appear(self.I_STONE_SURE):
                sleep(random.uniform(1.5, 2))  # 等待购买后的动画, 否则已经买了但是下次再点击还会出现该界面
                return True
            for i in range(3):
                if self.appear_then_click(self.I_BUY_PLUS, interval=1):
                    sleep(0.5)
            if self.appear_then_click(self.I_UI_CONFIRM, interval=1):
                continue
            if self.appear_then_click(self.I_STONE_SURE, interval=1):
                continue

    def run_search(self, bondling_config: BondlingConfig, limit_cnt: int = None):
        """
        运行探查
        :return:
        (1) 超出战斗的次数的了，(探查页面)返回False
        (2) 超过时间限制了，(探查页面)返回False
        (3) 打满五只球了，(探查界面)返回True
        (4) 打满对应limit_cnt次, (探查界面)返回True
        """
        self.lock_team()
        while 1:
            # 检查是不是在探查界面，
            if not self.in_search_ui(screenshot=True):
                continue
            # 检查是否打满limit_cnt次
            if limit_cnt is not None and limit_cnt <= 0:
                return True
            # 检查是否有挑战次数
            if self.current_count >= bondling_config.limit_count:
                logger.warning(f'[契灵之境] 挑战次数已用完，退出')
                return False
            # 检查是否到了限制时间
            if datetime.now() - self.start_time >= self.limit_time:
                logger.warning(f'[契灵之境] 达到时间限制，退出')
                return False
            if self.click_search():
                self.run_general_battle(self.general_battle_config, exit_matcher=self.I_BF_STORE)
                if limit_cnt is not None:
                    limit_cnt = limit_cnt - 1
                    logger.info(f'[契灵之境] 剩余探查次数: {limit_cnt}')
            else:
                logger.warning(f'[契灵之境] 五只契灵已满')
                return True

    def _has_capture_plates(self, mode: BondlingMode) -> bool:
        """结契前按档位核对余量，识别失败的 0/0 不能当作已用完。"""
        counter = {BondlingMode.MODE2: self.O_B_LOW_NUMBER,
                   BondlingMode.MODE3: self.O_B_MEDIUM_NUMBER,
                   BondlingMode.MODE4: self.O_B_HIGH_NUMBER}.get(mode)
        if counter is None:
            return False
        zero_total = None
        for attempt in range(3):
            if attempt:
                self.screenshot()
            if self.appear(self.I_C_PLATE_LESS):
                self.appear_then_click(self.I_C_PLATE_LESS, interval=1)
                logger.info('[契灵之境] 百物式盘不足，停止结契')
                return False
            if attempt and not self.in_catch_ui():
                logger.warning('[契灵之境] 复核时已离开结契界面，跳过挑战')
                return False
            current, remaining, total = counter.ocr(self.device.image)
            if total <= 0 or remaining < 0 or current < 0 or current + remaining != total:
                continue
            if current > 0:
                logger.info(f'[契灵之境] {mode.value}余量 {current}/{total}')
                return True
            if zero_total == total:
                logger.info('[契灵之境] 两次确认百物式盘不足，停止结契')
                return False
            zero_total = total
        logger.warning('[契灵之境] 无法确认百物式盘余量，停止本轮结契')
        return False

    def run_catch(self, bondling_config: BondlingConfig, battle_config: GeneralBattleConfig):
        """
        执行捕捉的(确保进入了结契界面)
        :return:
        (1) 盘子没了，返回False (退出页面是结契界面)
        (2) 时间到了，返回False (退出页面是结契界面)
        (3) 挑战次数到了，返回False (退出页面是结契界面)
        (4) 捕获成功，返回True (退出页面是捕获的页面)
        """
        logger.hr('[契灵之境] 开始结契', 2)
        self.lock_team()

        def check_ball_number():
            self.screenshot()
            cu, res, total = self.O_B_BALL_NUMBER.ocr(self.device.image)
            if cu == 0 and cu + res == total and total == 99:
                logger.warning(f'[契灵之境] 没有可捕捉的契灵，退出')
                return False
            return True

        # 检查抓捕契灵剩余数量
        if not check_ball_number():
            return False

        # 开始执行循环
        success = True
        logger.hr(f'开始执行战斗循环', 2)
        while 1:
            self.screenshot()

            if self.appear(self.I_BALL_AREA):
                return True

            # 如果不在结契界面，就等待
            if not self.in_catch_ui():
                continue

            # 检查是否有挑战次数
            if self.current_count >= bondling_config.limit_count:
                logger.warning(f'[契灵之境] 挑战次数已用完，退出')
                return False
            # 检查是否到了限制时间
            if datetime.now() - self.start_time >= self.limit_time:
                logger.warning(f'[契灵之境] 达到时间限制，退出')
                return False

            if not self._has_capture_plates(bondling_config.bondling_mode):
                return False

            # 引用配置
            cong = self.config.bondling_fairyland
            match cong.bondling_config.user_status:
                case UserStatus.ALONE:
                    if not self.run_alone():
                        logger.info('[契灵之境] 百物式盘不足，停止单人结契')
                        return False
                    self.run_general_battle(battle_config, exit_matcher=self._solo_capture_can_exit)
                case _:
                    if self.run_leader():
                        return success
                    return False

    def is_room_dead(self) -> bool:
        # 如果在探索界面或者是出现在组队界面，那就是可能房间死了
        sleep(0.5)
        if self.appear(self.I_MATCHING) or self.appear(self.I_CHECK_EXPLORATION):
            sleep(0.5)
            if self.appear(self.I_MATCHING) or self.appear(self.I_CHECK_EXPLORATION):
                return True
        return False

    def ball_click(self, index: int) -> bool:
        """
        点击球, 进去结契战斗的界面
        :param index:
        :return:
        """

        def get_click_target(ind: int):
            """获取对应契灵点击位置"""
            match = {
                1: self.C_STONE_1,
                2: self.C_STONE_2,
                3: self.C_STONE_3,
                4: self.C_STONE_4,
                5: self.C_STONE_5,
            }
            return match[(ind - 1) % 4 + 1]

        click_target = get_click_target(index)
        click_count = 0
        logger.info(f'[契灵之境] 点击契灵序号: {index}')
        while 1:
            self.screenshot()
            if self.appear(self.I_BALL_HELP):
                return True
            if click_count >= 3:
                return False
            # 点击
            if self.click(click_target, interval=1):
                click_count += 1

    def goto_ball_area(self, index: int):
        """进入契灵对应地域,最终在探查界面"""

        def get_click_area(ind: int):
            """获取对应契灵地域点击位置"""
            if 1 <= ind <= 4:  # 平安京
                return self.C_AREA_1
            if 5 <= ind <= 8:  # 逢魔之原
                return self.C_AREA_2
            return None

        # 进入地域页面
        while True:
            self.screenshot()
            if self.appear(self.I_CHECK_AREA, interval=0.6):
                break
            if self.appear_then_click(self.I_BALL_AREA, interval=1.2):
                continue
        # 点击对应地域并返回契灵主界面
        self.ui_click(get_click_area(index), self.I_BALL_AREA, interval=0.8)

    def capture_setting(self, mode: BondlingMode) -> None:
        """
        第一次进入任务的时候触发这一项方法：为了确保用户的选择默认是正确的
        在结契的跳转页面，进入结契设置，按照模式来勾选
        :param mode:
        :return:
        """
        if mode == BondlingMode.MODE1:
            return None
        logger.info(f'[契灵之境] 结契设置模式: {mode}')
        self.ui_click(self.I_CLICK_CAPTION, self.I_CAPTION_ENSURE, interval=1)  # 打开结契设置
        self.ui_click(self.I_C_AUTO_FALSE, self.I_C_AUTO_TRUE, interval=1)  # 自动结契
        self.ui_click(self.I_C_MINIMAL_MODE_DISABLE, self.I_C_MINIMAL_MODE_ENABLE, interval=0.8)  # 极简模式

        target_true = None
        target_false = None
        target_first = None
        target_continuous = None
        if mode == BondlingMode.MODE3:
            target_true = self.I_C_MIDUM_TRUE
            target_false = self.I_C_MIDUM_FALSE
            target_first = self.I_C_FIRST_ENABLE
            target_continuous = self.I_C_CONTINUOUS_ENABLE
        elif mode == BondlingMode.MODE2:
            target_true = self.I_C_LOW_TRUE
            target_false = self.I_C_LOW_FALSE
            target_first = self.I_C_FIRST_DISABLE
            target_continuous = self.I_C_CONTINUOUS_DISABLE
        elif mode == BondlingMode.MODE4:  # 高级盘子不需要设置连续结契和羁绊式神
            target_true = self.I_C_HIGH_TRUE
            target_false = self.I_C_HIGH_FALSE
        if target_true is not None:  # 切换盘子
            self.ui_click(target_false, target_true, interval=1)
        if target_continuous is not None:  # 是否连续结契
            self.ui_click_until_disappear(target_continuous, interval=1)
        if target_first is not None:  # 是否使用羁绊式神
            self.ui_click_until_disappear(target_first, interval=1)
        # 点击确定退出
        self.ui_click_until_disappear(self.I_CAPTION_ENSURE, interval=1)
        return None

    def lock_team(self):
        """
        锁定队伍(在探查或者是结契的界面)
        :return:
        """
        while 1:
            self.screenshot()
            if self.appear(self.I_BALL_LOCK):
                break
            if self.appear(self.I_BF_LOCK):
                break
            if self.appear_then_click(self.I_BALL_UNLOCK, interval=1):
                continue
            if self.appear_then_click(self.I_BF_UNLOCK, interval=1):
                continue

    @cached_property
    def limit_time(self) -> timedelta:
        if not self.config.bondling_fairyland.bondling_config.limit_time:
            return timedelta(minutes=20)
        limit_time = self.config.bondling_fairyland.bondling_config.limit_time
        return timedelta(hours=limit_time.hour, minutes=limit_time.minute, seconds=limit_time.second)

    def run_alone(self):
        """
        单人 挑战， 主要是结契时的挑战
        """
        click_count = 0
        while 1:
            self.screenshot()
            # 提示框会遮住底层挑战按钮，优先点左侧获取式盘退出，不点继续挑战。
            if self.appear_then_click(self.I_C_PLATE_LESS, interval=1):
                return False
            if not self.appear(self.I_BALL_FIRE, threshold=0.7):
                return True
            if self.appear_then_click(self.I_BALL_FIRE, interval=1):
                click_count += 1
                continue
            if click_count >= 3:
                logger.error('[契灵之境] 点击挑战失败')
                logger.error('[契灵之境] 请检查契忆数量，可能已达到上限500')
                raise BondlingNumberMax
            # 某些活动的时候出现 “选择共鸣的阴阳师”
            if self.click_ui_confirm(interval=1):
                continue

    def wait_battle(self, wait_time: time) -> bool:
        """
        在房间等待,(要求保证在房间里面) 队长开启战斗
        如果队长跑路了，或者的等待了很久还没开始
        :return: 如果成功进入战斗（反正就是不在房间 ）返回 True
                 如果失败了，（退出房间）返回 False
        """
        wait_second = wait_time.second + wait_time.minute * 60
        self.timer_wait = Timer(wait_second)
        self.timer_wait.start()
        logger.info(f'[契灵之境] 等待开战 {wait_second} 秒')
        success = True
        while 1:
            self.screenshot()
            if self._bondling_peer_finished():
                success = False
                break

            # 如果自己在探索界面或者是庭院，那就是房间已经被销毁了
            if self.appear(self.I_CHECK_MAIN) or self.appear(self.I_CHECK_EXPLORATION) or self.appear(
                    self.I_BALL_AREA) or self.appear(self.I_BALL_HELP):
                logger.warning('[契灵之境] 房间已解散')
                success = False
                break

            if self.timer_wait.reached():
                logger.warning('[契灵之境] 等待开战超时')
                success = False
                break

            if self.appear(self.I_EXIT):
                success = True
                logger.info("契灵：已经在战斗场景中")
                break

        # 调出循环只有这些可能性：
        # 1. 进入战斗（ui是战斗）
        # 2. 队长跑路（自己还是在房间里面）
        # 3. 等待时间到没有开始（还是在房间里面）
        # 4. 房间的时间到了被迫提出房间（这个时候来到了探索界面）
        if not success:
            logger.info('[契灵之境] 退出房间')
            self.exit_room()

        return success

    def in_catch_ui(self, screenshot=False) -> bool:
        """
        判断是否在结契的总界面
        :return:
        """
        if screenshot:
            self.screenshot()
        return self.appear(self.I_BALL_FIRE)

    def in_search_ui(self, screenshot=False) -> bool:
        """
        判断是否在探查的总界面
        :return:
        """
        if screenshot:
            self.screenshot()
        return self.appear(self.I_BF_STORE)

    def click_search(self) -> bool:
        """
        点击探查
        :return: 如果五个球满了 就返回False。如果进入战斗不出现点击按钮那就是返回True
        """
        count = 0
        while 1:
            self.screenshot()
            if count >= 3:
                return False
            if not self.appear(self.I_BF_SEARSH):
                return True
            if self.click_ui_confirm(interval=1):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1):
                continue
            if self.appear_then_click(self.I_BF_SEARSH, interval=2):
                count += 1
                continue
        return False

    @cached_property
    def general_battle_config(self):
        gbc = GeneralBattleConfig()
        gbc.lock_team_enable = True
        gbc.preset_enable = False
        gbc.green_enable = False
        gbc.random_click_swipt_enable = False
        return gbc

    def switch_soul(self):
        def do_switch_soul(ts: str, g: str | int, te: str | int):
            if ts is None:
                raise ValueError(f'Invalid switch soul config on {bondling_config.bondling_stone_class.value}')
            if ts == 'int':
                self.run_switch_soul((g, te))
            if ts == 'str':
                self.run_switch_soul_by_name(g, te)

        cong = self.config.bondling_fairyland
        if not cong.bondling_switch_soul.enable:
            return
        bondling_config = cong.bondling_config
        bondling_switch_soul = cong.bondling_switch_soul
        self.goto_page(page_shikigami_records)
        # 单刷探查配置
        if bondling_config.bondling_mode == BondlingMode.MODE1:
            type_str, (group, team) = bondling_switch_soul.get_switch_by_name('search_switch')
            do_switch_soul(type_str, group, team)
            return
        # 刷契灵配置
        type_str, (group, team) = bondling_switch_soul.get_switch_by_enum(bondling_config.bondling_stone_class)
        do_switch_soul(type_str, group, team)
        # 启用了刷契灵时开启探查且是单人模式
        if bondling_config.bondling_search_enable and bondling_config.user_status == UserStatus.ALONE:
            type_str, (group, team) = bondling_switch_soul.get_switch_by_name('search_switch')
            do_switch_soul(type_str, group, team)


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    config = Config('SWITCH')
    device = Device(config)
    t = ScriptTask(config, device)
    t.run()
    # image = task.screenshot()

    # con = config.bondling_fairyland
    # task.lock_team()
    # t.switch_ball()
    # t.run_stone(True,BondlingClass.TOMB_GUARD)
    # task.run_invite(config=config.bondling_fairyland.invite_config, is_over=False, is_first=True)
