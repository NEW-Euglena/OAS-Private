# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from pydantic import BaseModel, Field
from datetime import time
from tasks.Component.SwitchOnmyoji.config import Onmyoji

from tasks.Component.config_scheduler import Scheduler
from tasks.Component.config_base import ConfigBase, Time
from tasks.Component.GeneralBattle.config_general_battle import GreenMarkType
from enum import Enum
from tasks.Component.SwitchSoul.switch_soul_config import SwitchSoulConfig


class DuelWeekday(str, Enum):
    Monday = "星期一"
    Tuesday = "星期二"
    Wednesday = "星期三"
    Thursday = "星期四"
    Friday = "星期五"
    Saturday = "星期六"
    Sunday = "星期日"

    def to_index(self) -> int:
        return list(DuelWeekday).index(self)


class DuelConfig(ConfigBase):
    # 是否切换阴阳师
    switch_enabled: bool = Field(default=True, description='是否切换阴阳师')
    # 切换阴阳师
    switch_onmyoji: Onmyoji = Field(default=Onmyoji.YORIMITSU, description='切换阴阳师')
    # 一键切换斗技御魂
    switch_all_soul: bool = Field(default=False, description='switch_all_soul_help')
    # 限制时间
    limit_time: Time = Field(default=Time(minute=30), description='limit_time_help')
    matchmaking_timeout_seconds: int = Field(
        default=60, ge=10, le=300, title='单次匹配时限（秒）',
        description='等待 10 至 300 秒后复核取消按钮，确认已回到大厅才重新匹配。'
    )
    # 目标分数
    target_score: int = Field(default=2000, description='target_score_help')
    # 达到目标分数后，下次运行安排到下周指定时刻
    score_next_week: bool = Field(default=False, description='score_next_week_help')
    # 下周运行的星期
    score_next_week_day: DuelWeekday = Field(default=DuelWeekday.Monday, description='score_next_week_day_help')
    # 下周运行的时刻
    score_next_week_time: Time = Field(default=Time(hour=9, minute=0), description='score_next_week_time_help')
    # 刷满荣誉就退出
    honor_full_exit: bool = Field(default=False, description='honor_full_exit_help')
    # 是否开启绿标
    green_enable: bool = Field(default=False, description='green_enable_help')
    # 选哪一个绿标
    green_mark: GreenMarkType = Field(default=GreenMarkType.GREEN_LEFT1, description='green_mark_help')


class DuelCelebConfig(ConfigBase):
    # 是否开启名仕战斗
    celeb_battle: bool = Field(default=False, description='是否开启名仕战斗')
    practice_test: bool = Field(
        default=False, title='仅练习禁选模式', description='允许在斗技时段外练习。找不到练习入口就结束，绝不进入正式匹配。'
    )
    celeb_star: int = Field(
        default=0, ge=0, title='名仕星数目标', description='名仕阶段按星数停止。填 0 沿用原有分数目标，正数优先于目标分数。'
    )
    ban_name: str = Field(
        default='', title='名仕禁选核对',
        description='留空跳过。单个名称默认第五手，也可填“位置,名称”或按一至五手顺序填写五个名称，逗号分隔。'
    )
    initial_score: int = Field(default=3800, description='设置初始斗技分值默认为8颗星之后每赢一场加100输一场减100')


class Duel(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    duel_config: DuelConfig = Field(default_factory=DuelConfig)
    duel_celeb_config: DuelCelebConfig = Field(default_factory=DuelCelebConfig)
    switch_soul: SwitchSoulConfig = Field(default_factory=SwitchSoulConfig)
