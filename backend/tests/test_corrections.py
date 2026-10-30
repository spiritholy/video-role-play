"""人工校正核心逻辑：生效时段优先级、改派与新建说话人（纯函数）。"""

import pytest

from app.corrections import (
    CORRECTIONS_VERSION,
    apply_segment_delete,
    apply_segment_replace,
    diarization_fingerprint,
    effective_segments,
    next_speaker_label,
    snapshot_state,
    apply_voiceprint_merge,
    apply_voiceprint_reassign,
    apply_voiceprint_rename,
)

BASE = [
    {"speaker": "SPEAKER_00", "start": 0.2, "end": 0.9},
    {"speaker": "SPEAKER_01", "start": 0.95, "end": 1.25},
    {"speaker": "SPEAKER_00", "start": 1.3, "end": 1.8},
]


def test_生效时段以完整校正快照优先():
    snapshot = {
        "version": CORRECTIONS_VERSION,
        "base_fingerprint": diarization_fingerprint(BASE),
        "segments": BASE[:1] + [{"speaker": "SPEAKER_01", "start": 1.3, "end": 1.8}],
    }
    recognition = {"segments": BASE[1:]}
    assert effective_segments(BASE, recognition, snapshot) == snapshot["segments"]
    assert effective_segments(BASE, recognition, None) == BASE[1:]
    assert effective_segments(BASE, recognition, {}) == BASE[1:]  # 无效快照回自动分析


def test_替换端点整段改派保持原始区间并返回新快照():
    """旧改派端点的等价行为：单结果区间、起止缺省即整段改派。"""
    snapshot = apply_segment_replace(
        BASE, None, 0, [{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}]
    )
    assert snapshot["segments"][0] == {"speaker": "SPEAKER_01", "start": 0.2, "end": 0.9}
    assert snapshot["segments"][1:] == BASE[1:]
    assert snapshot["revision"] == 1
    assert snapshot["base_fingerprint"] == diarization_fingerprint(BASE)
    # 纯函数不改输入
    assert BASE[0]["speaker"] == "SPEAKER_00"


def test_替换端点整段改派新建说话人顺延编号():
    label = next_speaker_label(BASE)
    assert label == "SPEAKER_02"
    snapshot = apply_segment_replace(
        BASE,
        None,
        2,
        [{"start": 1.3, "end": 1.8, "target": "__new__", "slot": "新角色"}],
    )
    assert snapshot["segments"][2]["speaker"] == "SPEAKER_02"
    # 新编号从全部已知标签里顺延，不与历史新建标签冲突
    assert next_speaker_label(snapshot["segments"]) == "SPEAKER_03"


def test_重复保存覆盖且快照版本递增():
    first = apply_segment_replace(
        BASE, None, 0, [{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}]
    )
    second = apply_segment_replace(
        BASE, first, 0, [{"start": 0.2, "end": 0.9, "target": "SPEAKER_00"}]
    )
    assert second["revision"] == 2
    assert second["segments"] == BASE
    # 目标与当前相同：没有任何归属/边界变化，拒绝保存
    with pytest.raises(ValueError, match="需改变归属，或外边界需发生变化"):
        apply_segment_replace(
            BASE, second, 0, [{"start": 0.2, "end": 0.9, "target": "SPEAKER_00"}]
        )


def test_快照状态按基础分离指纹作废():
    fingerprint = diarization_fingerprint(BASE)
    snapshot = {
        "version": CORRECTIONS_VERSION,
        "base_fingerprint": fingerprint,
        "segments": BASE,
        "revision": 3,
    }
    assert snapshot_state(BASE, snapshot) == "active"
    changed = BASE[:-1] + [{"speaker": "SPEAKER_00", "start": 1.3, "end": 1.9}]
    assert snapshot_state(changed, snapshot) == "invalidated"
    assert snapshot_state(BASE, {"segments": BASE}) == "invalidated"
    assert snapshot_state(BASE, None) == "none"


