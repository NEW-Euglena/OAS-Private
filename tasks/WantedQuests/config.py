# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from cached_property import cached_property
from dataclasses import dataclass
from enum import Enum
from module.atom.image import RuleImage

from pydantic import BaseModel, Field

from tasks.Component.SwitchSoul.switch_soul_config import SwitchSoulConfig
from tasks.Component.config_base import ConfigBase, Time
from tasks.Component.config_scheduler import Scheduler
from typing import List


class WQType(str, Enum):
    """悬赏类型"""
    CHALLENGE = '挑战'
    EXPLORE = '探索'
    SECRET = '秘闻'
    YOKAI = '妖气'

    def __repr__(self):
        return self.value

    @staticmethod
    def contains(type_str: str):
        try:
            WQType(type_str)
            return True
        except ValueError:
            return False


@dataclass(frozen=True)
class WQInfo:
    """悬赏信息"""
    type: WQType    # 悬赏类型
    dest: str       # 目的地(探索第十章/秘闻第七层/...)
    number: int     # 怪物数量
    goto_btn: RuleImage # 前往按钮
    do_num: int     # 执行次数(探索一章节4个怪,需要打12个怪,则执行3次)


class CooperationType(int, Enum):
    """
        用于区分悬赏封印协作类型
    """
    Gold = 1  # 金币协作
    Jade = 2  # 勾玉协作
    Food = 4  # 狗/猫粮协作
    Sushi = 8  # 体力协作

    def __hash__(self):
        return self.value

    def __str__(self):
        return str(self.value)


class CooperationSelectMask(int, Enum):
    """
        掩码,对协作任务进行筛选
    """
    NoInvite = 0  # 不自动邀请
    GoldOnly = 1  # 仅 金币 协作进行邀请
    JadeOnly = 2  # 仅 勾玉 协作进行邀请
    GoldAndJade = 3
    FoodOnly = 4  # 仅 狗/猫粮 协作进行邀请
    GoldAndFood = 5
    JadeAndFood = 6
    GoldAndJadeAndFood = 7
    SushiOnly = 8  # 仅 体力 协作进行邀请
    GoldAndSushi = 9
    JadeAndSushi = 10
    GoldAndJadeAndSushi = 11
    FoodAndSushi = 12
    GoldAndFoodAndSushi = 13
    JadeAndFoodAndSushi = 14
    Any = 15  # 所有协作任务都邀请


class CooperationSelectMaskDescription(str, Enum):
    NoInvite = 'NoInvite'
    GoldOnly = 'GoldOnly'
    JadeOnly = 'JadeOnly'
    GoldAndJade = 'GoldAndJade'
    FoodOnly = 'FoodOnly'
    GoldAndFood = 'GoldAndFood'
    JadeAndFood = 'JadeAndFood'
    GoldAndJadeAndFood = 'GoldAndJadeAndFood'
    SushiOnly = 'SushiOnly'
    GoldAndSushi = 'GoldAndSushi'
    JadeAndSushi = 'JadeAndSushi'
    GoldAndJadeAndSushi = 'GoldAndJadeAndSushi'
    FoodAndSushi = 'FoodAndSushi'
    GoldAndFoodAndSushi = 'GoldAndFoodAndSushi'
    JadeAndFoodAndSushi = 'JadeAndFoodAndSushi'
    Any = 'Any'


class WantedRotate(str, Enum):
    INHERIT = '沿用普通探索'
    ON = '开启'
    OFF = '关闭'


class WantedSoulSource(str, Enum):
    OWN = '悬赏独立配置'
    EXPLORE = '沿用普通探索'
    SECRET = '沿用秘闻'
    ROUTE = '按实际路线'


class LayerLimit(str, Enum):
    """悬赏秘闻从选中的这一层起跳过，番外排在第十层之后。"""
    LAYER_1 = '壹'
    LAYER_2 = '贰'
    LAYER_3 = '叁'
    LAYER_4 = '肆'
    LAYER_5 = '伍'
    LAYER_6 = '陆'
    LAYER_7 = '柒'
    LAYER_8 = '捌'
    LAYER_9 = '玖'
    LAYER_10 = '拾'
    EXTRA = '番外'
    ALL = '无限制'

    def skips(self, dest: str) -> bool:
        if self == LayerLimit.ALL:
            return False
        suffix = dest.strip().removesuffix('层').rstrip()
        digits = str.maketrans('一二三四五六七八九十123456789', '壹贰叁肆伍陆柒捌玖拾壹贰叁肆伍陆柒捌玖')
        suffix = suffix.replace('10', '拾').translate(digits)
        levels = list(LayerLimit)
        return suffix.endswith(tuple(level.value for level in levels[levels.index(self):-1]))


class WantedQuestsConfig(BaseModel):
    wanted_soul_source: WantedSoulSource = Field(
        default=WantedSoulSource.OWN, title='悬赏御魂预设来源',
        description='默认使用悬赏自身的御魂装配。按实际路线时探索和秘闻分别沿用对应任务，挑战用悬赏自己的配置。来源未开启换装时保持现有御魂。')
    wanted_auto_rotate: WantedRotate = Field(
        default=WantedRotate.INHERIT, title='悬赏探索自动候补',
        description='仅影响悬赏的探索路线，开启后自动轮换并补充候补式神。沿用时读取普通探索的轮换设置。')
    before_end: Time = Field(default=Time(0, 0, 0), description='before_end_help')
    invite_friend_name: str = Field(default=str(""), description="invite_friend_name_help")
    cooperation_type: CooperationSelectMaskDescription = Field(default=CooperationSelectMaskDescription.Any,
                                                               description="cooperation_type_help")
    # 找怪优先级  挑战 > 秘闻 > 探索
    battle_priority: str = Field(default='挑战 > 秘闻 > 探索', description='battle_priority_help')
    layer_limit: LayerLimit = Field(
        default=LayerLimit.LAYER_8, title='从哪一层开始跳过秘闻',
        description='从所选层开始跳过秘闻，默认跳过第八层及以上和番外。选“番外”只跳过番外，选“无限制”允许所有层。')
    # 只完成协作任务
    cooperation_only: bool = Field(default=False, description="cooperation_only_help")
    # 忽略任务的任务目标名称（“酒吞童子”等）,多个用逗号“，,"分隔
    unwanted_boss_names: str = Field(default='酒吞童子,阎魔', description='unwanted_boss_name_help')

    @cached_property
    def _wq_type_ordered_list(self) -> List[WQType]:
        from module.logger import logger
        wq_type_ordered_txt = self.battle_priority.replace(' ', '').replace('\n', '')
        if wq_type_ordered_txt == '':
            return [WQType.CHALLENGE, WQType.SECRET, WQType.EXPLORE]
        wq_type_list = []
        for wq_type_txt in wq_type_ordered_txt.split('>'):
            wq_type_txt = wq_type_txt.strip()
            if not WQType.contains(wq_type_txt):
                logger.warning(f'[悬赏] 不支持的悬赏类型: {wq_type_txt}，跳过')
                continue
            wq_type_list.append(WQType(wq_type_txt))
        return wq_type_list


class WantedQuests(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    wanted_quests_config: WantedQuestsConfig = Field(default_factory=WantedQuestsConfig)
    switch_soul_config: SwitchSoulConfig = Field(default_factory=SwitchSoulConfig)
