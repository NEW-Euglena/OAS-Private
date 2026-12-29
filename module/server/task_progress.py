"""从调度及战斗日志生成进度面板，按每个事件发生的日期累计。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from threading import Lock

from module.logger import normalize_log_name
from module.server import log_stats

# 这些任务即使还没开战也显示 0。其他任务在出现通用战斗记录后同样统计。
_COMBAT = set("""
ActivityShikigami AreaBoss BondlingFairyland BudokaiTournament Chess CubWar DemonEncounter
DemonRetreat Dokan DraftDuel Duel EternitySea EvoZone ExperienceYoukai Exploration FallenSun
FrogChallenge GoldYoukai GoryouRealm GuguArtStudio HeroTest Hunt IbukiArena LBS LevelRush
MartialTournament MetaDemon NewbieStory Nian Orochi OtherWorldTwilight RealmRaid RyouToppa
Secret SixRealms Sougenbi Tako
""".split())
_STARTS = {
    '通用战斗开始': '', 'GENERAL BATTLE START': '',
    '<<< 斗技等待战斗结束 >>>': 'Duel',
    '[首领退治] 开始战斗流程': 'DemonRetreat',
    'Chess matchmaking complete: entered battle': 'Chess',
    'DraftDuel battle_info detected; finish deployment immediately': 'DraftDuel',
    'DraftDuel 自动上阵已进入战斗': 'DraftDuel',
    'DraftDuel entered/resumed small-game battle; wait window=300s': 'DraftDuel',
}
_RESULTS = {
    '[通用战斗] 已确认结算': '', '[通用战斗] 战斗结果: 胜利': '', '[通用战斗] 战斗结果: 失败': '',
    '战斗结果: True': 'Duel', '战斗结果: False': 'Duel',
    '[首领退治] 战斗胜利': 'DemonRetreat', '[首领退治] 战斗失败': 'DemonRetreat',
    'DraftDuel 统计结果：win': 'DraftDuel', 'DraftDuel 统计结果：loss': 'DraftDuel',
}


def _event(message: str):
    if message in _STARTS:
        return _STARTS[message], 'battle'
    if message in _RESULTS:
        return _RESULTS[message], 'settled'
    if message.startswith('Chess game ended: '):
        return 'Chess', 'settled'
    if re.fullmatch(r'DraftDuel small game ended: \d+', message):
        return 'DraftDuel', 'settled'
    started = log_stats._SCHEDULE_START_RE.search(message)
    if started:
        return started['task'], 'run'
    return log_stats.parse_run_end(message)


@dataclass
class _DayLog:
    signature: tuple = ()
    position: int = 0
    events: list = field(default_factory=list)

    def read(self, path: Path):
        stat = path.stat()
        signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
        if signature == self.signature:
            return self.events
        if self.signature and (signature[0] != self.signature[0] or stat.st_size <= self.signature[1]):
            self.events.clear()
            self.position = 0
        # 仅缓存计数所需的事件。半行留到下一次写完再读，避免提前把任务判为结束。
        with path.open('rb') as file:
            file.seek(self.position)
            for raw in file:
                if not raw.endswith(b'\n'):
                    break
                self.position += len(raw)
                if not raw[:1].isdigit():
                    continue
                line = raw.decode('utf-8', errors='ignore')
                if log_stats._TIMESTAMP_RE.match(line):
                    event = _event(line.rsplit('|', 1)[-1].strip())
                    if event:
                        self.events.append((line[11:16], *event))
        self.signature = signature
        return self.events


def _row(task):
    return dict(status='unexecuted', runs=0, battles=0, settled=0, combat=task in _COMBAT, last='')


def _period(first, today, enabled):
    return dict(start=first.isoformat(), end=today.isoformat(), tasks={task: _row(task) for task in enabled})


class ProgressService:
    def __init__(self):
        self._cache: dict[Path, _DayLog] = {}
        self._lock = Lock()

    def build(self, script: str, enabled: list[str], today: date) -> dict:
        monday = today - timedelta(days=today.weekday())
        day = _period(today, today, enabled)
        week = _period(monday, today, enabled)
        # 多读周日，仅用于衔接跨周的未结束战斗。
        first = monday - timedelta(days=1)
        name = normalize_log_name(script)
        active = ''
        fighting = confirmed = missed = False
        with self._lock:
            self._cache = {p: c for p, c in self._cache.items() if p.name[:10] >= first.isoformat()}
            for offset in range((today - first).days + 1):
                current = first + timedelta(days=offset)
                path = log_stats.LOG_ROOT / f'{current}_{name}.txt'
                if not path.is_file():
                    self._cache.pop(path, None)
                    active = ''
                    continue
                periods = [week, day] if current == today else ([week] if current >= monday else [])
                for at, task, event in self._cache.setdefault(path, _DayLog()).read(path):
                    if event == 'run':
                        active = task
                        fighting = confirmed = missed = False
                    elif not active or (task and task != active):
                        continue
                    elif event == 'battle':
                        # 协同对弈在上阵和恢复等待时可能报告同一小局。
                        if task == 'DraftDuel' and fighting:
                            continue
                        missed |= fighting
                        fighting = True
                    elif event == 'settled':
                        if not fighting:
                            continue
                        confirmed, fighting = True, False

                    for period in periods:
                        row = period['tasks'].setdefault(active, _row(active))
                        row['last'] = f'{current} {at}'
                        row['status'] = 'executed'
                        if event == 'run':
                            row['runs'] += 1
                        elif event == 'battle':
                            row['combat'] = True
                            row['battles'] += 1
                        elif event == 'settled':
                            row['combat'] = True
                            row['settled'] += 1
                        elif event == 'completed' and not (missed or fighting) and (confirmed or active not in _COMBAT):
                            row['status'] = 'completed'
                    if event not in ('run', 'battle', 'settled'):
                        active = ''

        for period in day, week:
            period['totals'] = {key: sum(row[key] for row in period['tasks'].values())
                                for key in ('runs', 'battles', 'settled')}
        return dict(script_name=script, today=day, week=week)


progress_service = ProgressService()
