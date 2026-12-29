# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import re
from copy import copy
from datetime import timedelta, time, datetime
from time import sleep

from tasks.GameUi.default_pages import page_battle_prepare, page_battle
from tasks.GameUi.matcher import any_of
from typing import List, Callable, Optional

from module.atom.click import RuleClick
from module.atom.image import RuleImage
from module.atom.ocr import RuleOcr
from module.base.timer import Timer
from module.exception import TaskEnd, GameStuckError
from module.image.recipes import match_highlight_rule
from module.logger import logger
from tasks.Component.Costume.config import MainType
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.GameUi.page import page_main, page_exploration, page_shikigami_records, page_battle_result, page_reward, random_click
from tasks.Secret.script_task import ScriptTask as SecretScriptTask
from tasks.WantedQuests.assets import WantedQuestsAssets
from tasks.WantedQuests.config import CooperationType, CooperationSelectMask, WQInfo, WQType, WantedQuestsConfig, WantedSoulSource
from tasks.WantedQuests.explore import WQExplore, ExploreWantedBoss


class ScriptTask(WQExplore, SecretScriptTask, WantedQuestsAssets):
    # 追踪界面(显示"前往"按钮的界面,左上角位置,神秘任务不好使)显示以下名称时,任务不再执行
    unwanted_boss_name_list: list = []
    # 已经执行过的悬赏封印(仅记录执行过的, 不一定成功运行)
    wq_executed_set: set[WQInfo] = set()
    # 本轮已跳过的不支持悬赏(用 "进度文本, 行y" 标识), 防止同一条被反复选中
    wq_skipped_rows: set[tuple] = set()
    # 当前正在处理的悬赏所在行, 由 find_wq() 写入
    wq_current_row: Optional[tuple] = None
    # find_wq() 的附带结果: 本次是否为"候选全被跳过"(即可见悬赏全是不支持的类型)
    wq_skipped_only: bool = False
    WQ_LIST_MAX_SCROLLS = 4
    WQ_LIST_EDGE_MARGIN = 80

    def run(self):
        con = self.config.model.wanted_quests
        self.wq_skipped_rows = set()
        self.wq_current_row = None
        unwanted_boss_names = con.wanted_quests_config.unwanted_boss_names
        if unwanted_boss_names is not None and unwanted_boss_names != '':
            self.unwanted_boss_name_list = re.split(r"[，,]", unwanted_boss_names)

        self.wq_executed_set = set()
        self._applied_soul = None
        self._route_switches = 0
        if con.wanted_quests_config.wanted_soul_source != WantedSoulSource.ROUTE:
            self._equip_wanted_soul()

        preSuc = False
        if (self.get_config()).cooperation_only:
            preSuc = self.pre_work_cooperation_only()
        else:
            preSuc = self.pre_work()
        if not preSuc:
            # 无法完成预处理 很有可能你已经完成了悬赏任务
            logger.warning('[悬赏] 预处理失败')
            logger.warning('[悬赏] 可能已完成今日悬赏任务')
            self.next_run()
            raise TaskEnd('WantedQuests')

        error_count = 0
        reward_attempts = 0
        # 连续多少轮"可见悬赏全是不支持的", 用于正常收尾而不是报错退出
        unsupported_rounds = 0
        while 1:
            self.screenshot()
            if not self.is_wq_remained():
                logger.info("[悬赏] 没有剩余悬赏任务")
                break
            reward = next((r for r in (self.I_WQ_BOX, self.I_E_REWARD_BOX_BIG) if self.appear(r)), None)
            if reward is not None:
                if reward_attempts >= 3:
                    self._retry_wq_later('奖励入口连续出现，停止重复领取')
                reward_attempts += 1
                self.ui_get_reward(reward, click_interval=2)
                continue
            reward_attempts = 0
            cu, valid, total, self.O_WQ_TEXT_ALL.area = self.find_wq(
                self.device.image, allow_edge_fallback=error_count >= self.WQ_LIST_MAX_SCROLLS)
            if valid == -1:
                if error_count >= self.WQ_LIST_MAX_SCROLLS:
                    logger.warning('[悬赏] 翻页后仍无有效卡片，退出')
                    break
                if self.wq_skipped_only:
                    unsupported_rounds += 1
                    if unsupported_rounds >= 3:
                        # 可见的悬赏全是不支持的(如神秘妖怪), 再滑动也不会出现新的, 正常收尾
                        logger.info('[悬赏] 剩余悬赏均不支持，正常收尾')
                        break
                else:
                    unsupported_rounds = 0
                error_count += 1
                # 没找到任务 尝试上滑
                self.swipe(self.S_WQ_LIST_UP, interval=1)
                sleep(1)
                continue
            error_count = 0
            unsupported_rounds = 0
            if not self.open_wq_info():
                # 打不开详情页(例如神秘妖怪): 关掉面板并跳过这一条, 否则会被面板挡住的列表误判成任务已做完
                self.close_unsupported_wq()
                continue
            self.execute_mission(total - cu)
            sleep(1.5)
        self.next_run()
        raise TaskEnd('WantedQuests')

    def _wanted_soul(self, route: WQType | None = None):
        model = self.config.model
        wanted = model.wanted_quests
        source = wanted.wanted_quests_config.wanted_soul_source
        if source == WantedSoulSource.ROUTE:
            source = {WQType.EXPLORE: WantedSoulSource.EXPLORE,
                      WQType.SECRET: WantedSoulSource.SECRET}.get(route, WantedSoulSource.OWN)
        if source == WantedSoulSource.EXPLORE:
            return model.exploration.switch_soul_config
        if source == WantedSoulSource.SECRET:
            return model.secret.switch_soul
        return wanted.switch_soul_config

    def _equip_wanted_soul(self, route: WQType | None = None) -> bool:
        """切换后返回探索列表重新识别，禁止沿用离开详情页之前的按钮和进度。"""
        preset = self._wanted_soul(route)
        if not preset.enable and not preset.enable_switch_by_name:
            return False
        position = preset.switch_group_team if preset.enable else None
        names = (preset.group_name, preset.team_name) if preset.enable_switch_by_name else None
        if position is not None and not re.fullmatch(r'\s*[1-8]\s*[,，]\s*[1-7]\s*', position):
            self._retry_wq_later('御魂预设编号无效，请设置 1 至 8 组、1 至 7 队')
        if names is not None and not all(part.strip() for part in names):
            self._retry_wq_later('御魂预设名称不完整，请检查组名和队名')
        key = (position, names)
        if key == self._applied_soul:
            return False
        if route is not None:
            if self._route_switches >= 2:
                self._retry_wq_later('连续换装后悬赏路线仍在变化')
            if not self._close_wq_detail():
                self._retry_wq_later('换装前未能关闭悬赏详情')
            self._route_switches += 1
            self.wq_current_row = None
            logger.info(f'[悬赏] 按{route.value}路线装配御魂，返回后重新核对任务')
        if position is not None:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(position)
        if names is not None:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul_by_name(*names)
        self._applied_soul = key
        if route is not None:
            self.goto_page(page_exploration)
        return True

    def open_wq_info(self) -> bool:
        """打开对应怪物悬赏详情界面。

        新 UI 的详情页不再显示追踪蓝勾，改为「前往」按钮作为
        已进入详情页的标志；该按钮只在悬赏详情页出现。

        「神秘妖怪」悬赏在还没击败过时只有线索和进度, 既没有悬赏类型文案也没有
        「前往」按钮, oas 无法执行; 击败过 1 次之后会显示发现地点和「前往」,
        这时按正常悬赏执行。所以顺序是: 先看「前往」, 有就当普通悬赏返回 True;
        确认是神秘妖怪、并且等面板渲染完仍然没有「前往」, 才返回 False 交给调用方跳过。
        """
        timeout_timer = Timer(5).start()
        while not timeout_timer.reached():
            self.screenshot()
            if self.appear_any_goto():
                return True
            if self.is_mystery_wq():
                # 面板刚打开时右边的「前往」可能还没渲染出来, 等一拍再确认一次
                sleep(0.6)
                self.screenshot()
                if self.appear_any_goto():
                    logger.info('[悬赏] 神秘妖怪悬赏已出现前往按钮，按普通悬赏执行')
                    return True
                logger.warning('[悬赏] 神秘妖怪悬赏无法执行，跳过')
                return False
            self.click(self.O_WQ_TEXT_ALL, interval=1.2)
        return False

    def appear_any_goto(self) -> bool:
        """详情页是否出现「前往」按钮, 悬赏最多 4 条, 任意一条有就算可执行"""
        return any(self.appear(rule) for rule in (
            self.I_GOTO_1, self.I_GOTO_2, self.I_GOTO_3, self.I_GOTO_4))

    def is_mystery_wq(self) -> bool:
        """当前详情页是否是「神秘妖怪」悬赏(只有线索, 没有悬赏类型文案和「前往」按钮)"""
        monster_name = self.O_WQ_MONSTER_TYPE.detect_text(self.device.image)
        return '神秘' in monster_name

    def close_unsupported_wq(self):
        """关闭打不开/无法执行的悬赏详情页, 并在本轮运行中跳过这条悬赏

        不关面板: 左栏的"悬赏封印"被盖住, is_wq_remained() 会误判成"没有悬赏了",
        导致整个任务提前结束; 不记入跳过列表: 下一轮还会选中同一条, 原地打转。
        """
        if not self._close_wq_detail():
            logger.warning('[悬赏] 关闭悬赏详情页失败')
        if self.wq_current_row is not None:
            logger.warning(f'[悬赏] 跳过不支持的悬赏: {self.wq_current_row}')
            self.wq_skipped_rows.add(self.wq_current_row)
            self.wq_current_row = None
        self.device.click_record_clear()

    def _close_wq_detail(self) -> bool:
        # 显式使用悬赏的关闭按钮，避免误用战斗退出模板。
        timer = Timer(5).start()
        while not timer.reached():
            self.screenshot()
            if not self.appear(WantedQuestsAssets.I_EXIT):
                if not self.appear_any_goto():
                    return True
                sleep(0.2)
                continue
            self.appear_then_click(WantedQuestsAssets.I_EXIT, interval=1.2)
        return False

    def cancel_trace(self):
        """取消当前悬赏的追踪

        老写法 ui_click(I_TRACE_TRUE, I_TRACE_FALSE) 是没有超时的死循环: 神秘妖怪这类
        详情页没有追踪图标, 会一直空转把任务卡死。这里加超时, 拿不到追踪图标
        (或点了没反应)就把面板关掉并跳过这条。
        """
        cancel_timer = Timer(5).start()
        while not cancel_timer.reached():
            self.screenshot()
            if self.appear(self.I_TRACE_FALSE):
                return
            if self.appear_then_click(self.I_TRACE_TRUE, interval=1):
                continue
            break
        if not self.appear(self.I_TRACE_FALSE):
            logger.warning('[悬赏] 取消追踪失败，改为关闭面板并跳过')
            self.close_unsupported_wq()

    def next_run(self):
        before_end: time = self.get_config().before_end
        if before_end == time(hour=0, minute=0, second=0):
            self.set_next_run(task='WantedQuests', success=True, finish=True)
            return
        time_delta = timedelta(hours=-before_end.hour, minutes=-before_end.minute, seconds=-before_end.second)
        now_datetime = datetime.now()
        now_time = now_datetime.time()
        if time(hour=5) <= now_time < time(hour=18):
            # 如果是在5点到18点之间，那就设定下一次运行的时间为第二天的5点 + before_end
            next_run_datetime = datetime.combine(now_datetime.date() + timedelta(days=1), time(hour=5))
            next_run_datetime = next_run_datetime + time_delta
        elif time(hour=18) <= now_time < time(hour=23, minute=59, second=59):
            # 如果是在18点到23点59分59秒之间，那就设定下一次运行的时间为第二天的18点 + before_end
            next_run_datetime = datetime.combine(now_datetime.date() + timedelta(days=1), time(hour=18))
            next_run_datetime = next_run_datetime + time_delta
        else:
            # 如果是在0点到5点之间，那就设定下一次运行的时间为今天的18点 + before_end
            next_run_datetime = datetime.combine(now_datetime.date(), time(hour=18))
            next_run_datetime = next_run_datetime + time_delta
        self.set_next_run(task='WantedQuests', target=next_run_datetime)

    def _retry_wq_later(self, reason: str):
        logger.warning(f'[悬赏] {reason}，按失败间隔重试')
        self.set_next_run(task='WantedQuests', success=False, finish=True)
        raise TaskEnd('WantedQuests')

    def _open_wq_panel(self, cooperation_only: bool) -> bool:
        # 即使从未出现红叉，或反复点到庭院入口，也必须能退出。
        timeout = Timer(15).start()
        done_timer = Timer(5)
        while not timeout.reached():
            self.screenshot()
            if self.appear(self.I_TRACE_DISABLE):
                return True
            if self.appear(self.I_TRACE_ENABLE):
                if cooperation_only:
                    return True
                self.appear_then_click(self.I_TRACE_ENABLE, interval=1)
                continue
            if self.appear(self.I_UI_BACK_RED) and not done_timer.started():
                done_timer.start()
            if done_timer.started() and done_timer.reached():
                self.ui_click_until_disappear(self.I_UI_BACK_RED)
                return False
            # 庭院已确认时才接受略有渲染偏差的封印图标，其他页面沿用原阈值。
            threshold = 0.79 if self.appear(self.I_CHECK_MAIN) else None
            if self.appear_then_click(self.I_WQ_SEAL, interval=1, threshold=threshold):
                continue
            if self.appear_then_click(self.I_WQ_DONE, interval=1):
                continue
            if self.special_main and self.click(self.C_SPECIAL_MAIN, interval=3):
                logger.info('[悬赏] 点击特殊庭院左侧以找到悬赏封印')
        self._retry_wq_later('未能打开悬赏面板或开启追踪')

    def pre_work(self):
        self.goto_page(page_main)
        if not self._open_wq_panel(cooperation_only=False):
            return False
        # 已追踪所有任务
        logger.info('[悬赏] 已追踪所有任务')

        # 存在协作任务则邀请
        self.screenshot()
        if self.appear(self.I_WQ_INVITE_1) or self.appear(self.I_WQ_INVITE_2) or self.appear(self.I_WQ_INVITE_3):
            if self.need_invite_vip():
                self.all_cooperation_invite()
            else:
                self.invite_five()
        self.ui_click_until_disappear(self.I_UI_BACK_RED)
        self.goto_page(page_exploration)
        return True

    def pre_work_cooperation_only(self):
        if self.get_current_page() != page_main:
            self.goto_page(page_main)
        if not self._open_wq_panel(cooperation_only=True):
            return False

        if not (self.appear(self.I_WQ_INVITE_1) or self.appear(self.I_WQ_INVITE_2) or self.appear(self.I_WQ_INVITE_3)):
            logger.info("[悬赏] 没有协作任务")
            return False

        # 追踪任务 并邀请
        self.all_cooperation_invite()

        self.ui_click_until_disappear(self.I_UI_BACK_RED)
        self.goto_page(page_exploration)
        return True

    def trace_one(self, btn: RuleImage):
        """
            参数必须为邀请按钮(I_WQ_INVITE_n ),特定场景,就不做通用的函数了,怪麻烦的,若还有什么奇葩需求,再扩展吧
        @param btn: 邀请按钮,
        @type btn:
        """
        self.screenshot()
        if not self.appear(btn):
            return
        while 1:
            self.screenshot()
            # 追踪成功  或  是现世任务 不需要追踪
            if self.appear(self.I_WQ_TRACE_ONE_ENABLE) or self.appear(self.I_WQ_TRACE_ONE_REALWORLD):
                break
            if self.appear(self.I_WQ_TRACE_ONE_DISABLE):
                self.click(self.I_WQ_TRACE_ONE_DISABLE, interval=1.5)
                continue
            # 根据邀请按钮位置生成 对应的点击位置 打开追踪界面
            # NOTE magic Number

            self.device.click(btn.roi_front[0], btn.roi_front[1] - 40, control_name=str(btn) + ' y-40')
            # 防止点击后界面来不及刷新
            sleep(1.5)
        # 关闭单个任务的追踪界面
        self.ui_click_until_smt_disappear(self.C_WQ_TRACE_ONE_CLOSE, stop=self.I_WQ_TRACE_ONE_CHECK_OPENED,
                                          interval=1.5)

    def execute_mission(self, num_want: int):
        """
        执行对应的悬赏任务
        :param num_want: 一共要打败的怪物数量
        :return:
        """
        logger.hr('开始执行悬赏封印')
        if not self.appear_any_goto():
            # 如果没有出现 '前往'按钮， 那就是这个可能是神秘任务但是没有解锁
            logger.info('[悬赏] 这是神秘任务但未解锁')
            self.cancel_trace()
            return False
        # 跳过不想打的
        monster_name = self.O_WQ_MONSTER_TYPE.detect_text(self.device.image)
        if monster_name in self.unwanted_boss_name_list:
            logger.warning(f'[悬赏] 跳过排除的怪物: {monster_name}')
            self.cancel_trace()
            return False
        # 获取排序后的悬赏信息列表
        ordered_wq_infos = self.get_ordered_wq_infos(num_want)
        if not ordered_wq_infos:
            logger.info('[悬赏] 当前悬赏全部被跳过，取消追踪')
            self.cancel_trace()
            return False
        wq_call_dict: dict[WQType, Callable] = {
            WQType.CHALLENGE: self.challenge,
            WQType.EXPLORE: self.explore,
            WQType.SECRET: self.secret
        }
        # 获取当前需要执行的悬赏策略
        wq_info = self.get_need_exec_wq(ordered_wq_infos)
        if not wq_info:
            logger.info('[悬赏] 当前悬赏任务无法执行')
            self.cancel_trace()
            return False
        if (self.get_config().wanted_soul_source == WantedSoulSource.ROUTE
                and self._equip_wanted_soul(wq_info.type)):
            return False
        self._route_switches = 0
        try:
            logger.info(f'[悬赏] 选择悬赏: {wq_info}')
            wq_call_dict[wq_info.type](wq_info.goto_btn, wq_info.do_num)
        except ExploreWantedBoss:
            logger.warning('[悬赏] 可能只需要打首领')
        finally:
            self.wq_executed_set.add(wq_info)
            self.goto_page(page_exploration)

    def get_need_exec_wq(self, ordered_wq_infos: List[WQInfo]) -> Optional[WQInfo]:
        """获取需要执行的悬赏(按优先级选择最靠前的)"""
        for wq_info in ordered_wq_infos:
            if WQType.CHALLENGE == wq_info.type:
                if getattr(self, '_challenge_tickets_empty', False):
                    logger.warning('[悬赏] 挑战票已确认耗尽，跳过挑战类路线')
                    continue
                number_challenge = self.O_WQ_NUMBER.ocr(self.device.image)
                if number_challenge < 5:  # 挑战卷5张都没有了, 省着点吧试试别的
                    logger.warning("[悬赏] 挑战券数量不足 5 张，跳过")
                    continue
            return wq_info
        return None

    def get_ordered_wq_infos(self, num_want: int) -> List[WQInfo]:
        """获取当前悬赏妖怪页面排好序的信息列表, 会自动排除无法执行的悬赏"""
        wq_type_ocr = [self.O_WQ_TYPE_1, self.O_WQ_TYPE_2, self.O_WQ_TYPE_3, self.O_WQ_TYPE_4]
        wq_info_ocr = [self.O_WQ_INFO_1, self.O_WQ_INFO_2, self.O_WQ_INFO_3, self.O_WQ_INFO_4]
        goto_btn_list = [self.I_GOTO_1, self.I_GOTO_2, self.I_GOTO_3, self.I_GOTO_4]
        wq_info_list = []
        for i in range(4):
            wq_info = self.build_wq_info(wq_type_ocr[i], wq_info_ocr[i], goto_btn_list[i], num_want)
            if not wq_info:
                continue
            if wq_info.type == WQType.SECRET and self.get_config().layer_limit.skips(wq_info.dest):
                logger.info(f'[悬赏] 按秘闻层数设置跳过 {wq_info.dest}')
                continue
            # 跳过已经执行过的(例:都是探索第5层4只怪, 上次计算需要打2次但是这次还是打2次, 肯定出问题了也不需要执行了)
            if wq_info in self.wq_executed_set:
                logger.warning('[悬赏] 该悬赏任务已执行过，跳过')
                continue
            wq_info_list.append(wq_info)
        # 排序
        type_ordered_list = self.get_config()._wq_type_ordered_list
        wq_info_list.sort(key=lambda x: type_ordered_list.index(x.type))
        return wq_info_list

    def build_wq_info(self, type_rule: RuleOcr, info_rule: RuleOcr, goto_btn_rule: RuleImage, num_want: int) -> Optional[WQInfo]:
        """
        构建单条悬赏信息
        :param type_rule: 悬赏类型
        :param info_rule: 悬赏信息
        :param goto_btn_rule: 前往按钮
        :param num_want: 想要攻击的数量
        :return: WQInfo
        """
        wq_type_txt = type_rule.ocr(self.device.image)
        # 适配老逻辑, 将式神碎片改为挑战
        wq_type_txt = '挑战' if wq_type_txt == '式神' else wq_type_txt
        if wq_type_txt == '' or not WQType.contains(wq_type_txt):
            logger.warning(f'[悬赏] 未知的悬赏类型: {wq_type_txt}')
            return None
        wq_type = WQType(wq_type_txt)
        type_ordered_list = self.get_config()._wq_type_ordered_list
        if wq_type not in type_ordered_list:
            logger.warning(f'[悬赏] {wq_type.value} 不在优先级列表中')
            return None
        import re

        def parse_info(text: str):
            text = text.replace('：', ':').replace('（', '(').replace('）', ')')
            return re.search(r"(.+?)\s*\(?[数教]量[:：]\s*(\d+)", text), text

        wq_info_txt = info_rule.ocr(self.device.image)
        match, wq_info_txt = parse_info(wq_info_txt)
        if not match:
            # 整行 OCR 偶尔会把"数量:N"里的数字吃掉(读成"数量:)。"), 再用检测框结果兜底一次
            for item in sorted(info_rule.detect_and_ocr(self.device.image),
                               key=lambda x: -float(x.score)):
                match, text = parse_info(item.ocr_text)
                if match:
                    wq_info_txt = text
                    logger.info(f'[悬赏] 重读悬赏信息: {wq_info_txt}')
                    break
        if not match:
            logger.warning(f'[悬赏] 未知的悬赏信息: {wq_info_txt}')
            return None
        wq_dest, wq_number = match.group(1).strip(), int(match.group(2))
        do_num = num_want // wq_number + (num_want % wq_number > 0)
        return WQInfo(wq_type, wq_dest, wq_number, goto_btn_rule, do_num)

    def enter_shikigami_challenge(self) -> bool:
        """读挑战票数量并有界地点击进入战斗：连续读到 0 票返回 False，读不到数或进不去战斗则超时报错"""
        tickets = RuleOcr(roi=(625, 13, 60, 30), area=(625, 13, 60, 30),
                          mode='Single', method='Default', keyword='', name='wanted_challenge_tickets')
        timeout = Timer(15).start()
        zero_reads = 0
        clicks = 0
        while not timeout.reached():
            self.screenshot()
            if not self.appear(self.I_WQC_FIRE):
                return True
            text = str(tickets.ocr(self.device.image)).strip()
            if text == '0':
                zero_reads += 1
                if zero_reads >= 2:
                    logger.warning('[悬赏] 挑战票数量为 0，本轮跳过挑战类路线')
                    return False
                continue
            zero_reads = 0
            if not text.isascii() or not text.isdigit():
                continue
            if clicks < 3 and self.appear_then_click(self.I_WQC_FIRE, interval=2):
                clicks += 1
        raise GameStuckError('[悬赏] 挑战票数量或战斗进入状态未确认')

    def challenge(self, goto_btn, num):
        self.ui_click(goto_btn, self.I_WQC_FIRE)
        self.ui_click(self.I_WQC_UNLOCK, self.I_WQC_LOCK)
        if not self.enter_shikigami_challenge():
            self._challenge_tickets_empty = True
            self.goto_page(page_exploration)
            return False
        # 锁定阵容进入战斗
        wq_config = GeneralBattleConfig(lock_team_enable=True)
        self.run_general_battle(config=wq_config, exit_matcher=self.I_WQC_FIRE)

    def advance_secret_story(self, chat: RuleClick, interval=1):
        """推进秘闻对话：读到新台词才清点击记录，长对话既不卡死也不误触连续点击护栏"""
        reader = RuleOcr(roi=(300, 605, 710, 80), area=(300, 605, 710, 80),
                         mode='Full', method='Default', keyword='', name='secret_dialogue_text')
        text = ''.join(r.ocr_text.strip() for r in reader.detect_and_ocr(self.device.image))
        previous = getattr(self, '_secret_dialogue_text', None)
        if text and text != previous:
            logger.info('[悬赏] 秘闻对话推进到新台词')
            self.device.click_record_clear()
            self._secret_dialogue_text = text
        self.click(chat, interval=interval)

    def _finish_secret_battle_reward(self) -> bool:
        """等待挑战入口重新出现，只在可识别的结算页点击安全区域。"""
        deadline = Timer(12).start()
        clicks = 0
        while not deadline.reached():
            self.screenshot()
            if self.appear(self.I_WQSE_FIRE) or self.appear(self.I_WQSE_SPECIAL_FIRE):
                return True
            if clicks < 6 and self.detect_page_in(page_battle_result, page_reward, include_global=False) in (
                    page_battle_result, page_reward):
                self.click(random_click(ltrb=(True, False, True, True)))
                clicks += 1
                sleep(0.8)
            else:
                sleep(0.3)
        logger.warning(f'[悬赏] 秘闻结算后 12 秒内未确认挑战入口，已点击 {clicks} 次')
        return False

    def secret(self, goto, num=1):
        self._secret_dialogue_text = None
        # 对话点击区用本任务局部规则，不动共享资产
        chat = RuleClick(roi_front=(480, 625, 340, 45), roi_back=(480, 625, 340, 45),
                         name='secret_chat_dialogue')
        self.ui_click(goto, self.I_WQSE_FIRE)
        for i in range(num):
            self.screenshot()
            # 若是当周特殊秘闻则禁止连续进攻, 战斗结束之后直接退到探索页面重新进入挑战(避免当周秘闻没打结果跳转到第一层)
            if self.appear(self.I_WQSE_SPECIAL_FIRE):
                logger.warning('[悬赏] 当前是特殊秘闻，退出并重试')
                return
            # 又臭又长的对话真的是服了网易
            entry_timer = Timer(90).start()
            while not entry_timer.reached():
                self.screenshot()
                if self.get_current_page() in [page_battle_prepare, page_battle]:
                    self.run_general_battle(self.battle_config, exit_matcher=any_of(
                        self.I_UI_BACK_RED, self.I_WQSE_FIRE, self.I_WQSE_SPECIAL_FIRE))
                    if not self._finish_secret_battle_reward():
                        self._retry_wq_later('秘闻结算未回到挑战界面')
                    break
                if self.appear_then_click(self.I_WQSE_FIRE, interval=1):
                    continue
                if self.appear(self.I_UI_BACK_RED, threshold=0.7) and not self.appear(self.I_WQSE_FIRE):
                    self.advance_secret_story(chat, interval=0.8)
                    continue
            else:
                raise GameStuckError('[悬赏] 秘闻任务未能在 90 秒内离开对话进入战斗')
        logger.info('[悬赏] 秘闻任务完成')

    def invite_random(self, add_button: RuleImage):
        self.screenshot()
        if not self.appear(add_button):
            return False
        self.ui_click(add_button, self.I_WQ_INVITE_ENSURE, interval=2.5)
        logger.info('[悬赏] 进入邀请界面')
        sleep(1)
        self.click(self.I_WQ_FRIEND_1)
        sleep(0.4)
        self.click(self.I_WQ_FRIEND_2)
        sleep(0.4)
        self.click(self.I_WQ_FRIEND_3)
        sleep(0.4)
        self.click(self.I_WQ_FRIEND_4)
        sleep(0.4)
        self.click(self.I_WQ_FRIEND_5)
        sleep(0.2)
        self.screenshot()
        if not self.appear(self.I_SELECTED):
            logger.warning('[悬赏] 未选中好友')
            return False
        self.ui_click_until_disappear(self.I_INVITE_ENSURE)
        sleep(0.5)

    def invite_five(self):
        """
        邀请好友，默认点五个
        :return:
        """

        logger.hr('邀请好友')
        self.invite_random(self.I_WQ_INVITE_1)
        self.invite_random(self.I_WQ_INVITE_2)
        self.invite_random(self.I_WQ_INVITE_3)

    def all_cooperation_invite(self, name_all: str = None):
        """
            所有的协作任务依次邀请
            如果配置了只完成协作任务 还会将该任务设置为追踪
        @return:

        """
        self.screenshot()
        if not self.appear(self.I_WQ_INVITE_1):
            return False

        ret = self.get_cooperation_info()
        if len(ret) == 0:
            logger.info("[悬赏] 未找到协作任务")
            return False
        typeMask = 15
        typeMask = CooperationSelectMask[(self.get_config()).cooperation_type.value]
        for item in ret:
            # 该任务是需要邀请的任务类型
            if not (item['type'] & typeMask):
                # BUG 存在多个协作任务时,邀请完第一个协作任务对方接受后,未邀请的任务位置无法确定(缺少信息)
                # 例如 按顺序存在 abc 3个协作任务,邀请完a,好友接受后,这三个任务在界面上的顺序变化,abc 还是bca
                # 如果顺序不变 则应该没有问题
                logger.info("[悬赏] 协作类型 %s 与所需类型 %s 不符，跳过", item['type'], typeMask)
                break
            '''
               尝试5次 如果邀请失败 等待20s 重新尝试
               阴阳师BUG: 好友明明在线 但邀请界面找不到该好友(好友未接受任何协作任务的情况下)
           '''
            index = 0
            item['inviteResult'] = False
            if name_all is None:
                name = self.get_invite_vip_name(item['type'])
            else:
                name = name_all
            logger.warning("[悬赏] 找到协作类型 %s，开始邀请 %s", item['type'], name)
            while index < 5:
                if self.cooperation_invite(item['inviteBtn'], name):
                    item['inviteResult'] = True
                    index = 5
                    continue
                logger.info("[悬赏] 未找到 %s，等待 20 秒，剩余 %d 次邀请", name, 5 - index - 1)
                index += 1
                sleep(20) if index < 5 else sleep(0)
                # NOTE 等待过程如果出现协作邀请 将会卡住 为了防止卡住
                self.screenshot()
            # 邀请追踪一起吧,只有邀请成功才追踪
            if item['inviteResult']:
                self.invite_success_callback(item['type'], name)
                if (self.get_config()).cooperation_only:
                    logger.info("[悬赏] 开始追踪任务")
                    self.trace_one(item['inviteBtn'])
        return ret

    def cooperation_invite(self, btn: RuleImage, name: str):
        """
            单个协作任务邀请
        @param btn:
        @param name:
        @return:
        """
        names = [''.join(n.split()) for n in re.split(r'[,，;；\n]+', name or '') if n.strip()]
        if not names or not self.ui_click_until_appear_or_timeout(btn, self.I_WQ_INVITE_ENSURE, interval=2.5):
            return False

        for tab in range(2):
            if not self.wait_until_appear(self.I_WQ_INVITE_FRIEND_LIST_APPEAR, wait_time=4):
                break
            # 每行上方是姓名，下方是区服。两个分栏一起检查，避免同名误点。
            matches = {}
            for column in (self.O_WQ_INVITE_COLUMN_1, self.O_WQ_INVITE_COLUMN_2):
                for result in column.detect_and_ocr(self.device.image, logDisplay=False):
                    text = ''.join(result.ocr_text.split())
                    y = sum(point[1] for point in result.box) / len(result.box)
                    if text in names and 0 <= y < 340 and 3 <= y % 96 <= 42:
                        matches.setdefault(text, {})[column.roi[0], int(y // 96)] = column
            cards = next((matches[n] for n in names if n in matches), {})
            if len(cards) > 1:
                break
            if cards:
                (x, row), column = next(iter(cards.items()))
                target = copy(column)
                target.area = (x + 18, 202 + 96 * row, 110, 19)
                if not self.click(target) or not self.wait_until_appear(self.I_WQ_INVITE_SELECTED, wait_time=2):
                    break
                cx, cy = self.I_WQ_INVITE_SELECTED.front_center()
                if (cx < 520) != (x < 520) or not 180 + 96 * row <= cy < 276 + 96 * row:
                    break
                # 只在选中标记与目标同行同列时确认一次。
                if self.appear_then_click(self.I_WQ_INVITE_ENSURE):
                    self.wait_until_disappear(self.I_WQ_INVITE_ENSURE, timeout=5)
                    if not self.appear(self.I_WQ_INVITE_ENSURE):
                        return True
                break
            if tab or self.appear_highlight(self.I_WQ_INVITE_DIFF_SVR_HIGHLIGHT):
                break
            for _ in range(3):
                self.click(self.I_WQ_INVITE_DIFF_SVR, interval=1)
                sleep(0.5)
                self.screenshot()
                if self.appear_highlight(self.I_WQ_INVITE_DIFF_SVR_HIGHLIGHT):
                    break
            else:
                break
        self.ui_click_until_disappear(self.I_WQ_INVITE_CANCEL, interval=1.5, timeout=5)
        return False

    def get_cooperation_info(self) -> List:
        """
            获取协作任务详情
        @return: 协作任务类型与邀请按钮
        """
        self.screenshot()
        retList = []
        i = 0
        for index in range(3):
            btn = self.__getattribute__("I_WQ_INVITE_" + str(index + 1))
            if not self.appear(btn):
                # 空槽位跳过继续找后面的协作(中间槽位无邀请按钮时 break 会漏判后面的)
                continue
            if self.appear(self.__getattribute__("I_WQ_COOPERATION_TYPE_JADE_" + str(index + 1))):
                retList.append({'type': CooperationType.Jade, 'inviteBtn': btn})
                continue
            if self.appear(self.__getattribute__("I_WQ_COOPERATION_TYPE_DOG_FOOD_" + str(index + 1))):
                retList.append({'type': CooperationType.Food, 'inviteBtn': btn})
                continue
            if self.appear(self.__getattribute__("I_WQ_COOPERATION_TYPE_CAT_FOOD_" + str(index + 1))):
                retList.append({'type': CooperationType.Food, 'inviteBtn': btn})
                continue
            if self.appear(self.__getattribute__("I_WQ_COOPERATION_TYPE_SUSHI_" + str(index + 1))):
                retList.append({'type': CooperationType.Sushi, 'inviteBtn': btn})
                continue
            # NOTE 因为食物协作里面也有金币奖励 ,所以判断金币协作放在最后面
            if self.appear(self.__getattribute__("I_WQ_COOPERATION_TYPE_GOLD_" + str(index + 1))):
                retList.append({'type': CooperationType.Gold, 'inviteBtn': btn})
                continue
        logger.info(f"[悬赏] 协作任务数量: {len(retList)}")
        return retList

    # 使用平均亮度检测是否一致
    def appear_highlight(self, rule_image: RuleImage):
        return match_highlight_rule(rule_image, self.device.image, frame_id=self.device.image_frame_id)

    @property
    def special_main(self) -> bool:
        # 皮肤可能在本轮识别中轮换，烬夜韶阁需要先点开左侧。
        main_type = self.config.global_game.costume_config.costume_main_type
        if not getattr(self, '_main_managed_by_rotation', False):
            main_type = getattr(self, 'current_main_type', main_type)
        return main_type == MainType.COSTUME_MAIN_3

    def get_config(self) -> WantedQuestsConfig:
        return self.config.wanted_quests.wanted_quests_config

    def need_invite_vip(self):
        return bool(self.get_config().invite_friend_name)

    def get_invite_vip_name(self, ctype: CooperationType):
        return self.get_config().invite_friend_name

    def invite_success_callback(self, ctype: CooperationType, name):
        """
           邀请成功回调
        @param ctype:
        @type ctype:
        @param name:
        @type name:
        """

        return True

    def process_ocr(self, txt):
        def detect_spliter(txt):
            index = txt.find('/')
            if index != -1:
                return index
            # 由于斜杠'/'经常被误识别为'7',且悬赏封印悬赏怪物总数没有与‘7’相关的数字
            reg = re.compile(r'^(\d+)([7/])(\d+)$')
            match = reg.match(txt)
            if match:
                return match.start(2)
            return -1

        index = detect_spliter(txt)
        if index < 0:
            return 0, 0, 0
        return int(txt[:index]), 1, int(txt[index + 1:])

    def txt_ocr_appear(self, ocr_item: RuleOcr, reg, img):
        res = ocr_item.ocr(img)
        regex = re.compile(reg)
        ismatch = regex.match(res)
        return ismatch is not None

    def is_wq_row_skipped(self, text: str, row_y: float) -> bool:
        """这一行是否已被判定为本轮不支持的悬赏

        按 "进度文本 + y 容差" 匹配: 同一行在不同截图之间 OCR 文字框会抖动几个像素,
        行距约 75px, 所以 20px 容差既能区分相邻行, 也不会漏掉同一条。
        """
        for skipped_text, skipped_y in self.wq_skipped_rows:
            if skipped_text == text and abs(row_y - skipped_y) <= 20:
                return True
        return False

    @staticmethod
    def _wq_box_xywh(box) -> List[int]:
        """将 OCR 的四点坐标转换为相对 OCR 截图的 xywh。"""
        xs = [int(point[0]) for point in box]
        ys = [int(point[1]) for point in box]
        x1, x2 = min(xs), max(xs)
        y1, y2 = min(ys), max(ys)
        return [x1, y1, x2 - x1, y2 - y1]

    @staticmethod
    def _normalize_wq_list_text(text: str) -> str:
        """清理列表 OCR 文本，保留进度分隔符的容错字符 7。"""
        return ''.join(str(text).split()).replace('／', '/')

    @staticmethod
    def _has_wq_label_hint(text: str) -> bool:
        """完整或被底部裁切的“悬赏封印”都可作为局部归属证据。"""
        if '悬赏' in text or '封印' in text:
            return True
        return re.search(r'[封野][印卬]', text) is not None

    @staticmethod
    def _wq_progress(text: str):
        # 斜线可能被识别为 7，排除异常数字和已完成行，不猜测个位数。
        match = re.search(r'(?<!\d)(\d{1,2})[7/](\d{1,2})(?!\d)', text)
        if match:
            current, total = map(int, match.groups())
            if 0 <= current < total <= 14:
                return current, total
        return None

    def find_wq(self, img, *, allow_edge_fallback=False) -> tuple[int, int, int, List[int]]:
        """用进度和同一卡片的悬赏文字共同定位，优先选择完整可见的行。"""
        self.wq_current_row = None
        self.wq_skipped_only = False
        roi_x, roi_y, _, height = self.O_WQ_TEXT_ALL.roi
        items = []
        for result in self.O_WQ_TEXT_ALL.detect_and_ocr(img):
            x, y, w, h = self._wq_box_xywh(result.box)
            if w > 0 and h > 0:
                items.append((self._normalize_wq_list_text(result.ocr_text), [x + roi_x, y + roi_y, w, h]))

        for text, area in sorted(items, key=lambda item: item[1][1]):
            progress = self._wq_progress(text)
            if not progress:
                continue
            _, y, _, h = area
            edge = y >= roi_y + height - self.WQ_LIST_EDGE_MARGIN
            if edge and not allow_edge_fallback:
                continue
            nearby = [label for label, (_, top, _, length) in items
                      if top + length >= y - 12 and top <= y + h + 60]
            # 被裁切的卡片翻页后仍在底边，至少确认有部分悬赏文字，不能只凭数字点击。
            if not any(self._has_wq_label_hint(label) for label in nearby):
                if not edge or not any('悬' in label or '封' in label for label in nearby):
                    continue
            current, total = progress
            key = f'{current}/{total}'
            if self.is_wq_row_skipped(key, y):
                self.wq_skipped_only = True
                continue
            self.wq_skipped_only = False
            self.wq_current_row = (key, y)
            logger.info(f'[悬赏] 找到悬赏 {key} @ {area}')
            return current, 1, total, area
        return -1, -1, -1, [0, 0, 0, 0]

    def is_wq_remained(self):
        if self.appear(self.O_WQ_LIST_CHECK):
            return True
        # 列表底部标题可能已被裁掉。此处仅决定是否继续查找，不授权点击。
        return any(self._wq_progress(self._normalize_wq_list_text(row.ocr_text))
                   for row in self.O_WQ_TEXT_ALL.detect_and_ocr(self.device.image))


if __name__ == '__main__':
    import re
    # 原始版本
    strict_pattern = re.compile(r"^(.+?)\(?[数教]量:\s*(\d+)\)?$")
    # OCR容错版本
    ocr_pattern = re.compile(r"(.+?)\s*\(?[数教]量[:：]\s*(\d+)")
    test_cases = [
        "第十章(数量:2)",
        '第十章(数量:2)"',
        '第十章(数量:2""',
        "第十章 数量:2",
        "第十章 数量：2",
        "第十章(数量：2)",
        "第十章 (数量: 2)",
        "第十章(教量:2)",
        "第十章(数量:2abc)",
        "第十章(数量:20)",
        "第十章数量:2",
        "第十章",
        "",
    ]
    test_cases.extend([
        "第十章（数量：2）",  # 中文括号
        "第十章(数最:2)",  # OCR错字
        "第十章(数量:Z)",  # OCR数字识别失败
        "第十章(数量:2 )",
        "第十章(数量: 2)",
        "第十章(数量:02)",
        "第十章(数量:2.”)",
        "第十章(数量:2。)",
    ])

    def test(pattern, text):
        match = pattern.search(text)
        if not match:
            return "❌ 不匹配"
        return (
            f"✅ 匹配 "
            f"dest=[{match.group(1).strip()}], "
            f"number=[{int(match.group(2))}]"
        )

    for text in test_cases:
        print("=" * 60)
        print(f"输入: {repr(text)}")
        print("\n【严格模式】")
        print(test(strict_pattern, text))
        print("\n【OCR容错模式】")
        print(test(ocr_pattern, text))
        print()
