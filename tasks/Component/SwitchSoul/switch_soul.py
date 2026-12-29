# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from copy import copy
from time import sleep
from typing import Union

from module.atom.click import RuleClick
from module.atom.long_click import RuleLongClick
from module.atom.ocr import RuleOcr
from tasks.base_task import BaseTask
from tasks.Component.SwitchSoul.assets import SwitchSoulAssets
from tasks.Component.SwitchSoul.audio_download import AudioDownloadPrompt
from module.exception import ScriptError
from module.logger import logger


def switch_parser(switch_str: str) -> tuple:
    switch_list = switch_str.replace('，', ',').split(',')
    if len(switch_list) != 2:
        raise ValueError('Switch_str must be 2 length')
    return int(switch_list[0]), int(switch_list[1])


class SwitchSoul(BaseTask, SwitchSoulAssets, AudioDownloadPrompt):

    def run_switch_soul(self, target: tuple | list[tuple] | str):
        """
        保证在式神录的界面
        :return:
        """
        self._last_quick_loadout = None
        if isinstance(target, str):
            try:
                target = switch_parser(target)
            except ValueError:
                logger.error('[切换御魂] 御魂切换配置错误')
                return
        self.click_preset()
        self.switch_souls(target)

    def click_preset(self) -> None:
        """
        点击预设
        :return:
        """
        while 1:
            self.screenshot()
            self.dismiss_audio_download()
            if self.appear(self.I_SOU_SWITCH_1):
                break
            if self.appear(self.I_SOU_SWITCH_2):
                break
            if self.appear(self.I_SOU_SWITCH_3):
                break
            if self.appear(self.I_SOU_SWITCH_4):
                break
            if self.appear(self._bottom_switch_rule(0)):
                break
            if self.appear(self.I_SOU_TEAM_PRESENT):
                break
            if self.appear_then_click(self.I_SOUL_PRESET, interval=2):
                continue
        logger.info('[切换御魂] 在御魂界面点击预设')

    def _consume_switch_sure(self) -> None:
        """点掉御魂切换确认框, 直到它消失(顺便处理阻断勾选)。"""
        while 1:
            self.click(self.I_SOU_SWITCH_SURE, 3)
            self.screenshot()
            if self.appear_then_click(self.I_CHECK_BLOCK, 3):
                continue
            if not self.appear(self.I_SOU_SWITCH_SURE):
                break

    def _wait_and_consume_switch_sure(self, attempts: int = 3, delay: float = 0.6) -> bool:
        """
        等待确认框出现并点掉。

        确认框通常在选中队伍约 1 秒后才弹出; 不等它就会出现
        「切完御魂返回时被弹窗挡住、goto_page 反复失败」的问题。

        :return: True 表示等到并处理了确认框, False 表示等待期内没有出现。
        """
        for _ in range(attempts):
            sleep(delay)
            self.screenshot()
            if self.appear(self.I_SOU_SWITCH_SURE):
                self._consume_switch_sure()
                return True
        return False

    def _bottom_switch_rule(self, slot: int):
        """底部三行沿用当前式神录皮肤的按钮，单独设置搜索区，保留顶部原规则。"""
        template = (self.I_SOU_SWITCH_2, self.I_SOU_SWITCH_3, self.I_SOU_SWITCH_1)[slot]
        rule = copy(template)
        y = (208, 359, 510)[slot]
        w, h = template.roi_front[2:]
        rule.roi_front = [990 - w // 2, y - h // 2, w, h]
        rule.roi_back = (955, y - 32, 72, 64)
        return rule

    def _scroll_to_numbered_team(self, team: int):
        """从顶部按相邻页重叠的队名计数，停稳后按实际队伍总数定位底部三行。"""
        seen = []
        previous = None
        for _ in range(12):
            results = self.O_SS_TEAM_NAME.detect_and_ocr(self.device.image)
            rows = sorted((int(item.box[0, 1]), item.ocr_text.strip()) for item in results)
            names = [name for _, name in rows]
            if not names or not all(names) or len(set(names)) != len(names):
                raise ScriptError('[切换御魂] 队伍列表无法辨认或队名重复，取消切换')
            if previous and names == [name for _, name in previous] and all(
                    abs(a[0] - b[0]) <= 5 for a, b in zip(previous, rows)):
                if len(seen) < team or len(names) < 3 or seen[-3:] != names[-3:]:
                    raise ScriptError(f'[切换御魂] 无法确认第 {team} 队所在位置，取消切换')
                return self._bottom_switch_rule(team - len(seen) + 2)

            if not seen:
                seen = names
            else:
                overlap = next((n for n in range(min(len(seen), len(names)), 0, -1)
                                if seen[-n:] == names[:n]), 0)
                if not overlap and not (len(seen) == 4 and len(names) == 3):
                    raise ScriptError('[切换御魂] 翻页时队伍顺序不连续，取消切换')
                seen.extend(names[overlap:])
            if len(seen) > 7 or len(set(seen)) != len(seen):
                raise ScriptError('[切换御魂] 队伍数量或顺序异常，取消切换')
            previous = rows
            self.swipe(self.S_SS_TEAM_SWIPE_UP)
            sleep(0.7)
            self.screenshot()
        raise ScriptError('[切换御魂] 队伍列表未能稳定到底，取消切换')

    def switch_soul_one(self, group: int, team: int) -> None:
        """按编号切换第 1～8 组的第 1～7 队御魂预设。"""
        if not 1 <= group <= 8:
            raise ValueError(f'切换御魂的分组号必须在[1-8]之间, 当前为{group}')
        if not 1 <= team <= 7:
            raise ValueError(f'切换御魂的队伍号必须在[1-7]之间, 当前为{team}')

        previous = None
        for _ in range(12):
            self.screenshot()
            groups = [item.ocr_text for item in self.O_SS_GROUP_NAME.detect_and_ocr(self.device.image)]
            if groups and groups == previous:
                break
            previous = groups
            self.swipe(self.S_SS_GROUP_SWIPE_UP)
            sleep(0.5)
        else:
            raise ScriptError('[切换御魂] 未能确认分组列表已回到顶部')

        target_click = getattr(self, f'C_SOU_GROUP_{group}')
        for _ in range(2):
            self.click(target_click)
            sleep(0.5)

        # 同一分组可能保留上次的滚动位置，先确认顶部的按钮再按序号定位。
        for _ in range(6):
            self.screenshot()
            if self.appear(self.I_SOU_SWITCH_1) or self.appear(self.I_SOU_SWITCH_2):
                break
            self.swipe(self.S_SS_TEAM_SWIPE_DOWN)
            sleep(0.7)
        else:
            raise ScriptError('[切换御魂] 未能确认队伍列表已回到顶部')

        target = getattr(self, f'I_SOU_SWITCH_{team}') if team <= 4 else self._scroll_to_numbered_team(team)
        for _ in range(3):
            sleep(0.8)
            self.screenshot()
            if self.appear(self.I_SOU_SWITCH_SURE):
                self._consume_switch_sure()
                continue
            if self.appear_then_click(target, interval=3):
                break
        else:
            raise ScriptError(f'[切换御魂] 未找到第 {group} 组第 {team} 队的切换按钮')
        # 保留本机延迟确认流程，切换后弹窗有时需要约 1 秒才会出现。
        self._wait_and_consume_switch_sure()
        self.ui_click_until_disappear(self.I_SOU_SWITCH_SURE)
        logger.info(f'[切换御魂] 已点击御魂分组 {group} 队伍 {team}')

    def switch_souls(self, target: tuple or list[tuple]) -> None:
        """
        切换御魂
        :param target: [(1, 1), (2, 2), (3, 3), (4, 4)]  或者是单独的一个元组(4, 4) 第一个是组, 第二个是队伍
        :return:
        """
        if isinstance(target, tuple):
            target = [target]
        for group, team in target:
            group = int(group)
            team = int(team)
            self.switch_soul_one(group, team)

    def exit_shikigami_records(self) -> None:
        """
        退出式神录的界面
        :return:
        """
        while 1:
            self.screenshot()
            if not self.appear(self.I_SOU_CHECK_IN):
                break
            if self.appear_then_click(self.I_RECORD_SOUL_BACK, interval=3.5):
                continue
        logger.info('[切换御魂] 退出式神录')

    def run_switch_soul_by_name(self, groupName, teamName):
        """
        保证在式神录的界面
        :return:
        """
        if isinstance(groupName, str) and isinstance(teamName, str):
            self._last_quick_loadout = None
            self.click_preset()
            self.switch_soul_by_name(groupName, teamName)

    def switch_soul_by_name(self, groupName, teamName):
        """
        保证在式神录的界面
        :return:
        """
        logger.hr('按名称切换御魂')
        # 滑动至分组最上层
        last_group_text = ''
        while 1:
            self.screenshot()
            compare1 = self.O_SS_GROUP_NAME.detect_and_ocr(self.device.image)
            now_group_text = str([result.ocr_text for result in compare1])
            if now_group_text == last_group_text:
                break
            self.swipe(self.S_SS_GROUP_SWIPE_UP, 2)
            sleep(2.5)
            last_group_text = now_group_text
        logger.info('[切换御魂] 滑动到分组列表顶部')

        # 判断有无目标分组
        while 1:
            self.screenshot()
            # 获取当前分组名
            results = self.O_SS_GROUP_NAME.detect_and_ocr(self.device.image)
            text1 = [result.ocr_text for result in results]
            # 判断当前分组有无目标分组
            result = set(text1).intersection({groupName})
            # 有则跳出检测
            if result and len(result) > 0:
                break
            self.swipe(self.S_SS_GROUP_SWIPE_DOWN)
            sleep(1.5)
        logger.info('[切换御魂] 向下滑动查找目标分组')

        # 选中分组
        while 1:
            self.screenshot()
            self.O_SS_GROUP_NAME.keyword = groupName
            if self.ocr_appear_click(self.O_SS_GROUP_NAME):
                break
        logger.info(f'[切换御魂] 选择分组 {groupName}')

        # 滑动至阵容最上层
        last_team_text = ''
        while 1:
            self.screenshot()
            compare1 = self.O_SS_TEAM_NAME.detect_and_ocr(self.device.image)
            now_team_text = str([result.ocr_text for result in compare1])
            # 向上滑动
            if now_team_text == last_team_text:
                break
            self.swipe(self.S_SS_TEAM_SWIPE_DOWN, 1.5)
            sleep(2)
            last_team_text = now_team_text
        logger.info('[切换御魂] 滑动到队伍列表顶部')

        # 判断当前分组有无目标阵容
        while 1:
            self.screenshot()
            # 获取当前阵容名
            results = self.O_SS_TEAM_NAME.detect_and_ocr(self.device.image)
            text1 = [result.ocr_text for result in results]
            # 判断当前分组有无目标阵容
            result = set(text1).intersection({teamName})
            # 有则跳出检测
            if result and len(result) > 0:
                break
            self.swipe(self.S_SS_TEAM_SWIPE_UP, 0.3)
        logger.info('[切换御魂] 向上滑动查找目标队伍')

        # 选中分组
        logger.info(f'[切换御魂] 选择队伍 {teamName}')
        # 切换御魂
        cnt_click: int = 0
        self.O_SS_TEAM_NAME.keyword = teamName
        while 1:
            self.screenshot()
            if cnt_click >= 4:
                break
            if self.appear_then_click(self.I_SOU_SWITCH_SURE, interval=0.8):
                continue
            if self.ocr_appear_click_by_rule(self.O_SS_TEAM_NAME, self.I_SOU_CLICK_PRESENT, interval=1.5):
                cnt_click += 1
                continue
        logger.info(f'[切换御魂] 切换御魂分组 {groupName} 队伍 {teamName}')

    def ocr_appear_click_by_rule(self,
                                 target: RuleOcr,
                                 action: Union[RuleClick, RuleLongClick] = None,
                                 interval: float = None,
                                 duration: float = None) -> bool:
        """
        ocr识别目标，如果目标存在，则触发动作
        :param target:
        :param action:
        :param interval:
        :param duration:
        :return:
        """
        appear = self.ocr_appear(target, interval)

        if not appear:
            return False

        x1, y1 = target.coord()
        x, y = action.coord()

        self.device.click(x=x, y=y1, control_name=target.name)
        return True


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    s = SwitchSoul(c, d)

    s.click_preset()
    # s.switch_soul_one(4, 1)
    # s.switch_soul_by_name('契灵', '茨球')
    s.switch_soul_by_name('默认分组', '队伍5')
