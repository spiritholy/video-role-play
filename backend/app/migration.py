"""既有工作区的一次性时间网格迁移（ADR-0009）。

迁移把分离产物与人工校正快照的边界从帧网格浮点吸附到 0.1 秒刻度，并按
同一套规则清理退化微段，同时按舍入后的边界重算基础指纹、把校正快照版本
升到 2。这是本特性唯一不可逆的一步，因此：默认只干跑；实际执行前强制
备份；自检迁移前仍有效的快照仍为 active，任一份不是则整批回滚。
"""

from __future__ import annotations

import json
import math
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import corrections, timegrid, workspace
from .inference import SpeakerSegment

DIARIZATION_DIR = "03-diarize"
DIARIZATION_FILENAME = "diarization.json"
BACKUP_DIRNAME = ".migration-backup"


class MigrationError(Exception):
    """迁移中止；rolled_back 表示原文件是否已从备份恢复。"""

    def __init__(self, message: str, *, rolled_back: bool = False):
        super().__init__(message)
        self.rolled_back = rolled_back


@dataclass(frozen=True)
class WorkspaceMigration:
    """一个工作区的迁移计划与干跑报告。"""

    name: str
    path: Path
    needed: bool
    reason: str
    before_count: int
    after_count: int
    micro_segments: int
    max_boundary_shift: float
    total_boundary_shift: float
    snapshot_version: int | None
    artifact_needs_migration: bool
    snapshot_needs_migration: bool
    # 迁移前快照是否仍跟随当前分离结果（active 或仅需版本迁移）。
    # 已作废的快照不重写，避免迁移复活一份本应作废的校正。
    snapshot_active_before: bool

    @property
    def removes_segments(self) -> int:
        return max(self.before_count - self.after_count, 0)


@dataclass(frozen=True)
class Backup:
    workspace: Path
    directory: Path
    artifact: Path
    had_snapshot: bool


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _diarization_path(ws: Path) -> Path | None:
    """定位说话人分离产物：优先清单登记，回退默认路径。"""
    manifest = workspace.read_manifest(ws) or {}
    candidates: list[str] = []
    diarization = manifest.get("diarization")
    if isinstance(diarization, dict) and isinstance(diarization.get("segments"), str):
        candidates.append(diarization["segments"])
    for stage in manifest.get("stages") or []:
        if not isinstance(stage, dict):
            continue
        outputs = stage.get("outputs")
        if isinstance(outputs, dict) and isinstance(outputs.get("diarization"), str):
            candidates.append(outputs["diarization"])
    candidates.append(str(Path(DIARIZATION_DIR) / DIARIZATION_FILENAME))
    for rel in candidates:
        path = Path(ws) / rel
        if path.is_file():
            return path
    return None


def _read_artifact(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("说话人分离产物不是对象")
    return data


def _raw_segments(data: dict) -> list[dict]:
    rows = data.get("segments")
    if not isinstance(rows, list):
        raise ValueError("说话人分离产物缺少时段列表")
    result: list[dict] = []
    for item in rows:
        if not isinstance(item, dict):
            raise ValueError("说话人分离时段结构非法")
        speaker = item.get("speaker")
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError) as e:
            raise ValueError("说话人分离时段时间非法") from e
        if (
            not isinstance(speaker, str)
            or not speaker
            or not math.isfinite(start)
            or not math.isfinite(end)
            or start >= end
        ):
            raise ValueError("说话人分离时段结构非法")
        result.append({"speaker": speaker, "start": start, "end": end})
    return result


def _clean(segments: list[dict]) -> list[dict]:
    cleaned = timegrid.round_and_cleanup(
        [SpeakerSegment(s["speaker"], s["start"], s["end"]) for s in segments]
    )
    return [
        {"speaker": seg.speaker, "start": seg.start, "end": seg.end}
        for seg in cleaned
    ]


def _same_segments(a: list[dict], b: list[dict]) -> bool:
    if len(a) != len(b):
        return False
    for left, right in zip(a, b):
        if left["speaker"] != right["speaker"]:
            return False
        if not math.isclose(left["start"], right["start"], abs_tol=1e-9):
            return False
        if not math.isclose(left["end"], right["end"], abs_tol=1e-9):
            return False
    return True


def _old_snapshot_version(snapshot: dict | None) -> int | None:
    if not isinstance(snapshot, dict):
        return None
    version = snapshot.get("version")
    return version if isinstance(version, int) else None


