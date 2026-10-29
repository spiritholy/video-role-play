// 时段切分 (Segment Split) 的区间推导与新建说话人槽位协议。
import type {
  Playing,
  SplitInterval,
  SplitResult,
  SplitSavePlan,
} from "../types";

// 切分结果区间最小宽度（秒），与后端校验保持一致。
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

// 保存前的完整校验：区间数决定写操作——1 个（没有间隔线）=整段改派，
// ≥2 个=时段切分；0.1 秒宽度约束只作用于切分路径（改派不拆时段）。
export const REASSIGN_NEEDS_CHANGE =
  "整段改派需要选择与当前说话人不同的说话人";

export function validateCorrectionDraft(
  intervals: SplitInterval[],
  targets: string[],
  originalSpeaker: string,
): string | null {
  if (intervals.length === 0) {
    return "没有可保存的结果区间";
  }
  if (intervals.length > 1) {
    for (const iv of intervals) {
      if (iv.end - iv.start < MIN_SPLIT_SECONDS - SPLIT_EPS) {
        return "每个结果区间至少 0.1 秒";
      }
    }
  }
  for (let i = 0; i < intervals.length; i++) {
    if (!targets[i]) return "所有结果区间都必须指定说话人";
  }
  if (intervals.every((_, i) => targets[i] === originalSpeaker)) {
    return intervals.length === 1
      ? REASSIGN_NEEDS_CHANGE
      : "至少一个结果区间需要改派为非原说话人才能保存";
  }
  return null;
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

// 单区间草稿的目标说话人 → 改派协议 target：草稿槽位映射为 __new__
// （后端顺延出 SPEAKER_XX），现有说话人标签原样透传。
export function toReassignTarget(targets: string[]): string {
  const target = targets[0];
  return isNewSlotTarget(target) ? NEW_SLOT_TOKEN : target;
}

// 校验并决定保存走哪条写路径；API 层保持两个单一职责端点不合并。
export function planSplitSave(
  intervals: SplitInterval[],
  targets: string[],
  originalSpeaker: string,
): SplitSavePlan {
  const error = validateCorrectionDraft(intervals, targets, originalSpeaker);
  if (error) return { ok: false, error };
  if (intervals.length === 1) {
    return { ok: true, action: { kind: "reassign", target: toReassignTarget(targets) } };
  }
  return { ok: true, action: { kind: "split", results: toSplitResults(intervals, targets) } };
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
