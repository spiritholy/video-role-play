"""替换时段 API 闭环：原子替换、相邻联动、重叠消解（含嵌套包含的拆分）、
压到 0.1 秒拒绝、首末段无联动、纯边界调整、无变化拒绝与网格吸附。"""

import json
from pathlib import Path

from app.inference import SpeakerSegment
from conftest import (
    CannedDiarizer,
    CannedTranscriber,
    make_client,
    make_video,
    run_to_analysis,
    wait_for,
)

SHARED = (
    SpeakerSegment("SPEAKER_00", 0.2, 0.9),
    SpeakerSegment("SPEAKER_01", 0.9, 1.3),
    SpeakerSegment("SPEAKER_00", 1.4, 1.8),
)


def timeline(client, task_id):
    resp = client.get(f"/api/tasks/{task_id}/diarization")
    assert resp.status_code == 200, resp.text
    return resp.json()


def segment_by_index(data, index):
    for speaker in data["speakers"]:
        for segment in speaker["segments"]:
            if segment["index"] == index:
                return speaker, segment
    raise AssertionError(f"没有时段索引 {index}")


def all_segments(data):
    return sorted(
        (s for speaker in data["speakers"] for s in speaker["segments"]),
        key=lambda s: (s["start"], s["end"]),
    )


def replace(client, task_id, index, results, start=None, end=None):
    body: dict = {"results": results}
    if start is not None:
        body["start"] = start
    if end is not None:
        body["end"] = end
    return client.put(f"/api/tasks/{task_id}/segments/{index}", json=body)


def snapshot_file(ws: Path) -> Path:
    return ws / "corrections.json"