def inspect_workspace(ws: Path) -> WorkspaceMigration:
    """干跑单个工作区：只读文件，报告段数变化、微段清理与边界位移。"""
    ws = Path(ws)
    name = ws.name
    path = _diarization_path(ws)
    empty = dict(
        name=name,
        path=ws,
        needed=False,
        before_count=0,
        after_count=0,
        micro_segments=0,
        max_boundary_shift=0.0,
        total_boundary_shift=0.0,
        snapshot_version=None,
        artifact_needs_migration=False,
        snapshot_needs_migration=False,
        snapshot_active_before=False,
    )
    if path is None:
        return WorkspaceMigration(reason="没有说话人分离产物", **empty)
    try:
        data = _read_artifact(path)
        raw = _raw_segments(data)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        return WorkspaceMigration(reason=f"产物无法读取: {e}", **empty)

    cleaned = _clean(raw)
    snapshot = corrections.read_corrections(ws)
    version = _old_snapshot_version(snapshot)
    old_fingerprint = corrections.diarization_fingerprint(
        raw,
        requested_num_speakers=data.get("requested_num_speakers"),
        num_speakers=data.get("num_speakers"),
        model=data.get("model"),
    )
    before_state = corrections.snapshot_state(raw, snapshot, old_fingerprint)
    active_before = before_state in ("active", "needs_migration")
    snapshot_old = before_state == "needs_migration"
    artifact_drift = not _same_segments(raw, cleaned)
    needed = artifact_drift or snapshot_old

    shifts = [
        abs(timegrid.round_to_grid(value) - value)
        for segment in raw
        for value in (segment["start"], segment["end"])
    ]
    micro = sum(
        1
        for segment in raw
        if timegrid.round_to_grid(segment["start"])
        >= timegrid.round_to_grid(segment["end"])
    )
    reasons = []
    if artifact_drift:
        reasons.append("分离产物未对齐网格")
    if snapshot_old:
        reasons.append(f"校正快照版本 {version} 需要迁移")
    if reasons:
        reason = "；".join(reasons)
    elif before_state == "invalidated":
        reason = "分离产物已对齐网格；校正快照已作废，无需迁移"
    else:
        reason = "已对齐网格"
    return WorkspaceMigration(
        name=name,
        path=ws,
        needed=needed,
        reason=reason,
        before_count=len(raw),
        after_count=len(cleaned),
        micro_segments=micro,
        max_boundary_shift=max(shifts, default=0.0),
        total_boundary_shift=sum(shifts),
        snapshot_version=version,
        artifact_needs_migration=artifact_drift,
        snapshot_needs_migration=snapshot_old,
        snapshot_active_before=active_before,
    )


def inspect_root(root: Path) -> list[WorkspaceMigration]:
    return [inspect_workspace(ws) for ws in workspace.list_workspaces(root)]


def workspace_needs_migration(ws: Path) -> bool:
    """工作区是否需要迁移；读取失败按不需要处理，避免列表接口整体报错。"""
    try:
        return inspect_workspace(ws).needed
    except OSError:
        return False


