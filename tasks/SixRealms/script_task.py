# This Python file uses the following encoding: utf-8
# @author AzurTian
from cached_property import cached_property
from datetime import datetime, timedelta

from pathlib import Path
from module.exception import TaskEnd
from tasks.Component.SwitchSoul.switch_soul_config import SwitchSoulConfig
from tasks.GameUi.navigator import GameUi

from tasks.SixRealms.config import SixRealmsType, SixRealms
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.GameUi.page import page_main, page_shikigami_records
from module.logger import logger
from tasks.SixRealms.moon_sea.moon_sea import MoonSea, MoonSeaExhausted
from tasks.SixRealms.peacock_kingdom.peacock_kingdom import PeacockKingdom
from tasks.SixRealms.pure_buddha.pure_buddha import PureBuddha


class ScriptTask(GameUi, SwitchSoul):
    switched_soul = False

    @cached_property
    def moon_sea(self) -> MoonSea:
        return MoonSea(self.config, self.device)

    @cached_property
    def peacock_kingdom(self) -> PeacockKingdom:
        return PeacockKingdom(self.config, self.device)

    @cached_property
    def pure_buddha(self) -> PureBuddha:
        return PureBuddha(self.config, self.device)

    def run(self):
        _config = self.config.model.six_realms
        gate = _config.six_realms_gate
        # 只有月之海读取入场页的双倍剩余次数，其他模式始终按设置的次数执行。
        use_double_quota = gate.six_realms_type == SixRealmsType.MOON_SEA and gate.double_rewards_only
        cnt = 0
        while True:
            if not use_double_quota and cnt >= gate.limit_count:
                logger.info('[六道] 次数已用完，退出')
                break
            if datetime.now() - self.start_time >= _config.six_realms_gate.limit_time_v:
                logger.info('[六道] 时间已用完，退出')
                break
            match _config.six_realms_gate.six_realms_type:
                case SixRealmsType.MOON_SEA:
                    self.switch_current_soul(_config.switch_soul_config)
                    try:
                        self.moon_sea.run()
                    except MoonSeaExhausted:
                        logger.info('[六道] 月之海双倍奖励已耗尽，保留进度提前收尾')
                        break
                case SixRealmsType.PEACOCK_KINGDOM:
                    self.switch_current_soul(_config.pk_switch_soul_conf)
                    self.peacock_kingdom.run()
                case SixRealmsType.PURE_BUDDHA:
                    self.switch_current_soul(_config.pb_switch_soul_conf)
                    self.pure_buddha.run()
                case _:
                    raise ValueError(f'Invalid six_realms_type {_config.six_realms_gate.six_realms_type}')
            cnt += 1
        self.finish_task_navigation()
        self.set_next_run('SixRealms', success=True, finish=True)
        raise TaskEnd

    def switch_current_soul(self, switch_soul_config: SwitchSoulConfig):
        """切换当前六道御魂"""
        if self.switched_soul:
            return
        if switch_soul_config.enable:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(switch_soul_config.switch_group_team)
        if switch_soul_config.enable_switch_by_name:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul_by_name(switch_soul_config.group_name, switch_soul_config.team_name)
        self.switched_soul = True


if __name__ == '__main__':
    path = Path(r'D:\dev\OnmyojiAutoScript\tasks\SixRealms\moon_sea\ms')

    for file in path.iterdir():
        # 只处理文件，并且文件名以 gate1_ 开头
        if file.is_file() and file.name.startswith('gate1_'):
            new_name = 'ms_' + file.name[len('gate1_'):]
            new_path = file.with_name(new_name)

            print(f'{file.name} -> {new_name}')
            file.rename(new_path)

