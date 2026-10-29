"""时段合并 API 闭环：段数减少/间隙纳入掩码/双上限截断/夹他人拒绝/重定位/锁定。"""

import json
from pathlib import Path

from app.inference import SpeakerSegment

from conftest import (
    CannedDiarizer,
    CannedTranscriber,
    erase_to_completion,
    make_client,
    make_video,
    run_to_analysis,
    wait_for,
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


def merge(client, task_id, index):
    return client.post(f"/api/tasks/{task_id}/segments/{index}/merge")


def all_segments(data):
    return sorted(
        (
            (sp["label"], s["start"], s["end"], s["index"])
            for sp in data["speakers"]
            for s in sp["segments"]
        ),
        key=lambda row: row[1],
    )


def test_合并同说话人连续碎段_段数减少且间隙纳入擦除掩码(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.2, 0.5),
        SpeakerSegment("SPEAKER_00", 0.6, 0.9),
        SpeakerSegment("SPEAKER_01", 1.0, 1.3),
        SpeakerSegment("SPEAKER_00", 1.4, 1.7),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        resp = merge(client, task["id"], 1)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["correction"]["state"] == "active"
        assert body["correction"]["revision"] == 1
        # 段数 4 → 3；两碎段之间的 0.1 秒间隙并入结果时段
        assert all_segments(body) == [
            ("SPEAKER_00", 0.2, 0.9, 0),
            ("SPEAKER_01", 1.0, 1.3, 1),
            ("SPEAKER_00", 1.4, 1.7, 2),
        ]
        assert body["merged"] == {
            "speaker": "SPEAKER_00",
            "start": 0.2,
            "end": 0.9,
            "index": 0,
        }

        # 擦除掩码立即读取合并后的生效时段：原本两段之间的 0.5–0.6 秒
        # 不擦除，合并后整段 [0.2, 0.9] 都在掩码里。
        erase_to_completion(client, task["id"], ["SPEAKER_00"])
        ws = Path(task["workspace_dir"])
        manifest = json.loads((ws / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["mask_erase"]["intervals"] == [
            [0.2, 0.9],
            [1.4, 1.7],
        ]
        script = (ws / "05-mask-erase" / "mask_filter.txt").read_text(encoding="utf-8")
        assert "between(t,0.2,0.9)" in script
        assert "between(t,0.2,0.5)" not in script


def test_合并后重定位信息在索引前移后仍指向合并结果(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.2, 0.5),
        SpeakerSegment("SPEAKER_01", 0.6, 0.9),
        SpeakerSegment("SPEAKER_00", 1.0, 1.3),
        SpeakerSegment("SPEAKER_00", 1.4, 1.7),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        # 选中链尾 index 3，合并后该段前移到 index 2：不能沿用旧 index。
        resp = merge(client, task["id"], 3)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["merged"] == {
            "speaker": "SPEAKER_00",
            "start": 1.0,
            "end": 1.7,
            "index": 2,
        }
        speaker, segment = segment_by_index(body, body["merged"]["index"])
        assert speaker["label"] == "SPEAKER_00"
        assert segment == {"start": 1.0, "end": 1.7, "index": 2}
        assert all_segments(body) == [
            ("SPEAKER_00", 0.2, 0.5, 0),
            ("SPEAKER_01", 0.6, 0.9, 1),
            ("SPEAKER_00", 1.0, 1.7, 2),
        ]


def test_每一步优先向间隙更小的一侧扩展(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.0, 1.0),
        SpeakerSegment("SPEAKER_00", 3.5, 4.0),
        SpeakerSegment("SPEAKER_00", 4.5, 5.0),
        SpeakerSegment("SPEAKER_00", 5.5, 6.0),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        # 左侧间隙 2.5 秒，右侧两步各 0.5 秒：先收右侧，累计 1.0 秒后
        # 左侧 2.5 秒会超出 3 秒预算，链落在 [3.5, 6]。
        resp = merge(client, task["id"], 1)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["merged"] == {
            "speaker": "SPEAKER_00",
            "start": 3.5,
            "end": 6.0,
            "index": 1,
        }
        assert all_segments(body) == [
            ("SPEAKER_00", 0.0, 1.0, 0),
            ("SPEAKER_00", 3.5, 6.0, 1),
        ]


def test_单间隙超过3秒在该处截断_恰好3秒仍可合并(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.0, 1.0),
        SpeakerSegment("SPEAKER_00", 1.2, 2.0),
        SpeakerSegment("SPEAKER_00", 5.2, 6.0),  # 与 [0,2] 的间隙 3.2 秒
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        resp = merge(client, task["id"], 0)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["merged"]["start"] == 0.0
        assert body["merged"]["end"] == 2.0
        assert all_segments(body) == [
            ("SPEAKER_00", 0.0, 2.0, 0),
            ("SPEAKER_00", 5.2, 6.0, 1),
        ]

    allowed = make_video(tmp_path, "恰好三秒.mp4")
    turns = (
        SpeakerSegment("SPEAKER_00", 0.0, 1.0),
        SpeakerSegment("SPEAKER_00", 4.0, 5.0),  # 间隙恰好 3 秒
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, allowed)
        resp = merge(client, task["id"], 0)
        assert resp.status_code == 200, resp.text
        assert resp.json()["merged"] == {
            "speaker": "SPEAKER_00",
            "start": 0.0,
            "end": 5.0,
            "index": 0,
        }


def test_单间隙超限且无其他邻居_拒绝并给出可读原因(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.0, 1.0),
        SpeakerSegment("SPEAKER_00", 4.1, 5.0),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        resp = merge(client, task["id"], 0)
        assert resp.status_code == 400, resp.text
        assert resp.json()["detail"] == "同说话人相邻时段的间隙超过 3 秒，无法合并"
        assert not (Path(task["workspace_dir"]) / "corrections.json").is_file()


def test_累计间隙超过3秒截断_截断后可继续合并(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.0, 1.0),
        SpeakerSegment("SPEAKER_00", 2.2, 3.0),
        SpeakerSegment("SPEAKER_00", 4.4, 5.0),
        SpeakerSegment("SPEAKER_00", 6.6, 7.0),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        # 间隙 1.2 + 1.4 = 2.6 秒可纳入；再加 1.6 秒会超 3 秒预算。
        first = merge(client, task["id"], 0)
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["merged"] == {
            "speaker": "SPEAKER_00",
            "start": 0.0,
            "end": 5.0,
            "index": 0,
        }
        assert all_segments(body) == [
            ("SPEAKER_00", 0.0, 5.0, 0),
            ("SPEAKER_00", 6.6, 7.0, 1),
        ]

        # 截断后对新时段再按一次：间隙 1.6 秒在单次上限内，继续拼合。
        second = merge(client, task["id"], body["merged"]["index"])
        assert second.status_code == 200, second.text
        body = second.json()
        assert body["correction"]["revision"] == 2
        assert body["merged"] == {
            "speaker": "SPEAKER_00",
            "start": 0.0,
            "end": 7.0,
            "index": 0,
        }
        assert all_segments(body) == [("SPEAKER_00", 0.0, 7.0, 0)]


def test_中间夹其他说话人时段时在该侧停下_不吞并他人区间(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.0, 1.0),
        SpeakerSegment("SPEAKER_01", 2.0, 3.0),
        SpeakerSegment("SPEAKER_00", 5.0, 6.0),
        SpeakerSegment("SPEAKER_00", 6.5, 7.0),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        resp = merge(client, task["id"], 2)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["merged"] == {
            "speaker": "SPEAKER_00",
            "start": 5.0,
            "end": 7.0,
            "index": 2,
        }
        # SPEAKER_01 的 [2.0, 3.0] 与更早的 [0.0, 1.0] 都不被吞并。
        assert all_segments(body) == [
            ("SPEAKER_00", 0.0, 1.0, 0),
            ("SPEAKER_01", 2.0, 3.0, 1),
            ("SPEAKER_00", 5.0, 7.0, 2),
        ]


def test_两侧都夹其他说话人时段_拒绝合并(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_01", 0.0, 1.0),
        SpeakerSegment("SPEAKER_00", 2.0, 3.0),
        SpeakerSegment("SPEAKER_01", 4.0, 5.0),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        task = run_to_analysis(client, video)
        resp = merge(client, task["id"], 1)
        assert resp.status_code == 400, resp.text
        assert resp.json()["detail"] == "没有可合并的同说话人相邻时段"
        assert not (Path(task["workspace_dir"]) / "corrections.json").is_file()


def test_合并随工作区持久化继承_重新分离后作废并锁定(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.2, 0.5),
        SpeakerSegment("SPEAKER_00", 0.6, 0.9),
        SpeakerSegment("SPEAKER_01", 1.0, 1.3),
    )
    with make_client(tmp_path, diarizer=CannedDiarizer(turns=turns)) as client:
        first = run_to_analysis(client, video)
        assert merge(client, first["id"], 0).status_code == 200

        second = run_to_analysis(client, video)
        data = timeline(client, second["id"])
        assert data["correction"]["state"] == "active"
        assert all_segments(data) == [
            ("SPEAKER_00", 0.2, 0.9, 0),
            ("SPEAKER_01", 1.0, 1.3, 1),
        ]

        third = run_to_analysis(client, video, num_speakers=4)
        data = timeline(client, third["id"])
        assert data["correction"]["state"] == "invalidated"
        locked = merge(client, third["id"], 0)
        assert locked.status_code == 409, locked.text
        assert "已作废" in locked.json()["detail"]


def test_工作区任务运行中合并锁定(tmp_path):
    video = make_video(tmp_path)
    turns = (
        SpeakerSegment("SPEAKER_00", 0.2, 0.5),
        SpeakerSegment("SPEAKER_00", 0.6, 0.9),
        SpeakerSegment("SPEAKER_01", 1.0, 1.3),
    )
    transcriber = CannedTranscriber(gate=__import__("threading").Event())
    with make_client(
        tmp_path, diarizer=CannedDiarizer(turns=turns), transcriber=transcriber
    ) as client:
        task = client.post("/api/tasks", json={"video_path": str(video)}).json()
        wait_for(
            lambda: next(
                s for s in client.get(f"/api/tasks/{task['id']}").json()["stages"]
                if s["id"] == "transcribe"
            )["status"] == "running"
        )
        data = timeline(client, task["id"])
        assert data["correction"]["editable"] is False
        resp = merge(client, task["id"], 0)
        assert resp.status_code == 409, resp.text
        assert "排队中或运行中" in resp.json()["detail"]
        transcriber.gate.set()
        wait_for(
            lambda: client.get(f"/api/tasks/{task['id']}").json()["state"] == "completed"
        )
        assert merge(client, task["id"], 0).status_code == 200
