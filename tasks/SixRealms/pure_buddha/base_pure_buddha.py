from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralBattle.general_battle import BattleAction, BattleContext
from tasks.SixRealms.moon_sea.base_moon_sea import BaseMoonSea


class BasePureBuddha(BaseMoonSea):
    """复用六道战斗结算，净佛刹单独处理小怪标记和万相之赐。"""

    _marked = False

    def _mark_once(self, battle_key: str):
        if (not self._marked and battle_key in ('elite', 'normal')
                and self.config.model.six_realms.six_realms_gate.pb_mistery_imitate_enable):
            self.click(self.C_PB_CHAOS_MARK)
            self._marked = True

    def _handle_in_battle(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        self._mark_once(context.battle_key)
        return super()._handle_in_battle(context, config)

    def _select_battle_skill(self, context: BattleContext) -> BattleAction:
        """固定选择第四项「万相之赐」，不刷新月之海技能。"""
        if self.appear_then_click(self.I_SELECT_3, interval=1.5):
            context.is_win = True
        return BattleAction.CONTINUE