def test_版本1快照显式标记需要迁移而不是静默失配():
    """ADR-0009：迁移前版本 1 快照要能被界面识别为「需要迁移」。"""
    legacy = {
        "version": 1,
        "base_fingerprint": diarization_fingerprint(BASE),
        "segments": BASE,
        "revision": 21,
    }
    assert snapshot_state(BASE, legacy) == "needs_migration"
    # 未迁移前校正不参与生效时段，但状态是显式的、可提示的
    assert effective_segments(BASE, None, legacy) == BASE
    # 旧版本且指纹已失配：本就是作废校正，迁移不应把它误报成需要迁移
    stale = {**legacy, "base_fingerprint": "stale"}
    assert snapshot_state(BASE, stale) == "invalidated"
    # 结构非法的版本 1 快照仍按作废处理，不误报成需要迁移
    corrupt = {"version": 1, "segments": [{"speaker": "SPEAKER_00", "start": 1, "end": 0}]}
    assert snapshot_state(BASE, corrupt) == "invalidated"


def test_重叠时段快照仍视为有效():
    """基础分离可能产生相邻/嵌套重叠（如 pyannote 输出），快照继承后不应
    因重叠整体作废：否则任何校正写入都会立刻被锁定。"""
    base = [
        {"speaker": "SPEAKER_00", "start": 0.2, "end": 0.9},
        {"speaker": "SPEAKER_01", "start": 0.95, "end": 1.25},
        {"speaker": "SPEAKER_01", "start": 2.0, "end": 4.0},
        {"speaker": "SPEAKER_00", "start": 2.5, "end": 2.8},
    ]
    snapshot = {
        "version": CORRECTIONS_VERSION,
        "base_fingerprint": diarization_fingerprint(base),
        "segments": base,
    }
    assert snapshot_state(base, snapshot) == "active"
    assert effective_segments(base, None, snapshot) == snapshot["segments"]


def test_最短时长零点一秒在生效时段校验中强制():
    """最短 0.1 秒是全项目不变量，快照里出现亚刻度段即整份作废。"""

    def snapshot_of(segments, base=BASE):
        return {
            "version": CORRECTIONS_VERSION,
            "base_fingerprint": diarization_fingerprint(base),
            "segments": segments,
        }

    too_short = BASE + [{"speaker": "SPEAKER_01", "start": 1.9, "end": 1.95}]
    assert snapshot_state(BASE, snapshot_of(too_short)) == "invalidated"

    # 恰好一个刻度：0.3 - 0.2 的浮点差略小于 0.1，容差内仍应有效
    exact = [{"speaker": "SPEAKER_00", "start": 0.2, "end": 0.3}]
    assert snapshot_state(exact, snapshot_of(exact, base=exact)) == "active"


def test_结构非法时段仍判作废():
    """放宽重叠后仍保留结构校验：类型/有限数值/start<end/非空说话人。"""
    for bad in (
        [{"speaker": "SPEAKER_00", "start": 0.9, "end": 0.2}],  # start >= end
        [{"speaker": "", "start": 0.2, "end": 0.9}],  # 空说话人
        [{"speaker": "SPEAKER_00", "start": float("nan"), "end": 0.9}],  # 非有限
        [{"speaker": 123, "start": 0.2, "end": 0.9}],  # 说话人类型非法
    ):
        snapshot = {
            "version": CORRECTIONS_VERSION,
            "base_fingerprint": diarization_fingerprint(bad),
            "segments": bad,
        }
        assert snapshot_state(bad, snapshot) == "invalidated"


def test_删除会留下结构非法时段时拒绝生成快照():
    """删除护栏：不写一份写入即作废的快照（结构非法时抛 ValueError）。"""
    base = [
        {"speaker": "SPEAKER_00", "start": 0.2, "end": 0.9},
        {"speaker": "SPEAKER_01", "start": 1.0, "end": 0.5},
    ]
    with pytest.raises(ValueError, match="无法生成有效校正快照"):
        apply_segment_delete(base, None, 0, diarization_fingerprint(base))


def test_声纹改派建议按时段并入并允许命名目标():
    snapshot = apply_voiceprint_reassign(
        BASE,
        None,
        {
            "type": "reassign",
            "from_label": "SPEAKER_00",
            "to_label": "Ross",
            "start": 0.2,
            "end": 0.9,
        },
    )
    assert snapshot["segments"][0] == {"speaker": "Ross", "start": 0.2, "end": 0.9}
    assert snapshot["segments"][1:] == BASE[1:]
    assert snapshot["revision"] == 1


