// 时段边界调整 (Segment Boundary Adjust)：起止的行内编辑、与间隔线的互相
// 夹取、以及编辑态的联动后果文案。纯函数，供校正面板与测试共用。
import { fmtSeconds } from "./format";
import { MIN_SEGMENT_SECONDS, SPLIT_EPS } from "./split";
import type { TimelineSegment } from "../types";

export type BoundarySide = "start" | "end";

// 草稿当前的起止与间隔线：夹取需要知道最内侧的间隔线位置。
export interface BoundaryDraftRange {
  start: number;
  end: number;
  markers: number[];
}

// 行内输入的文本 → 秒数；空串、非数字与负数不是合法输入。
export function parseBoundaryInput(text: string): number | null {
  if (!text.trim()) return null;
  const value = Number(text);
  if (!Number.isFinite(value) || value < 0) return null;
  return value;
}

// 提交时一律吸附到 0.1 秒时间网格（ADR-0009）。
export function snapToGrid(value: number): number {
  return Math.round(value * 10) / 10;
}

// 起止与间隔线互相夹取：起始不可越过最内侧（最小）间隔线，结束不可越过
// 最内侧（最大）间隔线；区间推导不排序不夹取，越界会产生 end < start 的
// 垃圾区间，故夹取是正确性要求（ADR-0008）。
export function clampBoundary(
  side: BoundarySide,
  value: number,
  draft: BoundaryDraftRange,
): number {
  const snapped = snapToGrid(value);
  if (side === "start") {
    const innermost =
      draft.markers.length > 0 ? Math.min(...draft.markers) : draft.end;
    const upper = floorToGrid(
      Math.min(innermost, draft.end) - MIN_SEGMENT_SECONDS,
    );
    return Math.max(0, Math.min(snapped, upper));
  }
  const innermost =
    draft.markers.length > 0 ? Math.max(...draft.markers) : draft.start;
  const lower = ceilToGrid(
    Math.max(innermost, draft.start) + MIN_SEGMENT_SECONDS,
  );
  return Math.max(snapped, lower);
}

// 边界向内取整到网格：夹取后的起止仍是 0.1 秒刻度上的值，且不会越过间隔线。
function floorToGrid(value: number): number {
  return Math.floor(value * 10 + SPLIT_EPS) / 10;
}

function ceilToGrid(value: number): number {
  return Math.ceil(value * 10 - SPLIT_EPS) / 10;
}

// 仅当输入值与原显示值不同才记为草稿变更：打开编辑器又原样确认不得篡改
// 原本精确的边界，也不得产生新的校正 revision（ADR-0008）。
export function boundaryChanged(original: number, value: number): boolean {
  return fmtSeconds(original) !== fmtSeconds(value);
}

export function boundaryDirty(
  start: number,
  end: number,
  originalStart: number,
  originalEnd: number,
): boolean {
  return (
    boundaryChanged(originalStart, start) || boundaryChanged(originalEnd, end)
  );
}

// 提交边界时写入草稿的值：夹取后的显示值与原边界相同时，写回原边界的
// 精确值而不是夹取后的网格值——原样确认不得篡改原本精确的边界
// （ADR-0008：仅当输入值与原显示值不同才记为草稿变更）。
export function applyBoundaryCommit(original: number, clamped: number): number {
  return boundaryChanged(original, clamped) ? clamped : original;
}

export interface BoundaryConsequence {
  changed: boolean;
  // 调整会被后端拒绝（相邻段被压到不足 0.1 秒），前端提前给出同一条原因。
  rejected: boolean;
  message: string;
}

type BoundaryItem = { speaker: string; segment: TimelineSegment };

// 候选邻居与后端 _handoff_neighbors 同一公式：只联动与边界相接或重叠的
// 邻居；原本隔着空隙、新旧边界都没伸到邻居时不联动。
function boundaryCandidates(
  side: BoundarySide,
  value: number,
  start: number,
  end: number,
  others: BoundaryItem[],
): BoundaryItem[] {
  if (side === "start") {
    return others.filter(
      (item) =>
        item.segment.start < value - SPLIT_EPS &&
        (item.segment.end >= start - SPLIT_EPS ||
          item.segment.end > value + SPLIT_EPS),
    );
  }
  return others.filter(
    (item) =>
      item.segment.end > value + SPLIT_EPS &&
      (item.segment.start <= end + SPLIT_EPS ||
        item.segment.start < value - SPLIT_EPS),
  );
}

// 邻居跨过整个新段（嵌套包含）：后端会把它拆成左右两段消解重叠。
function isNested(
  side: BoundarySide,
  value: number,
  start: number,
  end: number,
  item: BoundaryItem,
): boolean {
  return side === "start"
    ? item.segment.start < value - SPLIT_EPS &&
        item.segment.end > end + SPLIT_EPS
    : item.segment.start < start - SPLIT_EPS &&
        item.segment.end > value + SPLIT_EPS;
}

