# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import asyncio
import json
from pathlib import Path
from urllib.parse import quote
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from fastapi.responses import Response, StreamingResponse
from fastapi import WebSocket, WebSocketDisconnect
from datetime import datetime
from module.config.utils import convert_to_underscore

from module.logger import logger
from module.server.api_logger import ApiLoggingRoute, log_ws_event
from module.server.config_manager import (
    ConfigAlreadyExistsError,
    ConfigJsonError,
    ConfigManager,
    ConfigNameError,
    ConfigNotFoundError,
    ConfigTaskError,
    ConfigValidationError,
)
from module.server.main_manager import mm
from module.server.script_process import ScriptProcess, ScriptState

from tasks.Component.config_base import TimeDelta


script_app = APIRouter(route_class=ApiLoggingRoute)


@script_app.get('/test')
async def script_test():
    return 'success'

@script_app.get('/script_menu')
async def script_menu():
    return mm.config_cache('template').gui_menu_list
# ----------------------------------   配置文件管理   ----------------------------------
@script_app.get('/config_list')
async def config_list():
    return mm.all_script_files()

@script_app.post('/config_copy')
async def config_copy(file: str, template: str = 'template'):
    mm.copy(file, template)
    return mm.all_script_files()

@script_app.get('/config_new_name')
async def config_new_name():
    return mm.generate_script_name()

@script_app.get('/config_all')
async def config_all():
    return mm.all_json_file()