def test_声纹合并建议把非规范簇并入规范标签():
    suggestion = {
        "type": "merge",
        "labels": ["SPEAKER_00", "SPEAKER_01"],
        "canonical": "SPEAKER_01",
    }
    snapshot = apply_voiceprint_merge(BASE, None, suggestion)
    assert all(s["speaker"] == "SPEAKER_01" for s in snapshot["segments"])
    assert [s["start"] for s in snapshot["segments"]] == [0.2, 0.95, 1.3]


def test_接受命名建议写入校正快照且不改时段():
    snapshot = apply_voiceprint_rename(BASE, None, "SPEAKER_00", "Ross")
    assert snapshot["segments"] == BASE
    assert snapshot["renames"] == {"SPEAKER_00": "Ross"}
    assert snapshot["revision"] == 1
    assert apply_voiceprint_rename(BASE, snapshot, "SPEAKER_01", "Rachel")[
        "renames"
    ] == {"SPEAKER_00": "Ross", "SPEAKER_01": "Rachel"}


# --- 替换时段：一次写入新的起止与完整结果区间 -------------------------------

GRID_BASE = [
    {"speaker": "SPEAKER_00", "start": 0.2, "end": 0.9},
    {"speaker": "SPEAKER_01", "start": 1.0, "end": 1.3},
    {"speaker": "SPEAKER_00", "start": 1.3, "end": 1.8},
]


def replace(segments=GRID_BASE, snapshot=None, index=0, results=(), **bounds):
    return apply_segment_replace(
        segments, snapshot, index, list(results), **bounds
    )


def test_替换时段_只改归属且外边界不变与改派完全一致():
    snapshot = replace(
        index=0, results=[{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}]
    )
    assert snapshot["segments"][0] == {
        "speaker": "SPEAKER_01", "start": 0.2, "end": 0.9,
    }
    assert snapshot["segments"][1:] == GRID_BASE[1:]
    assert snapshot["revision"] == 1
    assert snapshot["base_fingerprint"] == diarization_fingerprint(GRID_BASE)
    assert snapshot["created_labels"] == []


def test_替换时段_只改外边界且归属全不变时被接受():
    snapshot = replace(
        index=2,
        start=1.3,
        end=1.9,
        results=[{"start": 1.3, "end": 1.9, "target": "SPEAKER_00"}],
    )
    assert snapshot["segments"][2] == {
        "speaker": "SPEAKER_00", "start": 1.3, "end": 1.9,
    }
    assert snapshot["segments"][:2] == GRID_BASE[:2]
    assert snapshot["revision"] == 1


def test_替换时段_区间归属与外边界三者全同时拒绝():
    with pytest.raises(ValueError, match="需改变归属，或外边界需发生变化"):
        replace(
            index=0,
            results=[{"start": 0.2, "end": 0.9, "target": "SPEAKER_00"}],
        )
    # 外边界未变、只把同一归属拆成多段：同样没有可保存的变化
    with pytest.raises(ValueError, match="需改变归属，或外边界需发生变化"):
        replace(
            index=0,
            results=[
                {"start": 0.2, "end": 0.5, "target": "SPEAKER_00"},
                {"start": 0.5, "end": 0.9, "target": "SPEAKER_00"},
            ],
        )


def test_替换时段_结果区间必须精确覆盖请求的起止():
    with pytest.raises(ValueError, match="必须精确覆盖请求的起止"):
        replace(index=0, results=[{"start": 0.3, "end": 0.9, "target": "SPEAKER_01"}])
    with pytest.raises(ValueError, match="必须精确覆盖请求的起止"):
        replace(
            index=0,
            start=0.2,
            end=1.0,
            results=[{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}],
        )


def test_替换时段_结果区间必须按时间连续():
    with pytest.raises(ValueError, match="连续且精确覆盖请求的起止"):
        replace(
            index=0,
            results=[
                {"start": 0.2, "end": 0.5, "target": "SPEAKER_00"},
                {"start": 0.6, "end": 0.9, "target": "SPEAKER_01"},
            ],
        )
    with pytest.raises(ValueError, match="连续且互不重叠"):
        replace(
            index=0,
            results=[
                {"start": 0.2, "end": 0.6, "target": "SPEAKER_00"},
                {"start": 0.5, "end": 0.9, "target": "SPEAKER_01"},
            ],
        )


