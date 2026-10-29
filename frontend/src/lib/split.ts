// 校正草稿 (Correction Draft) 的区间推导、新建说话人槽位协议与统一保存计划。
// 起止变更与间隔线共存于同一份草稿，保存时经单一替换端点原子提交（ADR-0008）。
import { fmtSeconds } from "./format";
import type {
  CorrectionSaveBody,
  Playing,
  SplitInterval,
  SplitResult,
} from "../types";

// 结果区间最小宽度（秒），与后端校验保持一致，也是全项目时间网格刻度。
export const MIN_SPLIT_SECONDS = 0.1;
export const SPLIT_EPS = 1e-9;

// 由间隔线推导相邻结果区间：起点/间隔线/终点顺序切分。
export function splitIntervals(start: number, end: number, markers: number[]): SplitInterval[] {
  const points = [start, ...markers, end];
  return points.slice(0, -1).map((a, i) => ({
    key: `iv${i}`,
    start: a,
    end: points[i + 1],
  }));
}

// 新建说话人槽位的 API 协议标记（与后端保持一致）。
export const NEW_SLOT_TOKEN = "__new__";
export const NEW_SLOT_PREFIX = "new-slot-";

export function isNewSlotTarget(target: string | undefined): boolean {
  return Boolean(target && target.startsWith(NEW_SLOT_PREFIX));
}

export const NO_CHANGES = "没有需要保存的变更";

export type CorrectionSavePlan =
  | { ok: true; body: CorrectionSaveBody }
  | { ok: false; error: string };

// 保存前的完整校验：归属全不变但起止变化同样可保存；三者全同则拒绝，
// 前端不发起请求并给出提示。
export function planCorrectionSave({
  start,
  end,
  originalStart,
  originalEnd,
  intervals,
  targets,
  originalSpeaker,
}: {
  start: number;
  end: number;
  originalStart: number;
  originalEnd: number;
  intervals: SplitInterval[];
  targets: string[];
  originalSpeaker: string;
}): CorrectionSavePlan {
  if (intervals.length === 0) {
    return { ok: false, error: "没有可保存的结果区间" };
  }
  for (const iv of intervals) {
    if (iv.end - iv.start < MIN_SPLIT_SECONDS - SPLIT_EPS) {
      return { ok: false, error: "每个结果区间至少 0.1 秒" };
    }
  }
  for (let i = 0; i < intervals.length; i++) {
    if (!targets[i]) return { ok: false, error: "所有结果区间都必须指定说话人" };
  }
  const boundaryChanged =
    fmtSeconds(start) !== fmtSeconds(originalStart) ||
    fmtSeconds(end) !== fmtSeconds(originalEnd);
  const ownershipChanged = targets.some((target) => target !== originalSpeaker);
  if (!boundaryChanged && !ownershipChanged) {
    return { ok: false, error: NO_CHANGES };
  }
  return {
    ok: true,
    body: { start, end, results: toSplitResults(intervals, targets) },
  };
}

// 组装保存协议：草稿内的新建槽位映射为 __new__ + slot，同一槽位的多个区间
// 后端归并为同一个说话人标签。
export function toSplitResults(
  intervals: SplitInterval[],
  targets: string[],
): SplitResult[] {
  return intervals.map((iv, i) => {
    const target = targets[i];
    if (isNewSlotTarget(target)) {
      return { start: iv.start, end: iv.end, target: NEW_SLOT_TOKEN, slot: target };
    }
    return { start: iv.start, end: iv.end, target };
  });
}

// 切分面板的移动播放条范围：整段试听覆盖原时段，区间试听只在对应区间内移动。
export function splitPlayBounds(
  playing: Playing | null,
  taskId: string,
  originalSpeaker: string,
  start: number,
  end: number,
  intervals: SplitInterval[],
): { from: number; to: number } | null {
  if (
    playing === null ||
    playing.taskId !== taskId ||
    playing.speaker !== originalSpeaker
  ) {
    return null;
  }
  if (playing.start === start && playing.end === end) {
    return { from: start, to: end };
  }
  const iv = intervals.find(
    (x) => x.start === playing.start && x.end === playing.end,
  );
  return iv ? { from: iv.start, to: iv.end } : null;
}