// 新边界扩展后把原本相邻的整段完全吞掉（邻居落在新段内部）。候选公式
// 只看邻居朝外的一侧，会漏掉这类邻居；它们被裁剪后必然不足 0.1 秒。
// 只算本次新制造的吞并，原本就与选中段重叠的邻居不因扩张而改判。
function newlySwallowed(
  side: BoundarySide,
  value: number,
  start: number,
  end: number,
  item: BoundaryItem,
): boolean {
  const newStart = side === "start" ? value : start;
  const newEnd = side === "end" ? value : end;
  const contained =
    item.segment.start >= newStart - SPLIT_EPS &&
    item.segment.end <= newEnd + SPLIT_EPS;
  if (!contained) return false;
  const before =
    Math.min(item.segment.end, end) - Math.max(item.segment.start, start);
  const after =
    Math.min(item.segment.end, newEnd) - Math.max(item.segment.start, newStart);
  return after > SPLIT_EPS && before <= SPLIT_EPS;
}

// 联动后各裁剪侧的宽度：简单交接只剩一侧；嵌套包含拆成左右两段。
function trimmedWidths(
  side: BoundarySide,
  value: number,
  item: BoundaryItem,
  nested: boolean,
): number[] {
  if (nested) {
    return [value - item.segment.start, item.segment.end - value];
  }
  return [
    side === "start" ? value - item.segment.start : item.segment.end - value,
  ];
}

// 无候选邻居时的文案：只有选中段之前（之后）没有任何其他时段才说片头
// （片尾）留白，否则说明与前（后）一时段之间的间隙变化。
function gapMessage(
  side: BoundarySide,
  value: number,
  start: number,
  end: number,
  duration: number,
  others: BoundaryItem[],
): string {
  if (side === "start") {
    const previousEnd = Math.max(
      ...others
        .filter((item) => item.segment.end <= start + SPLIT_EPS)
        .map((item) => item.segment.end),
      Number.NEGATIVE_INFINITY,
    );
    if (!Number.isFinite(previousEnd)) {
      return `该起点前没有相邻时段：片头留白将从 ${fmtSeconds(start)}s 变为 ${fmtSeconds(value)}s`;
    }
    return (
      `与前一时段之间的间隙将从 ${fmtSeconds(Math.max(0, start - previousEnd))}s ` +
      `变为 ${fmtSeconds(Math.max(0, value - previousEnd))}s`
    );
  }
  const nextStart = Math.min(
    ...others
      .filter((item) => item.segment.start >= end - SPLIT_EPS)
      .map((item) => item.segment.start),
    Number.POSITIVE_INFINITY,
  );
  if (!Number.isFinite(nextStart)) {
    return `该终点后没有相邻时段：片尾留白将从 ${fmtSeconds(Math.max(0, duration - end))}s 变为 ${fmtSeconds(Math.max(0, duration - value))}s`;
  }
  return (
    `与后一时段之间的间隙将从 ${fmtSeconds(Math.max(0, nextStart - end))}s ` +
    `变为 ${fmtSeconds(Math.max(0, nextStart - value))}s`
  );
}

// 编辑态实时披露联动后果：候选邻居与后端同一公式，逐类说明会发生什么——
// 简单交接移动对应端、嵌套包含拆成两段、多个邻居一并调整；任一被裁剪
// 邻居会短于 0.1 秒时提前给出与后端一致的拒绝原因。
export function boundaryConsequence({
  side,
  value,
  start,
  end,
  duration,
  items,
  names,
}: {
  side: BoundarySide;
  value: number;
  start: number;
  end: number;
  duration: number;
  items: BoundaryItem[];
  names: Record<string, string>;
}): BoundaryConsequence {
  const original = side === "start" ? start : end;
  if (!boundaryChanged(original, value)) {
    return { changed: false, rejected: false, message: "" };
  }

  const isSelected = (item: BoundaryItem) =>
    item.segment.start === start && item.segment.end === end;
  const others = items.filter((item) => !isSelected(item));
  const candidates = boundaryCandidates(side, value, start, end, others);
  for (const item of others) {
    if (
      !candidates.includes(item) &&
      newlySwallowed(side, value, start, end, item)
    ) {
      candidates.push(item);
    }
  }

  if (candidates.length === 0) {
    return {
      changed: true,
      rejected: false,
      message: gapMessage(side, value, start, end, duration, others),
    };
  }

  for (const item of candidates) {
    const nested = isNested(side, value, start, end, item);
    const compressed = trimmedWidths(side, value, item, nested).some(
      (width) => width < MIN_SEGMENT_SECONDS - SPLIT_EPS,
    );
    if (compressed) {
      const name = names[item.speaker] ?? item.speaker;
      const span = `${fmtSeconds(item.segment.start)}s–${fmtSeconds(item.segment.end)}s`;
      return {
        changed: true,
        rejected: true,
        message: `相邻时段（${name} ${span}）将被压到不足 0.1 秒，该调整会被拒绝`,
      };
    }
  }

  if (candidates.length > 1) {
    return {
      changed: true,
      rejected: false,
      message: `将同时调整 ${candidates.length} 个相邻时段以消解重叠`,
    };
  }

  const item = candidates[0];
  const name = names[item.speaker] ?? item.speaker;
  const span = `${fmtSeconds(item.segment.start)}s–${fmtSeconds(item.segment.end)}s`;
  if (isNested(side, value, start, end, item)) {
    return {
      changed: true,
      rejected: false,
      message: `将把 ${name} 的 ${span} 段拆分为两段，以消解这里遗留的重叠`,
    };
  }
  const label = side === "start" ? "结束" : "起始";
  return {
    changed: true,
    rejected: false,
    message:
      `将同时把 ${name} 的 ${span} 段的${label}从 ` +
      `${fmtSeconds(original)}s 改为 ${fmtSeconds(value)}s`,
  };
}