def test_替换时段_每个结果区间至少零点一秒():
    # 0.24 吸附到 0.2 后首个区间退化为零宽，必须拒绝而非静默丢弃
    with pytest.raises(ValueError, match="每个结果区间至少 0.1 秒"):
        replace(
            index=0,
            results=[
                {"start": 0.2, "end": 0.24, "target": "SPEAKER_00"},
                {"start": 0.24, "end": 0.9, "target": "SPEAKER_01"},
            ],
        )


def test_替换时段_请求起止非法时拒绝():
    with pytest.raises(ValueError, match="请求的起止时间非法"):
        replace(index=0, start=0.9, end=0.9)
    with pytest.raises(ValueError, match="请求的起止时间非法"):
        replace(index=0, start=-0.1, end=0.9)


def test_替换时段_校验不存在的时段与说话人():
    with pytest.raises(ValueError, match="说话人时段不存在"):
        replace(index=99, results=[{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}])
    with pytest.raises(ValueError, match="说话人不存在: SPEAKER_99"):
        replace(index=0, results=[{"start": 0.2, "end": 0.9, "target": "SPEAKER_99"}])


# --- 替换时段：相邻时段共享交接边界 -----------------------------------------

SHARED = [
    {"speaker": "SPEAKER_00", "start": 0.2, "end": 0.9},
    {"speaker": "SPEAKER_01", "start": 0.9, "end": 1.3},
    {"speaker": "SPEAKER_00", "start": 1.4, "end": 1.8},
]


def test_替换时段_调整结束联动右侧时段起点():
    snapshot = replace(
        segments=SHARED,
        index=0,
        start=0.2,
        end=1.0,
        results=[{"start": 0.2, "end": 1.0, "target": "SPEAKER_00"}],
    )
    assert snapshot["segments"][0] == {
        "speaker": "SPEAKER_00", "start": 0.2, "end": 1.0,
    }
    assert snapshot["segments"][1] == {
        "speaker": "SPEAKER_01", "start": 1.0, "end": 1.3,
    }
    assert snapshot["segments"][2] == SHARED[2]


def test_替换时段_调整起始联动左侧时段终点():
    snapshot = replace(
        segments=SHARED,
        index=1,
        start=1.0,
        end=1.3,
        results=[{"start": 1.0, "end": 1.3, "target": "SPEAKER_01"}],
    )
    assert snapshot["segments"][0] == {
        "speaker": "SPEAKER_00", "start": 0.2, "end": 1.0,
    }
    assert snapshot["segments"][1]["start"] == 1.0


def test_替换时段_调整把基础分离遗留的重叠消解():
    overlap_base = [
        {"speaker": "SPEAKER_00", "start": 0.2, "end": 1.0},
        {"speaker": "SPEAKER_01", "start": 0.9, "end": 1.5},
    ]
    # 原重叠 [0.9, 1.0]：把前段终点推进到 1.1 时，右侧时段起点同步后退，
    # 重叠被消解为一条共享边界，而不是扩大重叠。
    snapshot = replace(
        segments=overlap_base,
        index=0,
        start=0.2,
        end=1.1,
        results=[{"start": 0.2, "end": 1.1, "target": "SPEAKER_00"}],
    )
    assert snapshot["segments"][0]["end"] == 1.1
    assert snapshot["segments"][1]["start"] == 1.1
    ordered = sorted(snapshot["segments"], key=lambda s: s["start"])
    assert all(a["end"] <= b["start"] for a, b in zip(ordered, ordered[1:]))


