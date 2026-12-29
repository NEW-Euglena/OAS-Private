# This Python file uses the following encoding: utf-8
from __future__ import annotations

import json
from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from module.server.api_logger import ApiLoggingRoute
from module.config.config_model import ConfigModel
from module.server.config_manager import ConfigManager, ConfigNameError
from module.server.log_stats import log_stats_service
from module.server.task_progress import progress_service

stats_app = APIRouter(
    prefix="/stats",
    tags=["stats"],
    route_class=ApiLoggingRoute,
)


class BattleStatsResponse(BaseModel):
    count: int
    avg_duration_seconds: float


class TaskRunStatsResponse(BaseModel):
    status: str = ""
    start_time: str
    end_time: str
    duration_seconds: float
    battle: BattleStatsResponse | None = None


class TaskStatsResponse(BaseModel):
    run_count: int
    total_duration_seconds: float
    battle: BattleStatsResponse | None = None
    runs: list[TaskRunStatsResponse] = Field(default_factory=list)


class StatsResponse(BaseModel):
    script_name: str
    total_runtime_seconds: float
    total_task_run_count: int
    total_battle_count: int
    tasks: dict[str, TaskStatsResponse] = Field(default_factory=dict)


class StatsAvailableDatesResponse(BaseModel):
    script_name: str
    dates: list[str] = Field(default_factory=list)


class StatsUpdateResponse(BaseModel):
    script_name: str
    total_runtime_seconds: float
    total_task_run_count: int
    total_battle_count: int
    changed_tasks: dict[str, TaskStatsResponse] = Field(default_factory=dict)
    removed_tasks: list[str] = Field(default_factory=list)


def _parse_target_date(date_text: str) -> date:
    try:
        return datetime.strptime(date_text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid date format, expected YYYY-MM-DD") from exc


@stats_app.get("/{script_name}/progress")
def task_progress(script_name: str):
    """在工作线程中汇总当前配置的今日及本周进度，不触发配置保存或任务调度。"""
    try:
        name = ConfigManager.validate_config_name(script_name)
    except ConfigNameError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    try:
        config = json.loads(ConfigManager.config_path(name).read_text(encoding='utf-8-sig'))
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail='找不到脚本配置') from error
    except json.JSONDecodeError as error:
        raise HTTPException(status_code=422, detail='脚本配置解析失败') from error
    enabled = [ConfigModel.type(key) for key, value in config.items()
               if key in ConfigModel.__annotations__ and isinstance(value, dict)
               and (value.get('scheduler') or {}).get('enable')]
    return progress_service.build(name, enabled, date.today())


@stats_app.get("/{script_name}/dates", response_model=StatsAvailableDatesResponse)
async def stats_available_dates(script_name: str):
    return log_stats_service.list_available_dates(script_name)


@stats_app.get("/{script_name}", response_model=StatsResponse)
async def stats_snapshot(
    script_name: str,
    date_text: str = Query(..., alias="date", description="YYYY-MM-DD"),
):
    target_day = _parse_target_date(date_text)
    return log_stats_service.build_stats(script_name, target_day)


@stats_app.get("/{script_name}/stream")
async def stats_stream(
    script_name: str,
    date_text: str = Query(..., alias="date", description="YYYY-MM-DD"),
):
    target_day = _parse_target_date(date_text)
    if target_day != date.today():
        raise HTTPException(status_code=400, detail="Only today's date supports SSE stream")

    response = StreamingResponse(
        log_stats_service.stream_events(script_name, target_day),
        media_type="text/event-stream",
    )
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Connection"] = "keep-alive"
    response.headers["X-Accel-Buffering"] = "no"
    return response