def _atomic_write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".migration.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _backup(ws: Path, stamp: str) -> Backup:
    """把将改写的文件复制进工作区内带时间戳的备份目录；失败即中止。"""
    directory = ws / BACKUP_DIRNAME / stamp
    artifact = _diarization_path(ws)
    if artifact is None:
        raise MigrationError(f"备份失败：工作区 {ws.name} 没有说话人分离产物")
    snapshot = Path(ws) / "corrections.json"
    try:
        directory.mkdir(parents=True)
        copied = directory / "diarization.json"
        shutil.copy2(artifact, copied)
        if copied.stat().st_size != artifact.stat().st_size:
            raise OSError("说话人分离产物备份不完整")
        had_snapshot = snapshot.is_file()
        if had_snapshot:
            copied_snapshot = directory / "corrections.json"
            shutil.copy2(snapshot, copied_snapshot)
            if copied_snapshot.stat().st_size != snapshot.stat().st_size:
                raise OSError("校正快照备份不完整")
        info = {
            "version": 1,
            "workspace": ws.name,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "diarization": artifact.name,
            "had_corrections": had_snapshot,
        }
        (directory / "backup.json").write_text(
            json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError as e:
        shutil.rmtree(directory, ignore_errors=True)
        raise MigrationError(f"备份失败，已中止且未改动原文件：{e}") from e
    return Backup(
        workspace=Path(ws),
        directory=directory,
        artifact=artifact,
        had_snapshot=had_snapshot,
    )


def _migrate_workspace(plan: WorkspaceMigration) -> None:
    """重写一个工作区的分离产物与校正快照（调用方已保证有备份）。"""
    ws = plan.path
    path = _diarization_path(ws)
    if path is None:
        raise MigrationError(f"{plan.name}: 说话人分离产物在迁移过程中消失")
    data = _read_artifact(path)
    raw = _raw_segments(data)
    cleaned = _clean(raw)
    updated = {**data, "segments": cleaned}
    if "num_speakers" in data:
        updated["num_speakers"] = len({s["speaker"] for s in cleaned})
    _atomic_write_json(path, updated)

    snapshot = corrections.read_corrections(ws)
    if not isinstance(snapshot, dict):
        return
    old_fingerprint = corrections.diarization_fingerprint(
        raw,
        requested_num_speakers=data.get("requested_num_speakers"),
        num_speakers=data.get("num_speakers"),
        model=data.get("model"),
    )
    if corrections.snapshot_state(raw, snapshot, old_fingerprint) not in (
        "active",
        "needs_migration",
    ):
        return  # 已作废的校正不随迁移复活
    corrected = _clean(_raw_segments({"segments": snapshot.get("segments")}))
    fingerprint = corrections.diarization_fingerprint(
        cleaned,
        requested_num_speakers=data.get("requested_num_speakers"),
        num_speakers=updated.get("num_speakers"),
        model=data.get("model"),
    )
    new_snapshot = {
        **snapshot,
        "version": corrections.CORRECTIONS_VERSION,
        "base_fingerprint": fingerprint,
        "segments": corrected,
    }
    corrections.write_corrections(ws, new_snapshot)


def _snapshot_state_after(ws: Path) -> str | None:
    """迁移后自检用：读取磁盘上的产物与快照，重算状态。"""
    path = _diarization_path(ws)
    if path is None:
        raise MigrationError(f"{ws.name}: 迁移后找不到说话人分离产物")
    data = _read_artifact(path)
    raw = _raw_segments(data)
    snapshot = corrections.read_corrections(ws)
    if not isinstance(snapshot, dict):
        return None
    fingerprint = corrections.diarization_fingerprint(
        raw,
        requested_num_speakers=data.get("requested_num_speakers"),
        num_speakers=data.get("num_speakers"),
        model=data.get("model"),
    )
    return corrections.snapshot_state(raw, snapshot, fingerprint)


def _restore(source: Path, target: Path) -> None:
    tmp = target.with_name(target.name + ".restore.tmp")
    shutil.copy2(source, tmp)
    os.replace(tmp, target)


def _rollback(backups: list[Backup]) -> str | None:
    """按备份恢复全部已改写的文件；返回回滚错误（None 表示全部成功）。"""
    errors: list[str] = []
    for backup in reversed(backups):
        try:
            _restore(backup.directory / "diarization.json", backup.artifact)
            snapshot = backup.workspace / "corrections.json"
            if backup.had_snapshot:
                _restore(backup.directory / "corrections.json", snapshot)
            else:
                snapshot.unlink(missing_ok=True)
        except OSError as e:
            errors.append(f"{backup.workspace.name}: {e}")
    return "；".join(errors) or None


def apply_migration(
    root: Path,
    *,
    verify: Callable[[str, str], bool] | None = None,
) -> list[WorkspaceMigration]:
    """执行整批迁移。

    先为所有待迁移工作区建备份（任一失败则整批不动原文件），再改写全部
    文件，最后逐份自检迁移前仍有效的快照状态必须为 active；任一份不是则
    整批回滚。迁移前已作废或不存在快照的工作区不重写、不自检。
    verify 供测试注入自检失败；默认只接受 active。
    """
    plans = [plan for plan in inspect_root(root) if plan.needed]
    if not plans:
        return []
    check = verify or (lambda _name, state: state == "active")
    stamp = _now_stamp()
    backups: list[Backup] = []
    try:
        for plan in plans:
            backups.append(_backup(plan.path, stamp))
    except MigrationError:
        for backup in backups:
            shutil.rmtree(backup.directory, ignore_errors=True)
        raise

    try:
        for plan in plans:
            _migrate_workspace(plan)
        failures = []
        for plan in plans:
            if not plan.snapshot_active_before:
                continue  # 无快照，或迁移前即已作废、迁移不会重写它
            state = _snapshot_state_after(plan.path)
            if state is None or not check(plan.name, state):
                failures.append(f"{plan.name} 的快照状态为 {state}")
        if failures:
            raise MigrationError("迁移后自检失败：" + "；".join(failures))
    except Exception as e:
        rollback_error = _rollback(backups)
        if rollback_error:
            raise MigrationError(
                f"迁移失败（{e}），且回滚未完全成功：{rollback_error}"
            ) from e
        if isinstance(e, MigrationError):
            e.rolled_back = True
            raise
        raise MigrationError(f"迁移失败，已整批回滚：{e}", rolled_back=True) from e
    return plans