def test_替换时段_相邻段被压到不足一刻度时拒绝():
    compressible = [
        {"speaker": "SPEAKER_00", "start": 0.2, "end": 0.9},
        {"speaker": "SPEAKER_01", "start": 0.9, "end": 1.1},
    ]
    with pytest.raises(ValueError, match="相邻时段将被压到不足 0.1 秒"):
        replace(
            segments=compressible,
            index=0,
            start=0.2,
            end=1.05,
            results=[{"start": 0.2, "end": 1.05, "target": "SPEAKER_00"}],
        )
    # 恰好压到 0.1 秒仍允许，再退让才拒绝
    snapshot = replace(
        segments=compressible,
        index=0,
        start=0.2,
        end=1.0,
        results=[{"start": 0.2, "end": 1.0, "target": "SPEAKER_00"}],
    )
    assert snapshot["segments"][1] == {
        "speaker": "SPEAKER_01", "start": 1.0, "end": 1.1,
    }


def test_替换时段_首段起点与末段终点无联动只改变覆盖范围():
    first = replace(
        index=0,
        start=0.1,
        results=[{"start": 0.1, "end": 0.9, "target": "SPEAKER_00"}],
    )
    assert first["segments"][0]["start"] == 0.1
    assert first["segments"][1:] == GRID_BASE[1:]

    last = replace(
        index=2,
        end=2.0,
        results=[{"start": 1.3, "end": 2.0, "target": "SPEAKER_00"}],
    )
    assert last["segments"][2]["end"] == 2.0
    assert last["segments"][:2] == GRID_BASE[:2]


def test_替换时段_未触及邻居的空隙调整不联动():
    gapped = [
        {"speaker": "SPEAKER_00", "start": 0.2, "end": 0.9},
        {"speaker": "SPEAKER_01", "start": 1.2, "end": 1.5},
    ]
    snapshot = replace(
        segments=gapped,
        index=0,
        start=0.2,
        end=1.0,
        results=[{"start": 0.2, "end": 1.0, "target": "SPEAKER_00"}],
    )
    assert snapshot["segments"][0]["end"] == 1.0
    assert snapshot["segments"][1] == gapped[1]


def test_替换时段_只改归属时不联动相邻时段():
    snapshot = replace(
        segments=SHARED,
        index=0,
        results=[{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}],
    )
    assert snapshot["segments"][1] == SHARED[1]


# --- 替换时段：嵌套重叠（邻居跨过整个新段）拆成左右两段 ---------------------

NESTED = [
    {"speaker": "SPEAKER_00", "start": 0.0, "end": 10.0},
    {"speaker": "SPEAKER_01", "start": 2.0, "end": 6.0},
]


def test_替换时段_嵌套重叠原地留左段并把右段追加到末尾():
    snapshot = replace(
        segments=NESTED,
        index=1,
        start=3.0,
        end=6.0,
        results=[{"start": 3.0, "end": 6.0, "target": "SPEAKER_01"}],
    )
    assert snapshot["segments"] == [
        {"speaker": "SPEAKER_00", "start": 0.0, "end": 3.0},
        {"speaker": "SPEAKER_01", "start": 3.0, "end": 6.0},
        # 右段追加在列表末尾：原有时段索引不变，前端按 index 重新定位
        {"speaker": "SPEAKER_00", "start": 6.0, "end": 10.0},
    ]


def test_替换时段_嵌套重叠同时改两端拆分两侧():
    snapshot = replace(
        segments=NESTED,
        index=1,
        start=3.0,
        end=5.0,
        results=[{"start": 3.0, "end": 5.0, "target": "SPEAKER_01"}],
    )
    assert [s["start"] for s in snapshot["segments"]] == [0.0, 3.0, 5.0]
    assert [s["end"] for s in snapshot["segments"]] == [3.0, 5.0, 10.0]


def test_替换时段_嵌套拆分时不足一刻度的一侧被丢弃():
    """off-grid 只读数据下某一侧不足 0.1 秒：丢弃该侧而不是留下非法段。"""
    nested = [
        {"speaker": "SPEAKER_00", "start": 0.0, "end": 10.04},
        {"speaker": "SPEAKER_01", "start": 2.0, "end": 6.0},
    ]
    snapshot = replace(
        segments=nested,
        index=1,
        start=2.0,
        end=10.0,
        results=[{"start": 2.0, "end": 10.0, "target": "SPEAKER_01"}],
    )
    assert snapshot["segments"] == [
        {"speaker": "SPEAKER_00", "start": 0.0, "end": 2.0},
        {"speaker": "SPEAKER_01", "start": 2.0, "end": 10.0},
    ]


