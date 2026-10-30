"""0.1 秒时间网格：把说话人分离的帧网格浮点吸附到刻度，并清理退化微段。

分离模型产出的是帧网格浮点（帧步长 0.016978 秒，值形如
`0.7385398981324278`）。全项目只认 0.1 秒刻度：边界一经进入生效时段前
一律舍入到最近刻度，短于一个刻度因而无法表达的段在舍入后退化为
`start >= end`，由本模块的清理规则并入同说话人邻居或丢弃留白。
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from .inference import SpeakerSegment

# 全项目时间网格（秒）。显示精度、编辑步进与存储边界共用同一刻度。
GRID_SECONDS = 0.1
# 浮点比较容差：0.3 - 0.2 这类十进制差值不精确落在刻度上。
GRID_TOLERANCE = 1e-6


def round_to_grid(value: float) -> float:
    """把秒值舍入到最近刻度；结果形如 `n / 10`，可直接用作显示值。

    同距（如 0.05、0.15）向较晚刻度取整；负值按 0 处理。先乘 10 再取整，
    避免 `value / 0.1` 的二进制误差把 0.95 误判成 9.4 个刻度。
    """
    ticks = math.floor(float(value) * 10 + 0.5)
    return max(ticks, 0) / 10


def round_and_cleanup(
    segments: Sequence[SpeakerSegment],
) -> tuple[SpeakerSegment, ...]:
    """把分离结果吸附到网格并清理退化微段，返回按时间排序的新时段。

    清理规则（ADR-0009，产物生成的永久步骤）：

    - 舍入后 `start >= end` 的段无法在网格上表达；
    - 同说话人邻居**只在唯一一侧**时并入该侧——并入前邻居即把它的终点
      扩到该点，并入后邻居即把它的起点缩到该点；
    - 两侧都没有同说话人邻居时丢弃，该区间留白；
    - 两侧都是同说话人邻居（歧义）时确定性并入**前邻居**（时间较早的
      那一侧），保证同一输入永远得到同一结果。

    邻居按时间轴取最近的**存活**时段，连续退化段因此会一起并入同一个
    邻居。输入不要求有序；保序规则保证原本不重叠的相邻段舍入后仍不
    重叠（只剩原本就存在的重叠可能缩小或消失）。
    """
    rounded = [
        (i, s.speaker, round_to_grid(s.start), round_to_grid(s.end))
        for i, s in enumerate(segments)
    ]
    rounded.sort(key=lambda item: (item[2], item[3], item[0]))

    # 存活段的可变记录；退化段直接并入这些记录的起点/终点。
    records = [[row[1], row[2], row[3]] for row in rounded]
    alive = [start < end for _speaker, start, end in records]

    # 从后往前预计算"下一个存活段"，供退化段找右邻居。
    next_alive: list[int | None] = [None] * len(records)
    following: int | None = None
    for i in range(len(records) - 1, -1, -1):
        next_alive[i] = following
        if alive[i]:
            following = i

    result: list[list] = []  # [speaker, start, end]
    left: list | None = None
    for i, record in enumerate(records):
        if alive[i]:
            left = record
            result.append(record)
            continue
        speaker, start, _end = record
        right_index = next_alive[i]
        right = records[right_index] if right_index is not None else None
        left_same = left is not None and left[0] == speaker
        right_same = right is not None and right[0] == speaker
        if left_same:
            # 单侧或歧义（两侧同桌）：确定性并入前邻居。
            left[2] = max(left[2], start)
        elif right_same:
            right[1] = min(right[1], start)
        # 两侧都无同说话人邻居：丢弃，区间留白
    return tuple(SpeakerSegment(speaker, start, end) for speaker, start, end in result)
