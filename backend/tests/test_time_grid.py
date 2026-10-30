"""0.1 秒时间网格：边界舍入、微段清理与掩码时间格式（纯函数接缝）。"""

import math

from app.inference import SpeakerSegment
from app.pipeline import build_mix_filter
from app.timegrid import GRID_SECONDS, round_and_cleanup, round_to_grid


def on_grid(value: float) -> bool:
    return math.isclose(value * 10, round(value * 10), abs_tol=1e-6)


def test_帧网格浮点舍入到最近零点一秒刻度():
    # 实测 pyannote 帧步长 0.016978，边界形如这些值
    assert round_to_grid(0.7385398981324278) == 0.7
    assert round_to_grid(1.3014601018675722) == 1.3
    assert round_to_grid(0.4738378378378379) == 0.5


def test_已在网格上的值舍入后不变():
    for ticks in range(0, 100):
        value = ticks / 10
        assert round_to_grid(value) == value


def segs(*rows: tuple[str, float, float]) -> list[SpeakerSegment]:
    return [SpeakerSegment(speaker, start, end) for speaker, start, end in rows]


def rows(segments) -> list[tuple[str, float, float]]:
    return [(s.speaker, s.start, s.end) for s in segments]


def test_所有边界落在网格上():
    result = round_and_cleanup(
        segs(
            ("SPEAKER_00", 0.2385398981324278, 0.7385398981324278),
            ("SPEAKER_01", 0.8314601018675722, 1.3014601018675722),
        )
    )
    assert rows(result) == [
        ("SPEAKER_00", 0.2, 0.7),
        ("SPEAKER_01", 0.8, 1.3),
    ]
    for _speaker, start, end in rows(result):
        assert on_grid(start) and on_grid(end)


def test_舍入后不会把原本不重叠的相邻段变成重叠():
    result = round_and_cleanup(
        segs(
            ("SPEAKER_00", 0.21, 0.54),
            ("SPEAKER_01", 0.58, 0.89),
            ("SPEAKER_00", 0.93, 1.44),
        )
    )
    assert rows(result) == [
        ("SPEAKER_00", 0.2, 0.5),
        ("SPEAKER_01", 0.6, 0.9),
        ("SPEAKER_00", 0.9, 1.4),
    ]
    assert result[0].end <= result[1].start
    assert result[1].end <= result[2].start


def test_原本重叠的段舍入后重叠量不增加():
    result = round_and_cleanup(
        segs(
            ("SPEAKER_00", 0.2, 1.04),
            ("SPEAKER_01", 0.86, 1.34),
        )
    )
    assert rows(result) == [
        ("SPEAKER_00", 0.2, 1.0),
        ("SPEAKER_01", 0.9, 1.3),
    ]
    before = 1.04 - 0.86
    after = result[0].end - result[1].start
    assert after <= before


def test_退化微段有单侧同说话人前邻居时并入前邻居():
    result = round_and_cleanup(
        segs(
            ("SPEAKER_00", 0.2, 0.74),
            ("SPEAKER_00", 0.76, 0.78),  # 舍入为 0.8–0.8，退化为零长
            ("SPEAKER_01", 0.95, 1.14),
        )
    )
    assert rows(result) == [
        ("SPEAKER_00", 0.2, 0.8),
        ("SPEAKER_01", 1.0, 1.1),
    ]


def test_退化微段有单侧同说话人后邻居时并入后邻居():
    result = round_and_cleanup(
        segs(
            ("SPEAKER_00", 0.21, 0.24),  # 舍入为 0.2–0.2
            ("SPEAKER_00", 0.36, 0.74),
        )
    )
    assert rows(result) == [("SPEAKER_00", 0.2, 0.7)]


def test_退化微段没有同说话人邻居时丢弃并留白():
    result = round_and_cleanup(
        segs(
            ("SPEAKER_00", 0.2, 0.34),
            ("SPEAKER_01", 0.45, 0.48),  # 舍入为 0.5–0.5，两侧都不是本人
            ("SPEAKER_00", 0.66, 0.94),
        )
    )
    assert rows(result) == [
        ("SPEAKER_00", 0.2, 0.3),
        ("SPEAKER_00", 0.7, 0.9),
    ]
    assert result[0].end <= 0.5 <= result[1].start  # 原区间仍留白


def test_退化微段两侧都是同说话人时确定性并入前邻居():
    result = round_and_cleanup(
        segs(
            ("SPEAKER_00", 0.2, 0.34),
            ("SPEAKER_00", 0.45, 0.48),  # 舍入为 0.5–0.5，两侧同说话人
            ("SPEAKER_00", 0.7, 0.94),
        )
    )
    assert rows(result) == [
        ("SPEAKER_00", 0.2, 0.5),
        ("SPEAKER_00", 0.7, 0.9),
    ]


def test_连续退化微段并入最近的存活邻居():
    result = round_and_cleanup(
        segs(
            ("SPEAKER_00", 0.2, 0.34),
            ("SPEAKER_00", 0.36, 0.38),  # 0.4–0.4
            ("SPEAKER_00", 0.41, 0.43),  # 0.4–0.4
            ("SPEAKER_01", 0.56, 0.84),
        )
    )
    assert rows(result) == [
        ("SPEAKER_00", 0.2, 0.4),
        ("SPEAKER_01", 0.6, 0.8),
    ]


def test_清理后每个时段至少一个刻度():
    result = round_and_cleanup(
        segs(
            ("SPEAKER_00", 0.21, 0.24),
            ("SPEAKER_01", 0.44, 0.48),
            ("SPEAKER_00", 1.0, 1.4),
        )
    )
    for _speaker, start, end in rows(result):
        assert end - start >= GRID_SECONDS - 1e-9


def test_擦除掩码时间格式为一位小数():
    script = build_mix_filter([(0.2, 0.8), (1.3, 1.6)])
    assert "between(t,0.2,0.8)" in script
    assert "between(t,1.3,1.6)" in script
    assert ".000" not in script and ".200" not in script