# --- 替换时段：缺省外边界沿用原值，不静默改写 -------------------------------


def test_替换时段_网格基线纯改派不传起止时外边界完全不变():
    snapshot = replace(
        index=0, results=[{"start": 0.2, "end": 0.9, "target": "SPEAKER_01"}]
    )
    assert snapshot["segments"][0] == {
        "speaker": "SPEAKER_01", "start": 0.2, "end": 0.9,
    }
    assert snapshot["segments"][1:] == GRID_BASE[1:]


def test_替换时段_off_grid只读数据缺省外边界不静默吸附网格():
    """缺省起止保留原边界精确值：off-grid 数据不再被悄悄吸附成网格值。"""
    off_grid = [
        {"speaker": "SPEAKER_00", "start": 0.2385398981324278, "end": 0.7385398981324278},
        {"speaker": "SPEAKER_01", "start": 1.0, "end": 1.5},
    ]
    with pytest.raises(ValueError, match="精确覆盖请求的起止"):
        replace(
            segments=off_grid,
            index=0,
            results=[{"start": 0.2, "end": 0.7, "target": "SPEAKER_01"}],
        )


# --- 替换时段：时间网格、新建槽位与快照继承 ---------------------------------

def test_替换时段_请求与结果边界吸附到零点一秒网格():
    snapshot = replace(
        index=2,
        start=1.34,
        end=1.86,
        results=[{"start": 1.34, "end": 1.86, "target": "SPEAKER_00"}],
    )
    assert snapshot["segments"][2]["start"] == 1.3
    assert snapshot["segments"][2]["end"] == 1.9
    for seg in snapshot["segments"]:
        for key in ("start", "end"):
            assert abs(seg[key] * 10 - round(seg[key] * 10)) < 1e-9


def test_替换时段_结果区间内部边界同样吸附到网格():
    snapshot = replace(
        index=0,
        start=0.2,
        end=0.9,
        results=[
            {"start": 0.2, "end": 0.54, "target": "SPEAKER_00"},
            {"start": 0.54, "end": 0.9, "target": "SPEAKER_01"},
        ],
    )
    assert snapshot["segments"][0] == {
        "speaker": "SPEAKER_00", "start": 0.2, "end": 0.5,
    }
    assert snapshot["segments"][1] == {
        "speaker": "SPEAKER_01", "start": 0.5, "end": 0.9,
    }


def test_替换时段_新建槽位顺延编号并保留历史标签():
    first = replace(
        index=0,
        results=[{"start": 0.2, "end": 0.9, "target": "__new__", "slot": "新角色"}],
    )
    assert first["segments"][0]["speaker"] == "SPEAKER_02"
    assert first["created_labels"] == ["SPEAKER_02"]
    assert first["revision"] == 1

    second = replace(
        snapshot=first,
        index=0,
        results=[{"start": 0.2, "end": 0.9, "target": "__new__", "slot": "另一个"}],
    )
    assert second["segments"][0]["speaker"] == "SPEAKER_03"
    assert second["created_labels"] == ["SPEAKER_02", "SPEAKER_03"]
    assert second["revision"] == 2


def test_替换时段_新建说话人必须指定槽位():
    with pytest.raises(ValueError, match="新建说话人必须指定槽位"):
        replace(
            index=0,
            results=[{"start": 0.2, "end": 0.9, "target": "__new__"}],
        )


def test_替换时段_联动作用于生效快照且继承修订号与历史标签():
    active = {
        "version": CORRECTIONS_VERSION,
        "base_fingerprint": diarization_fingerprint(GRID_BASE),
        "segments": SHARED,
        "created_labels": ["SPEAKER_05"],
        "revision": 4,
    }
    snapshot = replace(
        snapshot=active,
        index=0,
        start=0.2,
        end=1.0,
        results=[{"start": 0.2, "end": 1.0, "target": "SPEAKER_00"}],
    )
    assert snapshot["revision"] == 5
    assert snapshot["created_labels"] == ["SPEAKER_05"]
    assert snapshot["segments"][1]["start"] == 1.0
    # 不修改输入的生效快照
    assert active["segments"] == SHARED