@script_app.post('/config/import')
async def config_import(name: str = Form(...), file: UploadFile = File(...)):
    """
    导入脚本配置文件，上传文件名不会作为落盘名称。
    """
    try:
        raw = await file.read()
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError as e:
            raise ConfigJsonError(f'Config file must be UTF-8 JSON: {e}') from e
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise ConfigJsonError(f'Config JSON parse failed: {e}') from e

        config_name = mm.import_config(name, data)
        mm.add_script_file(config_name)
        return {"name": config_name, "file": f"{config_name}.json"}
    except ConfigAlreadyExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ConfigValidationError as e:
        raise HTTPException(
            status_code=400,
            detail={"message": str(e), "fields": e.fields},
        )
    except (ConfigNameError, ConfigJsonError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@script_app.get('/config/export')
async def config_export(name: str):
    """
    导出脱敏后的脚本配置文件。
    """
    try:
        config_name, data = mm.load_config_for_export(name)
    except ConfigNameError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ConfigNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ConfigJsonError as e:
        raise HTTPException(status_code=400, detail=str(e))

    redacted = ConfigManager.redact_config(data)
    content = json.dumps(redacted, indent=2, ensure_ascii=False, sort_keys=False, default=str)
    filename = f"{config_name}.json"
    quoted_filename = quote(filename, safe='')
    fallback_filename = "config.json"
    return Response(
        content=content,
        media_type='application/json; charset=utf-8',
        headers={
            'Content-Disposition': f"attachment; filename=\"{fallback_filename}\"; filename*=UTF-8''{quoted_filename}",
            'Cache-Control': 'no-store',
        },
    )


@script_app.post('/config/task/import')
async def config_task_import(
    config_name: str = Form(...),
    task_name: str = Form(...),
    json_text: str | None = Form(None),
    file: UploadFile | None = File(None),
):
    """
    导入单个任务配置 JSON，内容必须是 {"task_key": {...}}。
    """
    try:
        file_content = await file.read() if file is not None else None
        data = mm.parse_task_json_source(json_text=json_text, file_content=file_content)
        config_name, task_key = mm.import_task_config(config_name, task_name, data)
        return {
            "config_name": config_name,
            "task_name": task_key,
            "file": f"{config_name}.json",
            "updated": True,
        }
    except ConfigValidationError as e:
        raise HTTPException(
            status_code=400,
            detail={"message": str(e), "fields": e.fields},
        )
    except ConfigNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except (ConfigNameError, ConfigJsonError, ConfigTaskError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@script_app.get('/config/task/export')
async def config_task_export(config_name: str, task_name: str):
    """
    导出脱敏后的单个任务配置 JSON 文件。
    """
    try:
        config_name, task_key, data = mm.load_task_for_export(config_name, task_name)
    except ConfigNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except (ConfigNameError, ConfigJsonError, ConfigTaskError) as e:
        raise HTTPException(status_code=400, detail=str(e))

    content = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=False, default=str)
    filename = f"{config_name}-{task_key}.json"
    quoted_filename = quote(filename, safe='')
    fallback_filename = "task.json"
    return Response(
        content=content,
        media_type='application/json; charset=utf-8',
        headers={
            'Content-Disposition': f"attachment; filename=\"{fallback_filename}\"; filename*=UTF-8''{quoted_filename}",
            'Cache-Control': 'no-store',
        },
    )


@script_app.get('/config/task/copy-json')
async def config_task_copy_json(config_name: str, task_name: str):
    """
    复制单个任务配置 JSON，返回未脱敏普通 JSON。
    """
    try:
        _, _, data = mm.load_task_for_transfer(config_name, task_name)
        return data
    except ConfigNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except (ConfigNameError, ConfigJsonError, ConfigTaskError) as e:
        raise HTTPException(status_code=400, detail=str(e))


async def _stop_before_config_change(name: str):
    process = mm.script_process.get(name)
    if process and process.state != ScriptState.INACTIVE:
        await process.stop(manual=True)
        # 通知前端期间可能收到新的启动请求，不改动重新投入使用的配置。
        if mm.script_process.get(name) is not process or process.state != ScriptState.INACTIVE:
            raise HTTPException(status_code=409, detail='脚本状态已变化，请确认停止后重试')


@script_app.put('/config')
async def config_rename(old_name: str = '', new_name: str = ''):
    """
    update config name
    :param old_name: old config name
    :param new_name: new config name
    :return: True or False
    """
    if old_name == new_name or new_name == '':
        return False
    if ConfigManager.config_path(new_name).exists():
        raise HTTPException(status_code=400, detail='Rename failed')
    await _stop_before_config_change(old_name)
    if not mm.rename(old_name, new_name):
        raise HTTPException(status_code=400, detail='Rename failed')
    mm.script_process.pop(old_name, None)
    return True


@script_app.delete('/config')
async def config_delete(name: str = ''):
    """
    delete config file
    :param name: config name
    :return: True or False
    """
    if name == '' or name == 'template':
        raise HTTPException(status_code=400, detail='Delete failed')
    await _stop_before_config_change(name)
    if not mm.delete(name):
        raise HTTPException(status_code=400, detail='Delete failed')
    mm.script_process.pop(name, None)
    return True


@script_app.put('/config/task/copy')
async def task_copy(task_name: str, dest_config_name: str, source_config_name: str):
    if dest_config_name not in mm.script_process or source_config_name not in mm.script_process:
        return False
    source_task = getattr(mm.config_cache(source_config_name).model, convert_to_underscore(task_name), None)
    if source_task is None:
        return False
    return mm.config_cache(dest_config_name).model.copy_script_task(task_name, source_task)


@script_app.put('/config/task/group/copy')
async def task_group_copy(task_name: str, group_name: str, dest_config_name: str, source_config_name: str):
    if dest_config_name not in mm.script_process or source_config_name not in mm.script_process:
        return False
    source_task = getattr(mm.config_cache(source_config_name).model, convert_to_underscore(task_name), None)
    if source_task is None:
        return False
    return mm.config_cache(dest_config_name).model.copy_task_group(task_name, group_name, source_task)


# ---------------------------------   脚本实例管理   ----------------------------------
@script_app.get('/{script_name}/start')
async def script_start(script_name: str):
    if script_name not in mm.script_process:
        mm.script_process[script_name] = ScriptProcess(script_name)
    await mm.script_process[script_name].start()
    return

@script_app.get('/{script_name}/stop')
async def script_stop(script_name: str):
    if script_name not in mm.script_process:
        logger.warning(f'[服务器] 脚本进程 {script_name} 不存在')
        return
    await mm.script_process[script_name].stop(manual=True)
    return

@script_app.get('/{script_name}/{task}/args')
async def script_task_args(script_name: str, task: str, enhanced: bool = False):
    return mm.config_cache(script_name).model.script_task(task, enhanced=enhanced)


class TaskListChange(BaseModel):
    action: Literal['add', 'reorder', 'remove']
    type: str = ''
    id: str = ''
    ids: list[str] = Field(default_factory=list)
    preview: bool = False
    entries: list[dict] | None = None


@script_app.post('/{script_name}/{task}/list')
async def change_task_list(script_name: str, task: str, change: TaskListChange):
    from tasks.CustomTask.config import CustomTask

    model = mm.config_cache(script_name).model
    group = getattr(model, convert_to_underscore(task), None)
    if not isinstance(group, CustomTask):
        raise HTTPException(status_code=404, detail='Task list not found')
    try:
        if change.preview:
            group = CustomTask(entries=change.entries or [])
        match change.action:
            case 'add':
                group.add(change.type)
            case 'reorder':
                group.reorder(change.ids)
            case 'remove':
                group.remove(change.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not change.preview:
        model.save()
    return group.list_payload()


@script_app.put('/{script_name}/CustomTask/list')
async def save_custom_task_list(script_name: str, payload: dict):
    """用请求体提交整条任务链，避免子任务参数和账号名称出现在地址栏中。"""
    return mm.config_cache(script_name).model.script_set_arg('CustomTask', 'task_list', 'task_list', payload)


@script_app.post('/{script_name}/CustomTask/entry-args')
async def preview_custom_task_entry(script_name: str, entry: dict):
    from tasks.CustomTask.config import CustomTask, CustomTaskEntry, ENTRY_PREFIX

    try:
        candidate = CustomTaskEntry.model_validate(entry)
        group = CustomTask(entries=[candidate])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    model = mm.config_cache(script_name).model.model_copy(update={'custom_task': group}, deep=True)
    return model.script_task(ENTRY_PREFIX + candidate.id, enhanced=True)


@script_app.put('/{script_name}/{task}/{group}/{argument}/value')
async def script_task(script_name: str, task: str, group: str, argument: str, types: str, value):
    try:
        match types:
            case 'multi_enum':
                value = json.loads(value)
                if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                    raise ValueError('多选参数应为字符串列表')
            case 'task_list':
                value = json.loads(value) if isinstance(value, str) else value
            case 'integer':
                value = int(value)
            case 'number':
                value = float(value)
            case 'boolean':
                if isinstance(value, str):
                    logger.warning(f'[服务器] 脚本 {script_name} 参数 {argument} 的值为字符串，尝试转换为 bool')
                    if value.lower() in ['true', '1']:
                        value = True
                    elif value.lower() in ['false', '0']:
                        value = False
                value = bool(value)
            case 'string':
                pass
            case 'date_time':
                value = datetime.strptime(value, '%Y-%m-%d %H:%M:%S')
            case 'time_delta':
                # strptime 是个好东西，但是不能解析00的天数
                day = int(value[1])
                date_time = datetime.strptime(value[3:], '%H:%M:%S')
                value = TimeDelta(days=day, hours=date_time.hour, minutes=date_time.minute, seconds=date_time.second)
            case 'time':
                value = datetime.strptime(value, '%H:%M:%S').time()
            case _: pass
    except Exception as e:
        # 类型不正确
        raise HTTPException(status_code=400, detail=f'Argument type error: {e}')
    return mm.config_cache(script_name).model.script_set_arg(task, group, argument, value)


def _schedule_data(config, process):
    """概览只读取队列。仅运行中的实例可以把实际执行的任务从队列移出。"""
    # 停止时配置文件可能还留有旧任务名，不能让它抢占队首或产生运行日志。
    config.update_scheduler(prioritize_running=False)
    config.task = None
    data = config.get_schedule_data()
    running = config.model.running_task if process.state == ScriptState.RUNNING else ''
    if running:
        for queue in (data['pending'], data['waiting']):
            for index, item in enumerate(queue):
                if item['name'] == running:
                    data['running'] = queue.pop(index)
                    return data
    return data


@script_app.put('/{script_name}/{task}/sync_next_run')
async def sync_next_run(script_name: str, task: str, target_dt: str):
    # 改名后或尚未建立 WebSocket 时，配置可能还没有对应的进程对象。
    try:
        script_name = ConfigManager.validate_config_name(script_name, allow_template=False)
    except ConfigNameError:
        return False
    if not ConfigManager.config_path(script_name).is_file():
        return False
    config = mm.config_cache(script_name)
    task_config = getattr(config.model, convert_to_underscore(task), None)
    if getattr(task_config, 'scheduler', None) is None:
        return False
    if target_dt:
        # 指定时刻不参与成功间隔取最小值，也不受服务器刷新时间和随机浮动影响。
        try:
            target = datetime.strptime(target_dt, '%Y-%m-%d %H:%M:%S')
        except ValueError as exc:
            raise HTTPException(status_code=400, detail='指定执行时间无效') from exc
        config.task_delay(task=task, server=False, target=target)
    else:
        config.task_delay(task=task, success=True)
    script_process = mm.script_process.get(script_name)
    if script_process:
        await script_process.broadcast_state({"schedule": _schedule_data(config, script_process)})
    return True


# --------------------------------------  SSE  --------------------------------------
@script_app.get('/{script_name}/state')
async def script_task_state(script_name: str):
    async def state_generate_events():
        while True:
            # 生成 SSE 事件数据
            event_data = "data: Hello, SSE!\n\n"
            yield event_data

            # 模拟异步操作，可以替换为您的实际处理逻辑
            await asyncio.sleep(1)

    response = StreamingResponse(state_generate_events(), media_type="text/event-stream")
    response.headers["Cache-Control"] = "no-cache"
    return response

@script_app.get('/{script_name}/log')
async def script_task_log(script_name: str):
    async def log_generate_events():
        while True:
            # 生成 SSE 事件数据
            event_data = "data: log\n"
            yield event_data

            # 模拟异步操作，可以替换为您的实际处理逻辑
            await asyncio.sleep(1)

    response = StreamingResponse(log_generate_events(), media_type="text/event-stream")
    response.headers["Cache-Control"] = "no-cache"
    return response


@script_app.delete('/{script_name}/log/content')
async def clear_script_log_content(script_name: str):
    """清空所选脚本实例当天的日志文件。"""
    if script_name not in mm.all_script_files():
        raise HTTPException(status_code=404, detail='Script config not found')
    safe_name = script_name.split('_', 1)[0]
    log_file = Path('./log') / f'{datetime.now().date()}_{safe_name}.txt'
    try:
        if log_file.exists():
            log_file.write_text('', encoding='utf-8')
    except OSError as error:
        raise HTTPException(status_code=500, detail=f'Clear log failed: {error}')
    return True

# -------------------------------------- websocket --------------------------------------

@script_app.websocket("/ws/{script_name}")
async def websocket_endpoint(websocket: WebSocket, script_name: str):
    if script_name not in mm.script_process:
        mm.script_process[script_name] = ScriptProcess(script_name)
    script_process = mm.script_process[script_name]
    await script_process.connect(websocket)
    log_ws_event(f"ws[{script_name}] connected")

    try:
        await script_process.send_json(websocket, {"state": script_process.state})
        log_ws_event(f"ws[{script_name}] connect state: {script_process.state}")
        if mm.script_process.get(script_name) is not script_process:
            return await script_process.disconnect(websocket)
        schedule_data = _schedule_data(mm.config_cache(script_name), script_process)
        await script_process.send_json(websocket, {"schedule": schedule_data})
        log_ws_event(f"ws[{script_name}] connect response: {schedule_data}")
        while True:
            try:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=3)
            except asyncio.TimeoutError:
                data = None
            # 改名、删除或同名重建后，旧连接不再有权启动原来的进程。
            if mm.script_process.get(script_name) is not script_process:
                return await script_process.disconnect(websocket)
            if data is None:
                # 运行时由脚本推送。停止后单独发队列，兼容收到状态就返回的 OASX。
                if script_process.state == ScriptState.INACTIVE:
                    try:
                        config = await asyncio.to_thread(mm.config_cache, script_name)
                        if mm.script_process.get(script_name) is not script_process:
                            return await script_process.disconnect(websocket)
                        if script_process.state != ScriptState.INACTIVE:
                            continue
                        schedule = _schedule_data(config, script_process)
                    except Exception as exc:
                        logger.warning(f'[服务器] {script_name} 刷新调度队列失败，稍后重试：{exc}')
                        continue
                    if not await script_process.send_json(websocket, {"schedule": schedule}):
                        return
                continue
            log_ws_event(f"ws[{script_name}] msg: {data}")
            if data == 'get_state':
                await script_process.broadcast_state({"state": script_process.state})
                log_ws_event(f"ws[{script_name}] response: {script_process.state}")
            elif data == 'get_schedule':
                schedule_data = _schedule_data(mm.config_cache(script_name), script_process)
                await script_process.broadcast_state({"schedule": schedule_data})
                log_ws_event(f"ws[{script_name}] response: {schedule_data}")
            elif data == 'start':
                await script_process.start()
            elif data == 'stop':
                await script_process.stop(manual=True)

    except WebSocketDisconnect:
        log_ws_event(f"ws[{script_name}] disconnect", level="warning")
        await script_process.disconnect(websocket)
    except Exception as e:
        log_ws_event(f"ws[{script_name}] error: {type(e).__name__}: {e}", level="error")
        logger.exception(f'脚本 {script_name} WebSocket 异常：{e}')
        await script_process.disconnect(websocket)
