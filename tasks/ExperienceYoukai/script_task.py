# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey

from time import monotonic

from module.atom.click import RuleClick
from module.exception import GameStuckError, RequestHumanTakeover, TaskEnd
from module.logger import logger
from module.base.timer import Timer
import tasks.GameUi.page as pages

from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_team, page_shikigami_records
from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.Component.GeneralRoom.general_room import GeneralRoom
from tasks.Component.GeneralInvite.general_invite import GeneralInvite
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.ExperienceYoukai.assets import ExperienceYoukaiAssets


class ScriptTask(GameUi, GeneralBattle, GeneralRoom, GeneralInvite, SwitchSoul, ExperienceYoukaiAssets):

    _entering_team = False
    _guide_created = False
    _room_deadline = None

    def screenshot(self):
        """只在进入组队页时接管新手引导，等待建房和开战也有总时限。"""
        while True:
            if self._room_deadline is not None and monotonic() >= self._room_deadline:
                raise GameStuckError('[经验妖怪] 选择副本、建房或开战超时')
            image = super().screenshot()
            if not self._entering_team:
                return image
            if self.appear(self.I_FIRST_TEAM_DIALOG):
                self.click(self.C_FIRST_TEAM_DIALOG_DISMISS, interval=1)
                continue
            if not self.appear(self.I_FIRST_TEAM_PAGE):
                return image
            if self.appear(self.I_FIRST_TEAM_CREATE_GUIDE):
                if self.click(self.C_FIRST_TEAM_CREATE, interval=1):
                    self._guide_created = True
                continue
            if self.appear(self.I_FIRST_TEAM_GUIDE):
                x, y, _, _ = self.I_FIRST_TEAM_GUIDE.roi_front
                tip = (x + 1, y + 1, 6, 6)
                self.click(RuleClick(roi_front=tip, roi_back=tip, name='first_team_guide_tip'), interval=1)
                continue
            return image

    def _guide_room_open(self):
        return self._guide_created and (self.appear(self.I_CREATE_ENSURE) or self.appear(self.I_CREATE_ENSURE_2))

    def before_run(self):
        page_battle_result = self.navigator.resolve_page(pages.page_battle_result)
        page_battle_result.recognizer = pages.any_of(self.I_EXP_WIN, page_battle_result.recognizer)
        team = self.navigator.resolve_page(page_team)
        team.recognizer = pages.any_of(team.recognizer, self._guide_room_open,
                                       pages.all_of(self.I_FIRST_TEAM_PAGE, self.I_CREATE_ROOM))

    def _start_challenge(self) -> bool:
        """只在已选中经验妖怪或确实由新手引导建房后确认。"""
        self._guide_created = False
        self._entering_team = True
        try:
            self.goto_page(page_team)
        finally:
            self._entering_team = False
        if self._guide_created:
            confirmed = self._guide_room_open()
            self._guide_created = False
            if not confirmed:
                return False
        elif not self.check_zones('经验妖怪') or not self.create_room():
            return False
        if not self.ensure_public() or not self.create_ensure():
            return False
        wait_timer = Timer(50).start()
        while True:
            self.screenshot()
            if not self.is_in_room(False):
                if wait_timer.reached():
                    logger.warning('[经验妖怪] 建房后未识别到房间')
                    return False
                continue
            if wait_timer.reached():
                logger.info('[经验妖怪] 等待队友超时，开始挑战')
            elif self.appear(self.I_ADD_5_1):
                continue
            # 通用开战方法正常点击后返回 None，只有明确拒绝开战时返回 False。
            return self.click_fire() is not False

    def run(self):
        self.run_challenges()
        self.set_next_run(task='ExperienceYoukai', success=True, finish=False)
        raise TaskEnd('ExperienceYoukai')

    def run_challenges(self, completed=0, on_settled=None) -> bool:
        """复用独立任务的两场挑战。轮换时由调用方逐场保存，不调整独立调度。"""
        self.before_run()
        # 切换御魂
        if self.config.experience_youkai.switch_soul.enable:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(self.config.experience_youkai.switch_soul.switch_group_team)

        if self.config.experience_youkai.switch_soul.enable_switch_by_name:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul_by_name(self.config.experience_youkai.switch_soul.group_name,
                                         self.config.experience_youkai.switch_soul.team_name)

        # 开启加成
        con = self.config.experience_youkai.experience_youkai
        buffs = []
        try:
            if con.buff_exp_50_click or con.buff_exp_100_click:
                self.goto_page(page_main)
                if self.open_buff():
                    try:
                        if con.buff_exp_50_click and self.exp_50():
                            buffs.append(self.exp_50)
                        if con.buff_exp_100_click and self.exp_100():
                            buffs.append(self.exp_100)
                    finally:
                        self.close_buff()
            for number in range(completed + 1, 3):
                self._room_deadline = monotonic() + 120
                try:
                    started = self._start_challenge()
                finally:
                    self._room_deadline = None
                if not started:
                    logger.warning('[经验妖怪] 未确认进入挑战，已结算 %d 场', number - 1)
                    break
                # 通用战斗正常返回胜负都已结算，抛出异常时不能推进进度。
                self.run_general_battle()
                completed = number
                if on_settled is not None:
                    on_settled(number)
        except RequestHumanTakeover:
            raise
        except Exception:
            if buffs:
                self.experience_exit(buffs)
            raise
        self.experience_exit(buffs)
        return completed == 2

    def experience_exit(self, buffs):
        self.finish_task_navigation(force_courtyard=bool(buffs))
        if buffs and self.open_buff():
            try:
                for switch in buffs:
                    switch(False)
            finally:
                self.close_buff()


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)
    t.screenshot()

    t.run()
