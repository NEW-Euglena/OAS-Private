# This Python file uses the following encoding: utf-8
# @author runhey
# 脚本进程
# github https://github.com/runhey
import multiprocessing
from asyncio import QueueEmpty, CancelledError, sleep, to_thread
from datetime import datetime
from enum import Enum
from threading import Lock

from module.logger import logger, normalize_log_name
from module.server.log_stats import LogStatsService
from module.server.config_manager import ConfigManager
from module.server.script_websocket import ScriptWSManager

# 脚本进程必须使用全新解释器，避免继承主服务已连接的 ZeroRPC/ZeroMQ context。
# Pipe、Queue 和 Process 必须来自同一个 multiprocessing context。
_SCRIPT_PROCESS_CONTEXT = multiprocessing.get_context("spawn")


class ScriptState(int, Enum):
    INACTIVE = 0
    RUNNING = 1
    WARNING = 2
    UPDATING = 3


class ScriptProcess(ScriptWSManager):

    def __init__(self, config_name: str) -> None:
        super().__init__()
        if config_name not in ConfigManager.all_script_files():
            raise FileNotFoundError(f'{config_name}.json not found')
        self.config_name = config_name  # config_name
        self.log_pipe_out, self.log_pipe_in = _SCRIPT_PROCESS_CONTEXT.Pipe(False)
        self.state_queue = _SCRIPT_PROCESS_CONTEXT.Queue()
        self.state: ScriptState = ScriptState.INACTIVE
        self._process = None
        # HTTP/WebSocket 请求与停机流程在不同线程, 需要锁保证子进程记录的原子性
        self._lifecycle_lock = Lock()

    @staticmethod
    def _extract_log_dedup_key(log: str) -> str | None:
        text = str(log).strip()
        if not text:
            return None
        parts = str(log).split('|', 2)
        if len(parts) != 3:
            return None
        level, timestamp, message = [part.strip() for part in parts]
        if not level or not timestamp or not message:
            return None
        return message

    async def start(self):
        # 先在锁内完成进程操作，再通知前端，避免广播期间收到相反的启停请求。
        with self._lifecycle_lock:
            if self._process is not None and self._process.is_alive():
                logger.warning(f'[脚本进程] 脚本 {self.config_name} 已在运行，忽略重复启动')
                return
            if self._process is not None:
                self._process.join(timeout=0)
                self._process.close()
                self._process = None
            self.state = ScriptState.INACTIVE
            process = _SCRIPT_PROCESS_CONTEXT.Process(
                target=func,
                args=(self.config_name, self.state_queue, self.log_pipe_in,),
                name=self.config_name,
                daemon=True,
            )
            process.start()
            self._process = process
            self.state = ScriptState.RUNNING
        await self.broadcast_state({"state": self.state})

    async def stop(self, *, manual: bool = False):
        await to_thread(self._stop_process, manual)
        await self.broadcast_state({"state": self.state})

    def _stop_process(self, manual: bool):
        with self._lifecycle_lock:
            process = self._process
            if process is None:
                self.state = ScriptState.INACTIVE
                logger.warning(f'[脚本进程] 脚本 {self.config_name} 进程已被移除')
                return
            running = process.is_alive()
            if running:
                process.terminate()
            # 只有确认退出后，才允许关闭句柄、改名或删除对应配置。
            process.join(timeout=3)
            if process.is_alive():
                raise TimeoutError(f'脚本 {self.config_name} 停止超时')
            process.close()
            self._process = None
            self.state = ScriptState.INACTIVE
            if not running:
                logger.warning(f'[脚本进程] 脚本 {self.config_name} 未在运行')
                return
            # 强制终止后子进程没有机会写收尾日志，只在已有的实例日志中追加停止原因。
            now = datetime.now()
            path = LogStatsService._log_path(normalize_log_name(self.config_name), now.date())
            try:
                if path.is_file():
                    status = 'stopped' if manual else 'interrupted'
                    timestamp = now.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
                    with path.open('a', encoding='utf-8') as output:
                        output.write(f'\n{timestamp} | script_process.py:0000 | INFO | '
                                     f'[脚本进程] 调度停止 (result={status})\n')
            except OSError as exc:
                logger.warning(f'[脚本进程] 无法追加停止记录：{exc}')

    async def coroutine_broadcast_state(self):
        try:
            while 1:
                if self.state == ScriptState.INACTIVE:
                    await sleep(1)
                    continue
                await sleep(0.1)
                try:
                    if self.state_queue.empty():
                        await sleep(1)
                        continue
                    data = self.state_queue.get_nowait()
                    if not data:
                        await sleep(0.5)
                        continue
                    if 'state' in data and data['state'] == ScriptState.WARNING:
                        self.state = ScriptState.WARNING
                    await self.broadcast_state(data)
                except QueueEmpty as e:
                    logger.warning(f'[脚本进程] 队列为空 QueueEmpty：{e}')
                    await sleep(0.5)
                    continue
                except Exception as e:
                    logger.error(f'[脚本进程] 错误：{e}')
                    continue
        except CancelledError as e:
            logger.warning(f'[脚本进程] {self.config_name} 状态协程已取消')
            return

    async def coroutine_broadcast_log(self):
        try:
            previous_log_key = None  # 缓存上一条正文日志，用于相邻重复去重
            while 1:
                if self.state == ScriptState.INACTIVE:
                    await sleep(1)
                    continue
                await sleep(0.05)
                try:
                    if not self.log_pipe_out.poll():
                        await sleep(0.3)
                        continue
                    log = self.log_pipe_out.recv()
                    if not str(log).strip():
                        continue
                    current_log_key = self._extract_log_dedup_key(log)
                    if current_log_key is not None:
                        if current_log_key == previous_log_key:
                            continue
                        previous_log_key = current_log_key
                    else:
                        previous_log_key = None
                    await self.broadcast_log(log)
                except EOFError as e:
                    await sleep(0.5)
                    logger.warning(f'[脚本进程] 日志管道已关闭 EOFError：{e}')
                    continue
                except Exception as e:
                    logger.error(f'[脚本进程] 日志异常：{e}')
                    continue
        except CancelledError as e:
            logger.warning(f'[脚本进程] {self.config_name} 日志协程已取消')
            return


def func(config: str, state_queue: multiprocessing.Queue, log_pipe_in) -> None:

    def start_log() -> None:
        try:
            from module.logger import set_file_logger, set_func_logger
            set_file_logger(name=config)
            set_func_logger(log_pipe_in.send)
        except Exception as e:
            logger.exception(f'[脚本进程] 启动日志失败')
            logger.error(f'[脚本进程] 错误：{e}')
            raise
    start_log()
    import time
    try:
        # while 1:
        #     time.sleep(1)
        #     logger.info(f'Script {config} is running')
        #     state_queue.put({"state": ScriptState.RUNNING})
        from script import Script
        script = Script(config_name=config)
        script.state_queue = state_queue
        script.loop()
    except SystemExit as e:
        logger.info(f'[脚本进程] 脚本 {config} 进程退出')
        logger.error(f'[脚本进程] 错误：{e}')
        state_queue.put({"state": ScriptState.WARNING})
        time.sleep(0.1)
        exit(-1)
    except Exception as e:
        logger.exception(f'[脚本进程] 运行脚本 {config} 失败')
        logger.error(f'[脚本进程] 错误：{e}')
        raise


if __name__ == '__main__':
    p = ScriptProcess('oas1')
    p.start()
    from time import sleep
    sleep(10)
    logger.info(p._process.exitcode)
