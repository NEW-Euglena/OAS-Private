# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import os
from datetime import datetime

from module.config.utils import filepath_config
from module.logger import logger

class ConfigWatcher:
    """
    监视特定配置文件修改的功能。
    它跟踪了初始修改时间,(start_mtime)
    并提供了方法来检查文件是否被修改(should_reload)
    和获取当前修改时间(get_mtime)。
    """
    config_name = 'script'
    start_mtime: int | None = None

    def start_watching(self) -> None:
        self.start_mtime = self.get_mtime()

    def get_mtime(self) -> int:
        """保留文件系统的纳秒修改时间，区分同一秒内的多次写入。"""
        return os.stat(filepath_config(self.config_name)).st_mtime_ns

    def should_reload(self) -> bool:
        mtime = self.get_mtime()
        if mtime == self.start_mtime:
            return False
        logger.info(f'[配置] 配置文件 "{self.config_name}" 已于 {datetime.fromtimestamp(mtime / 1e9)} 修改')
        return True
