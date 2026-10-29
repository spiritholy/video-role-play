"""既有工作区迁移：干跑、备份、幂等、自检回滚与「需要迁移」显式状态。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app import corrections, migration

from conftest import make_video, run_to_analysis

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "migrate_time_grid.py"

ARTIFACT = Path("03-diarize") / "diarization.json"
SNAPSHOT = Path("corrections.json")

RAW_SEGMENTS = [
    {"speaker": "SPEAKER_00", "start": 0.2385398981324278, "end": 0.7385398981324278},
    {"speaker": "SPEAKER_00", "start": 0.76, "end": 0.78},  # 舍入后退化，并入前邻居
    {"speaker": "SPEAKER_01", "start": 0.8314601018675722, "end": 1.3014601018675722},
]

# 版本 1 快照：基于迁移前的浮点边界，且首段已被用户改派给 SPEAKER_01。
LEGACY_SNAPSHOT_SEGMENTS = [
    {"speaker": "SPEAKER_01", "start": 0.2385398981324278, "end": 0.7385398981324278},
    {"speaker": "SPEAKER_01", "start": 0.76, "end": 0.78},
    {"speaker": "SPEAKER_00", "start": 0.8314601018675722, "end": 1.3014601018675722},
]


def make_legacy_workspace(root: Path, name: str = "旧工作区") -> Path:
    """构造一份迁移前工作区：浮点边界产物 + 版本 1 校正快照。"""
    ws = root / name
    (ws / "03-diarize").mkdir(parents=True)
    (ws / ARTIFACT).write_text(
        json.dumps(
            {
                "version": 1,
                "model": "pyannote",
                "requested_num_speakers": 2,
                "num_speakers": 2,
                "segments": RAW_SEGMENTS,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    fingerprint = corrections.diarization_fingerprint(
        RAW_SEGMENTS, requested_num_speakers=2, num_speakers=2, model="pyannote"
    )
    (ws / SNAPSHOT).write_text(
        json.dumps(
            {
                "version": 1,
                "base_fingerprint": fingerprint,
                "segments": LEGACY_SNAPSHOT_SEGMENTS,
                "revision": 21,
                "updated_at": "2026-01-01T00:00:00+00:00",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (ws / "manifest.json").write_text(
        json.dumps(
            {
                "version": 1,
                "diarization": {
                    "model": "pyannote",
                    "requested_num_speakers": 2,
                    "num_speakers": 2,
                    "segments": str(ARTIFACT),
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return ws


def file_snapshot(ws: Path) -> dict[str, bytes]:
    """工作区内所有文件的字节快照；干跑/回滚据此断言零写入。"""
    return {
        str(path.relative_to(ws)): path.read_bytes()
        for path in sorted(ws.rglob("*"))
        if path.is_file()
    }


def test_干跑报告段数微段与边界位移且不写任何文件(tmp_path):
    root = tmp_path / "workspaces"
    ws = make_legacy_workspace(root)
    before = file_snapshot(ws)

    plan = migration.inspect_workspace(ws)
    assert plan.needed is True
    assert plan.before_count == 3
    assert plan.after_count == 2
    assert plan.micro_segments == 1
    assert plan.max_boundary_shift == pytest.approx(0.04)
    assert plan.total_boundary_shift > plan.max_boundary_shift

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--workspaces-dir", str(root)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "干跑" in result.stdout
    assert "旧工作区" in result.stdout
    assert "3" in result.stdout and "2" in result.stdout
    assert file_snapshot(ws) == before, "干跑不得写任何文件"

    explicit = subprocess.run(
        [sys.executable, str(SCRIPT), "--workspaces-dir", str(root), "--dry-run"],
        capture_output=True,
        text=True,
    )
    assert explicit.returncode == 0, explicit.stderr
    assert "干跑" in explicit.stdout
    assert file_snapshot(ws) == before


def test_实际执行重写产物与快照并重算指纹使校正照常生效(tmp_path):
    root = tmp_path / "workspaces"
    ws = make_legacy_workspace(root)
    original_artifact = (ws / ARTIFACT).read_bytes()
    original_snapshot = (ws / SNAPSHOT).read_bytes()

    migrated = migration.apply_migration(root)
    assert [plan.name for plan in migrated] == ["旧工作区"]

    data = json.loads((ws / ARTIFACT).read_text(encoding="utf-8"))
    assert data["segments"] == [
        {"speaker": "SPEAKER_00", "start": 0.2, "end": 0.8},
        {"speaker": "SPEAKER_01", "start": 0.8, "end": 1.3},
    ]
    assert data["num_speakers"] == 2, "清掉微段后按实际说话人重算人数"

    snapshot = json.loads((ws / SNAPSHOT).read_text(encoding="utf-8"))
    assert snapshot["version"] == corrections.CORRECTIONS_VERSION == 2
    assert snapshot["revision"] == 21, "迁移不是一次用户修订"
    fingerprint = corrections.diarization_fingerprint(
        data["segments"],
        requested_num_speakers=2,
        num_speakers=2,
        model="pyannote",
    )
    assert snapshot["base_fingerprint"] == fingerprint
    assert corrections.snapshot_state(data["segments"], snapshot, fingerprint) == "active"
    assert corrections.effective_segments(data["segments"], None, snapshot, fingerprint) == [
        {"speaker": "SPEAKER_01", "start": 0.2, "end": 0.8},
        {"speaker": "SPEAKER_00", "start": 0.8, "end": 1.3},
    ]

    backups = sorted((ws / migration.BACKUP_DIRNAME).iterdir())
    assert len(backups) == 1
    backup = backups[0]
    assert (backup / "diarization.json").read_bytes() == original_artifact
    assert (backup / "corrections.json").read_bytes() == original_snapshot
    info = json.loads((backup / "backup.json").read_text(encoding="utf-8"))
    assert info["workspace"] == "旧工作区"


def test_对已迁移工作区重复执行零改动(tmp_path):
    root = tmp_path / "workspaces"
    ws = make_legacy_workspace(root)
    migration.apply_migration(root)
    after_first = file_snapshot(ws)
    backups_after_first = sorted((ws / migration.BACKUP_DIRNAME).iterdir())

    assert migration.inspect_workspace(ws).needed is False
    assert migration.apply_migration(root) == []
    assert file_snapshot(ws) == after_first, "重复执行不得改动任何文件"
    assert sorted((ws / migration.BACKUP_DIRNAME).iterdir()) == backups_after_first, (
        "无改动时不应再生成备份"
    )


def test_自检失败触发整批回滚(tmp_path):
    root = tmp_path / "workspaces"
    ws = make_legacy_workspace(root)
    before = file_snapshot(ws)

    with pytest.raises(migration.MigrationError) as raised:
        migration.apply_migration(root, verify=lambda _name, _state: False)
    assert raised.value.rolled_back is True
    assert "自检失败" in str(raised.value)
    after = file_snapshot(ws)
    for rel, content in before.items():
        assert after[rel] == content, f"{rel} 必须恢复为迁移前内容"
    assert not any(rel.endswith(".migration.tmp") for rel in after)
    assert (ws / migration.BACKUP_DIRNAME).is_dir(), "回滚后保留备份供人工核对"


def test_备份失败时中止且不动原文件(tmp_path):
    root = tmp_path / "workspaces"
    ws = make_legacy_workspace(root)
    (ws / migration.BACKUP_DIRNAME).write_text("不是目录", encoding="utf-8")
    before = file_snapshot(ws)

    with pytest.raises(migration.MigrationError) as raised:
        migration.apply_migration(root)
    assert "备份失败" in str(raised.value)
    assert raised.value.rolled_back is False
    assert file_snapshot(ws) == before, "备份未成功不得改动原文件"


def test_已作废的版本1快照不会被迁移复活(tmp_path):
    root = tmp_path / "workspaces"
    ws = make_legacy_workspace(root)
    snapshot = json.loads((ws / SNAPSHOT).read_text(encoding="utf-8"))
    snapshot["base_fingerprint"] = "stale"
    (ws / SNAPSHOT).write_text(json.dumps(snapshot), encoding="utf-8")
    before_snapshot = (ws / SNAPSHOT).read_bytes()

    migration.apply_migration(root)

    data = json.loads((ws / ARTIFACT).read_text(encoding="utf-8"))
    assert data["segments"][0] == {"speaker": "SPEAKER_00", "start": 0.2, "end": 0.8}
    assert (ws / SNAPSHOT).read_bytes() == before_snapshot, "已作废快照不应被改写"
    fingerprint = corrections.diarization_fingerprint(
        data["segments"],
        requested_num_speakers=2,
        num_speakers=2,
        model="pyannote",
    )
    assert corrections.snapshot_state(data["segments"], snapshot, fingerprint) == (
        "invalidated"
    )
    assert migration.inspect_workspace(ws).needed is False, "不得反复要求迁移"


def test_时间轴与工作区列表显式提示需要迁移_迁移后校正照常生效(client, tmp_path):
    video = make_video(tmp_path, "迁移提示.mp4")
    task = run_to_analysis(client, video)
    ws = Path(task["workspace_dir"])
    artifact = json.loads((ws / ARTIFACT).read_text(encoding="utf-8"))
    raw = artifact["segments"]
    fingerprint = corrections.diarization_fingerprint(
        raw,
        requested_num_speakers=artifact.get("requested_num_speakers"),
        num_speakers=artifact.get("num_speakers"),
        model=artifact.get("model"),
    )
    corrected = [
        {"speaker": "SPEAKER_01", "start": raw[0]["start"], "end": raw[0]["end"]},
        *raw[1:],
    ]
    (ws / SNAPSHOT).write_text(
        json.dumps(
            {
                "version": 1,
                "base_fingerprint": fingerprint,
                "segments": corrected,
                "revision": 33,
            }
        ),
        encoding="utf-8",
    )

    data = client.get(f"/api/tasks/{task['id']}/diarization").json()
    assert data["correction"]["state"] == "needs_migration"
    assert "迁移" in data["correction"]["message"]
    assert data["correction"]["editable"] is False
    first = sorted(
        (seg for speaker in data["speakers"] for seg in speaker["segments"]),
        key=lambda seg: seg["start"],
    )[0]
    assert first["index"] == 0
    assert next(
        s["label"] for s in data["speakers"] if first in s["segments"]
    ) == "SPEAKER_00", "未迁移前旧校正不生效，但状态显式提示"

    item = {w["name"]: w for w in client.get("/api/workspaces").json()["workspaces"]}["迁移提示"]
    assert item["needs_migration"] is True

    migration.apply_migration(tmp_path / "workspaces")

    data = client.get(f"/api/tasks/{task['id']}/diarization").json()
    assert data["correction"]["state"] == "active"
    assert data["correction"]["message"] is None
    first = sorted(
        (seg for speaker in data["speakers"] for seg in speaker["segments"]),
        key=lambda seg: seg["start"],
    )[0]
    assert next(
        s["label"] for s in data["speakers"] if first in s["segments"]
    ) == "SPEAKER_01", "迁移后既有校正照常生效"

    item = {w["name"]: w for w in client.get("/api/workspaces").json()["workspaces"]}["迁移提示"]
    assert item["needs_migration"] is False


def test_无可编辑快照的未迁移工作区锁定编辑_迁移后恢复(client, tmp_path):
    """没有校正快照但分离产物未对齐网格：编辑锁定并提示迁移，迁移后恢复。"""
    video = make_video(tmp_path, "未迁移锁定.mp4")
    task = run_to_analysis(client, video)
    ws = Path(task["workspace_dir"])
    artifact = json.loads((ws / ARTIFACT).read_text(encoding="utf-8"))
    artifact["segments"] = [
        {"speaker": "SPEAKER_00", "start": 0.2385398981324278, "end": 0.7385398981324278},
        {"speaker": "SPEAKER_01", "start": 0.8314601018675722, "end": 1.3014601018675722},
    ]
    (ws / ARTIFACT).write_text(
        json.dumps(artifact, ensure_ascii=False), encoding="utf-8"
    )

    data = client.get(f"/api/tasks/{task['id']}/diarization").json()
    correction = data["correction"]
    # 没有快照可放弃：状态保持 none，但不可编辑并给出可读原因
    assert correction["state"] == "none"
    assert correction["editable"] is False
    assert correction["message"]
    assert "scripts/migrate_time_grid.py" in correction["message"]
    assert "0.1 秒时间网格" in correction["message"]
    assert correction["locked_reason"] == correction["message"]

    resp = client.put(
        f"/api/tasks/{task['id']}/segments/0",
        json={"results": [{"start": 0.2, "end": 0.7, "target": "SPEAKER_01"}]},
    )
    assert resp.status_code == 409, resp.text
    assert "scripts/migrate_time_grid.py" in resp.json()["detail"]
    assert not (ws / SNAPSHOT).is_file(), "锁定期间不得写入校正快照"

    migration.apply_migration(tmp_path / "workspaces")

    data = client.get(f"/api/tasks/{task['id']}/diarization").json()
    correction = data["correction"]
    assert correction["state"] == "none"
    assert correction["editable"] is True
    assert correction["message"] is None
    assert correction["locked_reason"] is None
