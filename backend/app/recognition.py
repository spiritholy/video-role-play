"""声纹比对算法：用声纹库建议命名、合并同人簇、改派标错段。

纯函数模块：不碰 ML 推理与文件系统。管线负责抽声纹（经推理注入容器的
embedder，一律使用 人声轨 避开背景音乐污染），本模块只做向量比较与时段
建议。算法（spec #9）：每簇取最多 5 个最长时段抽声纹求质心，与库做余弦
相似度达到匹配阈值、领先第二名足够幅度且簇本身有足够证据（至少 2 个窗口、
总时长 ≥ 5 秒）才建议命名；同名多簇建议合并到说话时长最长的规范标签；
对 ≥ 2 秒的时段做逐段验证，若某库名字相似度 ≥ 验证阈值且领先当前归属超过
margin，则建议改派回该名字。函数只描述建议，不修改任何生效数据。
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from .inference import SpeakerSegment

# 每簇参与匹配的最长时段数（spec：最多 5 个）
MAX_SEGMENTS_PER_CLUSTER = 5
# 抽声纹窗口：时段中间 4 秒（时段不足则整段，spec #9）
EMBED_WINDOW_SECONDS = 4.0
# 抽声纹窗口的最小时长：pyannote/embedding 的 SincNet 卷积链要求约
# 0.3 秒以上输入（不足会报 kernel size > input size），这里留安全余量；
# 更短的时段本就抽不出可靠声纹，直接跳过。
MIN_EMBED_SECONDS = 0.5
# 时长为 0.1 秒刻度写回浮点后可能有舍入误差，比较时留容差。
_DURATION_TOLERANCE = 1e-6
# 逐段验证只针对长时段：短段易混、收益低（spec：≥ 2 秒才验证）
VERIFY_MIN_SECONDS = 2.0
# 匹配阈值：簇质心与库名字相似度达到才建议命名。实测跨作品同人簇质心
# 相似度多在 0.60~0.68，不同人最高约 0.28；0.80 只能命中同场景录音，
# 会让跨视频复用形同虚设。
MATCH_THRESHOLD = 0.50
# 命名领先幅度：最佳名字须领先第二名超过该 margin，防止库内两个相近
# 名字在阈值附近抖动误命名。
MATCH_MARGIN = 0.10
# 命名建议的最低证据门槛：至少 2 个声纹窗口且该簇总时长 ≥ 5 秒。
# 单窗口或过短簇的质心噪声大，宁可不建议，交由人工命名。
MIN_NAME_CLUSTER_WINDOWS = 2
MIN_NAME_CLUSTER_SECONDS = 5.0
# 验证阈值：单段与库名字相似度达到才考虑重指派
VERIFY_THRESHOLD = 0.85
# 重指派领先幅度：候选名字须领先当前归属超过该 margin，防抖动
REASSIGN_MARGIN = 0.10


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """余弦相似度；全零向量或长度不一致按 0 处理（无匹配信号）。"""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def centroid(vectors: Sequence[Sequence[float]]) -> list[float]:
    """逐元素平均；空输入返回空列表。"""
    if not vectors:
        return []
    dim = min(len(v) for v in vectors)
    if dim == 0:
        return []
    n = len(vectors)
    return [sum(v[i] for v in vectors) / n for i in range(dim)]


def middle_window(
    seg: SpeakerSegment, seconds: float = EMBED_WINDOW_SECONDS
) -> tuple[float, float]:
    """时段中间 `seconds` 秒的窗口；时段不足则整段。"""
    duration = seg.end - seg.start
    if duration <= seconds:
        return (seg.start, seg.end)
    offset = (duration - seconds) / 2
    return (seg.start + offset, seg.start + offset + seconds)


@dataclass(frozen=True)
class RecognitionPlan:
    """抽声纹窗口规划：簇级 + 逐段验证（含各自命名的用途）。"""

    cluster_windows: tuple[tuple[str, tuple[float, float]], ...] = ()
    verify_windows: tuple[tuple[int, tuple[float, float]], ...] = ()


def plan_embeddings(segments: Sequence[SpeakerSegment]) -> RecognitionPlan:
    """规划抽声纹窗口：每簇最多 5 个最长时段取中间窗口 + 全片 ≥2 秒时段。

    簇级窗口跳过不足 MIN_EMBED_SECONDS 的时段（声纹模型无法处理）；
    该簇若没有合格时段则没有簇质心，只是不产出命名建议，不影响校验
    其他说话人。验证窗口按输入时段的下标记录，调用方（管线）负责把
    窗口向量按原窗口键映射回来；窗口去重是调用方的事，纯函数不关心重复。
    """
    by_speaker: dict[str, list[SpeakerSegment]] = defaultdict(list)
    for s in segments:
        by_speaker[s.speaker].append(s)
    cluster: list[tuple[str, tuple[float, float]]] = []
    for label in sorted(by_speaker):
        turns = sorted(
            (
                s
                for s in by_speaker[label]
                if s.end - s.start >= MIN_EMBED_SECONDS - _DURATION_TOLERANCE
            ),
            key=lambda s: -(s.end - s.start),
        )[:MAX_SEGMENTS_PER_CLUSTER]
        cluster.extend((label, middle_window(s)) for s in turns)
    verify: list[tuple[int, tuple[float, float]]] = []
    for i, s in enumerate(segments):
        if s.end - s.start >= VERIFY_MIN_SECONDS:
            verify.append((i, middle_window(s)))
    return RecognitionPlan(
        cluster_windows=tuple(cluster), verify_windows=tuple(verify)
    )


@dataclass(frozen=True)
class RecognitionResult:
    """声纹比对结果：若直接应用会是命名映射/修正后时段；建议仅持久化。"""

    mapping: dict[str, str]
    segments: tuple[SpeakerSegment, ...]
    library_revision: int
    used_library: bool
    suggestions: tuple[dict, ...] = ()


def apply_recognition(
    segments: Sequence[SpeakerSegment],
    plan: RecognitionPlan,
    vectors_by_window: dict[tuple[float, float], Sequence[float]],
    name_vectors: dict[str, Sequence[Sequence[float]]],
    library_revision: int,
) -> RecognitionResult:
    """核心算法（纯函数）：簇匹配 → 同名合并 → 逐段验证改派建议。

    name_vectors：库中每个名字的声纹向量集（已按当前 embedder 模型过滤，
    由调用方负责）；vectors_by_window：窗口 → 向量（窗口来自 plan）。
    有效库为空时返回恒等且无建议。
    """
    name_centroids = {
        name: centroid(vs) for name, vs in name_vectors.items() if vs
    }
    if not name_centroids:
        return RecognitionResult(
            mapping={},
            segments=tuple(segments),
            library_revision=library_revision,
            used_library=False,
        )

    # 簇质心：每簇在 plan 里的窗口向量求平均
    cluster_pool: dict[str, list[list[float]]] = defaultdict(list)
    for label, window in plan.cluster_windows:
        v = vectors_by_window.get(window)
        if v is not None and len(v):
            cluster_pool[label].append(list(v))
    cluster_centroids = {
        label: centroid(vs) for label, vs in cluster_pool.items()
    }

    speech_time: dict[str, float] = defaultdict(float)
    for s in segments:
        speech_time[s.speaker] += s.end - s.start

    # 第 1 步：每簇匹配库名字。阈值、领先幅度、最短证据三项均达标才
    # 命名；匹配不上保持未知名。最短证据门槛避免单窗口/过短簇的低置信
    # 建议：这类簇的质心噪声比跨场景声纹差异还大。
    matched: dict[str, tuple[str, float]] = {}
    for label, cv in cluster_centroids.items():
        if len(cluster_pool[label]) < MIN_NAME_CLUSTER_WINDOWS:
            continue
        if speech_time[label] < MIN_NAME_CLUSTER_SECONDS - _DURATION_TOLERANCE:
            continue
        best = _best_match_with_runner_up(cv, name_centroids)
        if best is None:
            continue
        name, sim, runner_up = best
        if sim < MATCH_THRESHOLD:
            continue
        if sim - runner_up < MATCH_MARGIN:
            continue
        matched[label] = (name, sim)

    # 第 2 步：同名多簇合并到说话时长最长的规范标签
    name_groups: dict[str, list[str]] = defaultdict(list)
    for label, (name, _sim) in matched.items():
        name_groups[name].append(label)
    canonical_of: dict[str, str] = {}
    for name, labels in name_groups.items():
        canonical_of[name] = max(labels, key=lambda label: speech_time[label])

    effective_of: dict[str, str] = {}
    for label, (name, _sim) in matched.items():
        effective_of[label] = canonical_of[name]

    # 规范标签 → 自动名字（先登记簇级匹配；重指派会补充新名字）
    mapping: dict[str, str] = {
        canonical: name for name, canonical in canonical_of.items()
    }
    label_of_name: dict[str, str] = dict(canonical_of)
    suggestions: list[dict] = [
        {
            "type": "rename",
            "label": label,
            "name": name,
            "similarity": float(sim),
        }
        for label, (name, sim) in sorted(matched.items())
    ]
    suggestions.extend(
        {
            "type": "merge",
            "name": name,
            "labels": sorted(labels),
            "canonical": canonical_of[name],
        }
        for name, labels in sorted(name_groups.items())
        if len(labels) > 1
    )

    verify_by_index = dict(plan.verify_windows)

    # 第 3 步：逐段验证与重指派
    corrected: list[SpeakerSegment] = []
    for i, seg in enumerate(segments):
        eff = effective_of.get(seg.speaker, seg.speaker)
        window = verify_by_index.get(i)
        v = vectors_by_window.get(window) if window is not None else None
        if v is not None and (seg.end - seg.start) >= VERIFY_MIN_SECONDS:
            best = _best_match(list(v), name_centroids)
            if best is not None:
                cand_name, cand_sim = best
                if cand_sim >= VERIFY_THRESHOLD:
                    current_name = matched.get(seg.speaker, (None, 0.0))[0]
                    current_sim = (
                        cosine_similarity(v, name_centroids[current_name])
                        if current_name is not None
                        else 0.0
                    )
                    if cand_sim - current_sim > REASSIGN_MARGIN:
                        suggestions.append(
                            {
                                "type": "reassign",
                                "from_label": seg.speaker,
                                "to_label": label_of_name.setdefault(
                                    cand_name, cand_name
                                ),
                                "name": cand_name,
                                "start": float(seg.start),
                                "end": float(seg.end),
                                "similarity": float(cand_sim),
                            }
                        )
                        eff = label_of_name.setdefault(cand_name, cand_name)
                        mapping[eff] = cand_name
        corrected.append(SpeakerSegment(eff, seg.start, seg.end))

    return RecognitionResult(
        mapping=mapping,
        segments=tuple(corrected),
        library_revision=library_revision,
        used_library=True,
        suggestions=tuple(suggestions),
    )


def _best_match(
    vector: Sequence[float], name_centroids: dict[str, list[float]]
) -> tuple[str, float] | None:
    """与库中全部名字比较，返回相似度最高的 (名字, 相似度)；空库返回 None。"""
    best: tuple[str, float] | None = None
    for name, nc in name_centroids.items():
        sim = cosine_similarity(vector, nc)
        if best is None or sim > best[1]:
            best = (name, sim)
    return best


def _best_match_with_runner_up(
    vector: Sequence[float], name_centroids: dict[str, list[float]]
) -> tuple[str, float, float] | None:
    """返回 (最佳名字, 最佳相似度, 第二高相似度)；空库返回 None。

    只有单个名字时第二名按 0.0 处理：没有竞争对象，领先幅度不被惩罚。
    """
    best: tuple[str, float] | None = None
    runner_up = 0.0
    for name, nc in name_centroids.items():
        sim = cosine_similarity(vector, nc)
        if best is None or sim > best[1]:
            if best is not None:
                runner_up = best[1]
            best = (name, sim)
        elif sim > runner_up:
            runner_up = sim
    if best is None:
        return None
    return best[0], best[1], runner_up
