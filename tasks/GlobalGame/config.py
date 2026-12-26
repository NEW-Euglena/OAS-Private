# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from enum import Enum

from pydantic import BaseModel, Field

from tasks.GlobalGame.config_emergency import Emergency
from tasks.Component.Costume.config import CostumeConfig


class Transport(str, Enum):
    TCP = 'TCP'
    SSL_TLS = 'SSL/TLS'


class TeamFlow(BaseModel):
    enable: bool = Field(default=False, description='enable_help')
    broker: str = Field(default='', description='broker_help')
    port: int = Field(default=8883, description='port_help')
    transport: Transport = Field(default=Transport.TCP, description='transport_help')
    ca: str = Field(default='', description='ca_help')
    username: str = Field(default='', description='username_help')
    password: str = Field(default='', description='password_help')


class BattleTaskOverEnum(str, Enum):
    FINISH = 'finish'
    EXIT = 'exit'


class BattleTakeover(BaseModel):
    battle_timeout: int = Field(default=420, description='battle_timeout_global_help', ge=1)
    on_takeover: BattleTaskOverEnum = Field(default=BattleTaskOverEnum.FINISH, description='on_takeover_help')


class OcrDebug(BaseModel):
    save_ocr_log: bool = Field(default=False, title='保存 OCR 调试记录',
                               description='仅在排查误识别时开启。将送入 OCR 的图像和识别结果保存到本地 log/ocr 下，可能包含游戏内个人信息。')
    ocr_log_max_mb: int = Field(default=100, ge=1, le=4096, title='每实例容量上限（MiB）',
                                description='超出时删除最旧的调试图像及对应记录，单条超过上限则跳过。')
    ocr_log_days: int = Field(default=7, ge=1, le=90, title='保留天数',
                              description='脚本启动和运行期间自动清理本实例的过期 OCR 记录，按天数和容量先到的限制执行。')


class GlobalGame(BaseModel):
    emergency: Emergency = Field(default_factory=Emergency)
    costume_config: CostumeConfig = Field(default_factory=CostumeConfig)
    battle: BattleTakeover = Field(default_factory=BattleTakeover)
    team_flow: TeamFlow = Field(default_factory=TeamFlow)
    ocr_debug: OcrDebug = Field(default_factory=OcrDebug)
