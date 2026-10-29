// 时段合并 (Segment Merge) 的贪婪链计算。确认弹窗必须在用户点确认之前
// 显示段数、总跨度与纳入的间隙秒数，因此链条在浏览器端完成。
import type { MergedSegment, TimelineSegment } from "../types";

// 单间隙与一次合并累计纳入间隙的双重上限（秒），与后端校验一致。
export const MERGE_MAX_GAP_SECONDS = 3;
// 间隙比较容差，与后端 corrections._MERGE_GAP_TOLERANCE 一致；两端必须同步。
const MERGE_EPS = 1e-6;

export interface MergeItem {
  speaker: string;
  segment: TimelineSegment;
}

export type MergeStopReason =
  | "other-speaker"
  | "gap-over-limit"
  | "budget-exhausted";

export interface MergeStep {
  side: "left" | "right";
  gap: number;
  start: number;
  end: number;
}

export interface MergeChain {
  ok: true;
  count: number;
  start: number;
  end: number;
  span: number;
  gapSeconds: number;
  merged: MergedSegment;
  steps: MergeStep[];
  stops: { left: MergeStopReason | null; right: MergeStopReason | null };
}

export interface MergePlanFailure {
  ok: false;
  reason: string;
}

export type MergePlan = MergeChain | MergePlanFailure;

export const NO_MERGE_CANDIDATE = "没有可合并的同说话人相邻时段";
export const MERGE_GAP_LIMIT = "同说话人相邻时段的间隙超过 3 秒，无法合并";

// items 必须是按时间排序的全片时段（orderedSegmentsOf 的结果）；selected
// 是其中被选中时段。向两侧贪婪收拢同说话人邻居，每一步优先扩展到间隙更
// 小的一侧；夹其他说话人、单间隙超限、累计间隙超限都在该侧停下。
export function computeMergeChain(
  items: MergeItem[],
  selected: MergeItem,
): MergePlan {
  const position = items.findIndex(
    (it) =>
      it.speaker === selected.speaker &&
      it.segment.index === selected.segment.index &&
      it.segment.start === selected.segment.start &&
      it.segment.end === selected.segment.end,
  );
  if (position < 0) {
    return { ok: false, reason: "选中时段不存在" };
  }

  const speaker = selected.speaker;
  let lo = position;
  let hi = position;
  let start = selected.segment.start;
  let end = selected.segment.end;
  let gapSeconds = 0;
  let leftReason: MergeStopReason | null = null;
  let rightReason: MergeStopReason | null = null;
  const steps: MergeStep[] = [];

  for (;;) {
    let leftGap: number | null = null;
    let rightGap: number | null = null;

    if (lo > 0) {
      const neighbor = items[lo - 1];
      if (neighbor.speaker !== speaker) {
        leftReason = "other-speaker";
      } else {
        const gap = Math.max(0, start - neighbor.segment.end);
        if (gap > MERGE_MAX_GAP_SECONDS + MERGE_EPS) {
          leftReason = "gap-over-limit";
        } else if (gapSeconds + gap > MERGE_MAX_GAP_SECONDS + MERGE_EPS) {
          leftReason = "budget-exhausted";
        } else {
          leftGap = gap;
        }
      }
    }
    if (hi < items.length - 1) {
      const neighbor = items[hi + 1];
      if (neighbor.speaker !== speaker) {
        rightReason = "other-speaker";
      } else {
        const gap = Math.max(0, neighbor.segment.start - end);
        if (gap > MERGE_MAX_GAP_SECONDS + MERGE_EPS) {
          rightReason = "gap-over-limit";
        } else if (gapSeconds + gap > MERGE_MAX_GAP_SECONDS + MERGE_EPS) {
          rightReason = "budget-exhausted";
        } else {
          rightGap = gap;
        }
      }
    }

    if (leftGap === null && rightGap === null) break;
    const side: "left" | "right" =
      leftGap !== null && (rightGap === null || leftGap <= rightGap)
        ? "left"
        : "right";
    if (side === "left") {
      const neighbor = items[lo - 1];
      lo -= 1;
      start = Math.min(start, neighbor.segment.start);
      end = Math.max(end, neighbor.segment.end);
      gapSeconds += leftGap as number;
    } else {
      const neighbor = items[hi + 1];
      hi += 1;
      start = Math.min(start, neighbor.segment.start);
      end = Math.max(end, neighbor.segment.end);
      gapSeconds += rightGap as number;
    }
    steps.push({
      side,
      gap: side === "left" ? (leftGap as number) : (rightGap as number),
      start,
      end,
    });
  }

  // 网格上的间隙相加会带出二进制误差（0.2 + 0.1 → 0.30000000000000004）；
  // 统一收敛到微秒精度，确认弹窗展示与断言都读同一个数。
  gapSeconds = Math.round(gapSeconds * 1e6) / 1e6;

  const chain = items.slice(lo, hi + 1);
  if (chain.length < 2) {
    const gapBlocked =
      leftReason === "gap-over-limit" || rightReason === "gap-over-limit";
    return { ok: false, reason: gapBlocked ? MERGE_GAP_LIMIT : NO_MERGE_CANDIDATE };
  }
  return {
    ok: true,
    count: chain.length,
    start,
    end,
    span: end - start,
    gapSeconds,
    merged: {
      speaker,
      start,
      end,
      index: Math.min(...chain.map((it) => it.segment.index)),
    },
    steps,
    stops: { left: leftReason, right: rightReason },
  };
}
