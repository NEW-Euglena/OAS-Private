import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from module.config.config_model import ConfigModel
from module.config.utils import convert_to_underscore, read_file, write_file
from module.exception import TaskEnd
from module.logger import logger
from tasks.Component.SwitchAccount.switch_account import SwitchAccount
from tasks.CustomTask.config import TASK_TYPES
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main
from tasks.MetaDemon.config import MetaDemonMode


PROGRESS_DIR = Path('config/tmp_custom_task')


def resume_index(path, signature, count):
    """只接受与当前任务链完全一致的未完成进度。"""
    if not path.exists():
        return 0
    try:
        saved = read_file(str(path))
    except ValueError:
        saved = None
    if isinstance(saved, dict) and saved.get('signature') == signature:
        index = saved.get('next_index')
        if type(index) is int and 0 < index < count:
            return index
    logger.info('自定义任务链已变更或断点无效，从头开始')
    path.unlink(missing_ok=True)
    return 0


class CustomTaskSwitchAccount(SwitchAccount):
    def switch_character(self, characterName: str):
        if not characterName.strip():
            return False
        return super().switch_character(characterName)


class EntryModel(ConfigModel):
    def save(self):
        return None


class EntryConfig:
    """Provide a private task configuration and capture its scheduling outcome."""

    cooperation_runtime = None

    def __init__(self, config, entry, settings):
        self._config = config
        self.task = convert_to_underscore(entry.type)
        snapshot = config.model.model_copy(deep=True)
        fields = vars(snapshot).copy()
        if entry.type != 'AccountSwitch':
            fields[self.task] = settings
        self.model = EntryModel.model_construct(**fields)
        self._cooperation_peers = {}
        self.success = None

    def __getattr__(self, name):
        if name in type(self.model).model_fields:
            return getattr(self.model, name)
        return getattr(self._config, name)

    def task_delay(self, task, *, success=None, **kwargs):
        if convert_to_underscore(task) == self.task:
            self.success = success
        else:
            logger.info(f'自定义任务忽略子任务的额外调度：{task}')

    def task_call(self, task=None, **kwargs):
        logger.info(f'自定义任务忽略子任务的调度请求：{task}')

    def save(self):
        # Changes made by existing task implementations are local to this run.
        return None


class ScriptTask(GameUi):
    @staticmethod
    def entry_error(entry):
        settings = entry.task_model()
        if entry.type == 'AccountSwitch':
            account = settings.account
            if not all(value.strip() for value in (account.account, account.svr)):
                return '账号切换需要填写目标账号和服务器，登录角色名可留空'
        invite = getattr(settings, 'invite_config', None)
        if ((invite and getattr(invite, 'cooperation_script', ''))
                or (entry.type == 'MetaDemon' and MetaDemonMode.BOSS_ASSIST in settings.meta_demon_config.mode)):
            return '编组条目暂不支持跨脚本协同，请通过独立任务执行'
        return None

    def run(self):
        entries = [entry.model_copy(deep=True) for entry in self.config.model.custom_task.entries]
        # 仅保存条目顺序和参数的摘要，不写入账号、区服等配置内容。
        path = PROGRESS_DIR / f'{Path(self.config.config_name).name}.json'
        data = [entry.model_dump(mode='json') for entry in entries]
        signature = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        start = resume_index(path, signature, len(entries))
        success = bool(entries)
        if not entries:
            logger.info('自定义任务列表为空')
        for index, entry in enumerate(entries, 1):
            error = self.entry_error(entry)
            if error:
                logger.warning(f'自定义任务第 {index} 项：{error}')
                self.set_next_run('CustomTask', success=False, finish=True)
                raise TaskEnd
        pending = list(range(start, len(entries)))
        if start:
            logger.info(f'自定义任务从第 {start + 1} 项续跑')
            if entries[start].type != 'AccountSwitch':
                # 中断期间可能切过账号，只恢复最近一次明确指定的账号。
                for previous in reversed(range(start)):
                    if entries[previous].type == 'AccountSwitch':
                        pending.insert(0, previous)
                        break
        for offset in pending:
            index, entry = offset + 1, entries[offset]
            label = TASK_TYPES[entry.type][0]
            logger.hr(f'自定义任务 {index}/{len(entries)}：{label}', 2)
            self.device.stuck_record_clear()
            self.device.click_record_clear()
            if not self.run_entry(entry):
                logger.warning(f'自定义任务第 {index} 项（{label}）未完成，停止本轮')
                success = False
                break
            if offset < start:
                continue  # 恢复账号不改变断点
            if index == len(entries):
                path.unlink(missing_ok=True)
            else:
                write_file(str(path), {'signature': signature, 'next_index': index})
        self.set_next_run('CustomTask', success=success, finish=True)
        self.goto_page(page_main, skip_first_screenshot=False)
        raise TaskEnd

    def run_entry(self, entry):
        error = self.entry_error(entry)
        if error:
            logger.warning(error)
            return False
        settings = entry.task_model()
        config = EntryConfig(self.config, entry, settings)
        if entry.type == 'AccountSwitch':
            account = settings.account
            return CustomTaskSwitchAccount(config, self.device, account).switchAccount()
        runner = import_module(f'tasks.{entry.type}.script_task').ScriptTask(config, self.device)
        runner._battle_cooperation_prepared = True
        try:
            result = runner.run()
        except TaskEnd:
            # 本地部分任务失败时也抛 TaskEnd，必须以子任务写回的调度结果为准；
            # 未写调度结果的任务（如探索）视为正常结束。
            return config.success is not False
        return config.success is True if config.success is not None else result is not False
