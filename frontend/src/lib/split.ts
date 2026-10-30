// 时段切分 (Segment Split)：间隔线推导结果区间、新建说话人槽位协议与试听范围。
// 统一保存计划在 correction.ts（依赖方向：split(常量) ← boundary ← correction）。
import type { Playing, SplitInterval, SplitResult } from "../types";

// 时段最小宽度（秒）：全项目时间网格刻度，与后端 MIN_SEGMENT_SECONDS 一致。
export const MIN_SEGMENT_SECONDS = 0.1;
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

// 校正面板的移动播放条范围：整段试听覆盖原时段，区间试听只在对应区间内移动。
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