def test_纯边界调整原子生效_相邻段同步退让(client, tmp_path):
    video = make_video(tmp_path)
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=SHARED)) as client:
        task = run_to_analysis(client, video)
        resp = replace(
            client,
            task["id"],
            0,
            [{"start": 0.2, "end": 1.0, "target": "SPEAKER_00"}],
            start=0.2,
            end=1.0,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["correction"]["state"] == "active"
        assert body["correction"]["revision"] == 1
        # 原段扩到 1.0，右侧时段起点同步后退，时间轴无重叠也无空洞
        assert segment_by_index(body, 0)[1] == {"start": 0.2, "end": 1.0, "index": 0}
        assert segment_by_index(body, 1)[1] == {"start": 1.0, "end": 1.3, "index": 1}
        assert segment_by_index(body, 2)[1] == {"start": 1.4, "end": 1.8, "index": 2}
        segments = all_segments(body)
        assert all(a["end"] <= b["start"] for a, b in zip(segments, segments[1:]))
        assert snapshot_file(Path(task["workspace_dir"])).is_file()
        assert timeline(client, task["id"]) == body


def test_边界调整与切分在同一次替换中原子生效(client, tmp_path):
    video = make_video(tmp_path)
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=SHARED)) as client:
        task = run_to_analysis(client, video)
        resp = replace(
            client,
            task["id"],
            0,
            [
                {"start": 0.2, "end": 0.6, "target": "SPEAKER_00"},
                {"start": 0.6, "end": 1.0, "target": "SPEAKER_01"},
            ],
            start=0.2,
            end=1.0,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["correction"]["revision"] == 1
        assert segment_by_index(body, 0)[1] == {"start": 0.2, "end": 0.6, "index": 0}
        assert segment_by_index(body, 1)[1] == {"start": 0.6, "end": 1.0, "index": 1}
        # 原右侧时段索引后移一位，起点仍同步到新边界
        assert segment_by_index(body, 2)[1] == {"start": 1.0, "end": 1.3, "index": 2}


def test_基础分离遗留的重叠时段被调整消解(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.2, 1.0),
        SpeakerSegment("SPEAKER_01", 0.9, 1.5),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        resp = replace(
            client,
            task["id"],
            0,
            [{"start": 0.2, "end": 1.1, "target": "SPEAKER_00"}],
            start=0.2,
            end=1.1,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert segment_by_index(body, 0)[1] == {"start": 0.2, "end": 1.1, "index": 0}
        assert segment_by_index(body, 1)[1] == {"start": 1.1, "end": 1.5, "index": 1}
        segments = all_segments(body)
        assert all(a["end"] <= b["start"] for a, b in zip(segments, segments[1:]))


NESTED = (
    SpeakerSegment("SPEAKER_00", 0.0, 10.0),
    SpeakerSegment("SPEAKER_01", 2.0, 6.0),
)


def test_嵌套重叠_调整起点把外层段拆成两段且索引不变(tmp_path):
    """邻居跨过整个新段（嵌套包含）：拆成左右两段，右段追加到列表末尾。

    原有时段不重排、索引不变——前端保存后按 index 重新定位依赖这一点。
    """
    video = make_video(tmp_path, duration=12)
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=NESTED)) as client:
        task = run_to_analysis(client, video)
        resp = replace(
            client,
            task["id"],
            1,
            [{"start": 3.0, "end": 6.0, "target": "SPEAKER_01"}],
            start=3.0,
            end=6.0,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        # 被拆的外层段左半段留在原索引，选中段索引不变
        assert segment_by_index(body, 0)[0]["label"] == "SPEAKER_00"
        assert segment_by_index(body, 0)[1] == {"start": 0.0, "end": 3.0, "index": 0}
        assert segment_by_index(body, 1)[0]["label"] == "SPEAKER_01"
        assert segment_by_index(body, 1)[1] == {"start": 3.0, "end": 6.0, "index": 1}
        # 右半段追加在末尾，保留原说话人
        assert segment_by_index(body, 2)[0]["label"] == "SPEAKER_00"
        assert segment_by_index(body, 2)[1] == {"start": 6.0, "end": 10.0, "index": 2}
        segments = all_segments(body)
        assert all(a["end"] <= b["start"] for a, b in zip(segments, segments[1:]))


def test_嵌套重叠_同时改起止消解两侧重叠(tmp_path):
    video = make_video(tmp_path, duration=12)
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=NESTED)) as client:
        task = run_to_analysis(client, video)
        resp = replace(
            client,
            task["id"],
            1,
            [{"start": 3.0, "end": 5.0, "target": "SPEAKER_01"}],
            start=3.0,
            end=5.0,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert segment_by_index(body, 0)[1] == {"start": 0.0, "end": 3.0, "index": 0}
        assert segment_by_index(body, 1)[1] == {"start": 3.0, "end": 5.0, "index": 1}
        assert segment_by_index(body, 2)[1] == {"start": 5.0, "end": 10.0, "index": 2}


def test_相邻时段压到零点一秒后再退让被拒且不产生保存(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.2, 0.9),
        SpeakerSegment("SPEAKER_01", 0.9, 1.1),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        ws = Path(task["workspace_dir"])
        resp = replace(
            client,
            task["id"],
            0,
            [{"start": 0.2, "end": 1.05, "target": "SPEAKER_00"}],
            start=0.2,
            end=1.05,
        )
        assert resp.status_code == 400, resp.text
        assert resp.json()["detail"] == "相邻时段将被压到不足 0.1 秒，无法调整"
        assert not snapshot_file(ws).is_file()
        data = timeline(client, task["id"])
        assert data["correction"]["state"] == "none"
        assert segment_by_index(data, 1)[1] == {"start": 0.9, "end": 1.1, "index": 1}

        # 恰好压到最短时长 0.1 秒仍允许
        resp = replace(
            client,
            task["id"],
            0,
            [{"start": 0.2, "end": 1.0, "target": "SPEAKER_00"}],
            start=0.2,
            end=1.0,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert segment_by_index(body, 1)[1] == {"start": 1.0, "end": 1.1, "index": 1}


def test_首段起点与末段终点调整不联动任何相邻段(client, tmp_path):
    video = make_video(tmp_path)
    task = run_to_analysis(client, video)
    resp = replace(
        client,
        task["id"],
        0,
        [{"start": 0.1, "end": 0.9, "target": "SPEAKER_00"}],
        start=0.1,
        end=0.9,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert segment_by_index(body, 0)[1] == {"start": 0.1, "end": 0.9, "index": 0}
    assert segment_by_index(body, 1)[1] == {"start": 1.0, "end": 1.3, "index": 1}
    assert segment_by_index(body, 2)[1] == {"start": 1.3, "end": 1.8, "index": 2}

    resp = replace(
        client,
        task["id"],
        2,
        [{"start": 1.3, "end": 2.0, "target": "SPEAKER_00"}],
        start=1.3,
        end=2.0,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert segment_by_index(body, 2)[1] == {"start": 1.3, "end": 2.0, "index": 2}
    assert body["duration"] == 2.0
    assert segment_by_index(body, 0)[1] == {"start": 0.1, "end": 0.9, "index": 0}
    assert segment_by_index(body, 1)[1] == {"start": 1.0, "end": 1.3, "index": 1}


def test_无变化的保存被拒且不产生新修订(client, tmp_path):
    video = make_video(tmp_path)
    task = run_to_analysis(client, video)
    ws = Path(task["workspace_dir"])
    no_change = [
        {"start": 0.2, "end": 0.9, "target": "SPEAKER_00"},
    ]
    resp = replace(client, task["id"], 0, no_change, start=0.2, end=0.9)
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "至少一个结果区间需改变归属，或外边界需发生变化"
    assert not snapshot_file(ws).is_file()

    # 先产生一次有效修订，再重复无变化保存：revision 不得增加
    resp = replace(
        client,
        task["id"],
        2,
        [{"start": 1.3, "end": 1.9, "target": "SPEAKER_00"}],
        start=1.3,
        end=1.9,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["correction"]["revision"] == 1
    resp = replace(client, task["id"], 2, [
        {"start": 1.3, "end": 1.9, "target": "SPEAKER_00"},
    ], start=1.3, end=1.9)
    assert resp.status_code == 400, resp.text
    data = timeline(client, task["id"])
    assert data["correction"]["revision"] == 1
    stored = json.loads(snapshot_file(ws).read_text(encoding="utf-8"))
    assert stored["revision"] == 1


def test_只改归属且起止缺省时与改派行为一致(client, tmp_path):
    video = make_video(tmp_path)
    task = run_to_analysis(client, video)
    resp = replace(
        client,
        task["id"],
        0,
        [{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["correction"]["revision"] == 1
    assert segment_by_index(body, 0)[0]["label"] == "SPEAKER_01"
    assert segment_by_index(body, 0)[1] == {"start": 0.2, "end": 0.9, "index": 0}
    # 起止缺省 + 多区间 = 今天的切分
    resp = replace(
        client,
        task["id"],
        2,
        [
            {"start": 1.3, "end": 1.5, "target": "SPEAKER_00"},
            {"start": 1.5, "end": 1.8, "target": "SPEAKER_01"},
        ],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["correction"]["revision"] == 2
    assert segment_by_index(body, 2)[0]["label"] == "SPEAKER_00"
    assert segment_by_index(body, 3)[1] == {"start": 1.5, "end": 1.8, "index": 3}


def test_请求边界吸附到时间网格(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.2, 0.9),
        SpeakerSegment("SPEAKER_01", 1.2, 1.5),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        resp = replace(
            client,
            task["id"],
            0,
            [{"start": 0.24, "end": 0.96, "target": "SPEAKER_00"}],
            start=0.24,
            end=0.96,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert segment_by_index(body, 0)[1] == {"start": 0.2, "end": 1.0, "index": 0}
        assert segment_by_index(body, 1)[1] == {"start": 1.2, "end": 1.5, "index": 1}
        for segment in all_segments(body):
            for key in ("start", "end"):
                assert abs(segment[key] * 10 - round(segment[key] * 10)) < 1e-9


def test_替换时段校验不存在的时段与非法请求(client, tmp_path):
    video = make_video(tmp_path)
    task = run_to_analysis(client, video)
    missing = replace(
        client,
        task["id"],
        99,
        [{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}],
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == "说话人时段不存在"

    # 结果区间为空 / 缺说话人 / 时间为负：协议层拒绝
    assert replace(client, task["id"], 0, []).status_code == 422
    assert replace(client, task["id"], 0, [{"start": 0.2, "end": 0.9}]).status_code == 422
    assert replace(
        client,
        task["id"],
        0,
        [{"start": -0.1, "end": 0.9, "target": "SPEAKER_01"}],
    ).status_code == 422


def test_工作区任务运行中替换时段锁定(tmp_path):
    video = make_video(tmp_path)
    transcriber = CannedTranscriber(gate=__import__("threading").Event())
    with make_client(tmp_path, transcriber=transcriber) as client:
        task = client.post("/api/tasks", json={"video_path": str(video)}).json()
        wait_for(
            lambda: next(
                s for s in client.get(f"/api/tasks/{task['id']}").json()["stages"]
                if s["id"] == "transcribe"
            )["status"] == "running"
        )
        resp = replace(
            client,
            task["id"],
            0,
            [{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}],
        )
        assert resp.status_code == 409, resp.text
        assert "排队中或运行中" in resp.json()["detail"]
        transcriber.gate.set()
        wait_for(
            lambda: client.get(f"/api/tasks/{task['id']}").json()["state"] == "completed"
        )
        assert replace(
            client,
            task["id"],
            0,
            [{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}],
        ).status_code == 200
