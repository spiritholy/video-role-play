// 校正草稿 (Correction Draft) 的统一保存计划：起止变更与间隔线共存于同一份
// 草稿，保存时经单一替换端点原子提交（ADR-0008）。
// 依赖方向：split(常量) ← boundary ← correction，不得成环。
import { boundaryChanged } from "./boundary";
import { MIN_SEGMENT_SECONDS, SPLIT_EPS, toSplitResults } from "./split";
import type { CorrectionSaveBody, SplitInterval } from "../types";

export const NO_CHANGES = "没有需要保存的变更";

export type CorrectionSavePlan =
  | { ok: true; body: CorrectionSaveBody }
  | { ok: false; error: string };

// 保存前的完整校验：归属全不变但起止变化同样可保存；三者全同则拒绝，
// 前端不发起请求并给出提示。起止比较统一走 boundaryChanged，与边界编辑
// 的"仅当显示值变化才记为变更"同一口径。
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
    if (iv.end - iv.start < MIN_SEGMENT_SECONDS - SPLIT_EPS) {
      return { ok: false, error: "每个结果区间至少 0.1 秒" };
    }
  }
  for (let i = 0; i < intervals.length; i++) {
    if (!targets[i]) return { ok: false, error: "所有结果区间都必须指定说话人" };
  }
  const changed =
    boundaryChanged(originalStart, start) ||
    boundaryChanged(originalEnd, end) ||
    targets.some((target) => target !== originalSpeaker);
  if (!changed) {
    return { ok: false, error: NO_CHANGES };
  }
  return {
    ok: true,
    body: { start, end, results: toSplitResults(intervals, targets) },
  };
}
