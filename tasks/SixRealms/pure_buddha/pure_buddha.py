"""净佛刹路线参考 kongdr418/OnmyojiAutoScript 的 4b351936，使用本地六道战斗与导航接口。"""
import time

from module.exception import GameStuckError
from module.logger import logger
from tasks.GameUi.default_pages import reward_random_click
from tasks.SixRealms.page import handle_sr_confirm_tip, handle_sr_purchase_tip
from tasks.SixRealms.pure_buddha import page as pages
from tasks.SixRealms.pure_buddha.base_pure_buddha import BasePureBuddha


class PureBuddha(BasePureBuddha):
    """优先走非战斗岛屿，尽快挑战破魔伏诛首领。"""

    def _default_detect_categories(self) -> set[str]:
        return super()._default_detect_categories() | {'six_realms', 'pure_buddha'}

    def _detect_pb_page(self, in_realm: bool):
        if not in_realm:
            return self.get_current_page()
        # 切图时不把庭院或探索误判为离开净佛刹。
        return self.detect_page_in('pure_buddha', pages.page_pure_buddha_realm,
                                   pages.page_battle_prepare, pages.page_battle,
                                   pages.page_battle_result, pages.page_reward, pages.page_sr_open_store,
                                   include_global=False)

    def run(self):
        self.before_run()
        logger.hr('Pure Buddha', 1)
        handlers = {
            pages.page_pb_prepare: lambda: self.goto_page(pages.page_pb_main),
            pages.page_pb_main: self.run_on_pb_main,
            pages.page_pb_shop_land: self._leave_island,
            pages.page_pb_temper_land: self._leave_island,
            pages.page_pb_mistery_land: self.run_on_pb_mistery_land,
            pages.page_pb_chaos_land: self.run_on_pb_chaos,
            pages.page_pb_battle_land: self.run_on_pb_battle,
            pages.page_pb_challenge: lambda: self._enter_and_run_battle('normal'),
            pages.page_sr_open_store: self._leave_island,
        }
        in_realm = boss_finished = resumed = False
        last_page = None
        since = time.monotonic()
        while time.monotonic() - since < 45:
            self.screenshot()
            page = self._detect_pb_page(in_realm)
            if page is None:
                time.sleep(0.4)
                continue
            if page != last_page:
                last_page, since = page, time.monotonic()
            if page == pages.page_pure_buddha_realm:
                if boss_finished or resumed:
                    logger.info('[六道-净佛刹] 已返回净佛刹入口，本轮结束')
                    return
                if in_realm:
                    raise GameStuckError('[六道-净佛刹] 未确认首领结算，已意外返回入口')
                self.run_on_pb()
                continue
            if page in (pages.page_battle_prepare, pages.page_battle, pages.page_battle_result):
                # 接管时已在战斗中，跳过挑战页锁队和点击挑战，避免等待不存在的按钮。
                in_realm = resumed = True
                self.run_general_battle(battle_key='resume', exit_matcher=pages.pb_battle_exit)
                since = time.monotonic()
            elif page == pages.page_reward:
                # 任务交接时可能残留别处的奖励页。局内普通奖励也不能当作首领结算。
                if not in_realm:
                    resumed = True
                if not handle_sr_confirm_tip(self):
                    self.click(reward_random_click(), interval=1.2)
            elif page == pages.page_pb_boss:
                in_realm = True
                if not boss_finished:
                    boss_finished = self._enter_and_run_battle('boss')
                    if boss_finished:
                        since = time.monotonic()
                else:
                    time.sleep(0.4)
            elif page in handlers:
                in_realm = True
                resumed = False
                if handlers[page]():
                    # 战斗有独立超时，返回后重新计量页面停滞时间。
                    since = time.monotonic()
            else:
                resumed = False
                self.goto_page(pages.page_pure_buddha_realm)
        raise GameStuckError(f'[六道-净佛刹] 页面长时间未推进，上一页为 {last_page}')

    def run_on_pb(self):
        """有未完进度时优先继续，避免误开新局。"""
        if self.appear(self.I_PB_CONTINUE):
            self.click(self.I_PB_CONTINUE, interval=1)
        else:
            self.appear_then_click(self.I_PB_START, interval=1)

    def run_on_pb_main(self):
        self.choose_and_enter_island([self.I_PB_LAND_TEMPER, self.I_PB_LAND_SHOP, self.I_PB_LAND_MYSTERY,
                                      self.I_PB_LAND_CHAOS, self.I_PB_LAND_FIRE])

    def _leave_island(self):
        """回合用完时会直接进入首领页。"""
        self.goto_page(pages.page_pb_main, accepted_pages=(pages.page_pb_boss,))

    def run_on_pb_mistery_land(self):
        """神秘之屿仅仿造大妖威势，按钮或技能缺失时直接离开。"""
        if (not self.config.model.six_realms.six_realms_gate.pb_mistery_imitate_enable
                or not self.appear(self.I_PB_MISTERY_IMITATE)
                or not self.appear_then_click(self.I_PB_MISTERY_SKILL_POWER, interval=1)):
            self._leave_island()
            return
        attempts = 0
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_MISTERY_IMITATE_SUCCESS):
                self.click(reward_random_click(), interval=1.5)
                break
            if self.match_page_once(pages.page_pb_main) or self.match_page_once(pages.page_pb_boss):
                return
            if handle_sr_purchase_tip(self) or self.click_ui_confirm(interval=1.5):
                continue
            if attempts >= 3:
                break
            if self.appear_then_click(self.I_PB_MISTERY_IMITATE, interval=2.5):
                attempts += 1
        self._leave_island()

    def _enter_and_run_battle(self, battle_key: str) -> bool:
        """返回是否实际进入过战斗。胜负交给通用结算处理，回到入口后再计次。"""
        boss = battle_key == 'boss'
        if not self.appear(self.I_PB_BATTLE_FIRE):
            return False
        if not self.enter_battle(self.I_PB_BATTLE_FIRE, boss_unlock=self.I_BOSS_TEAM_UNLOCK if boss else None):
            return False
        self._marked = False
        if not boss and self.get_current_page() == pages.page_battle:
            self._mark_once(battle_key)
        self.run_general_battle(battle_key=battle_key,
                                exit_matcher=pages.page_pure_buddha_realm if boss else pages.pb_battle_exit)
        return True

    def run_on_pb_chaos(self):
        """混沌之屿遇宝匣直接离开，遇精英才挑战。"""
        if not self.appear(self.I_PB_ELITE_FLAG):
            self._leave_island()
            return
        if self.ui_click_until_appear_or_timeout(self.C_NPC_FIRE_CENTER, self.I_PB_BATTLE_FIRE,
                                                 interval=0.8, timeout=6):
            return self._enter_and_run_battle('elite')

    def run_on_pb_battle(self):
        if self.ui_click_until_appear_or_timeout(self.C_NPC_FIRE_RIGHT, self.I_PB_BATTLE_FIRE,
                                                 interval=0.8, timeout=6):
            return self._enter_and_run_battle('normal')
