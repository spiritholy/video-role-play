// 时段边界调整 (Segment Boundary Adjust)：起止的行内编辑、与间隔线的互相
// 夹取、以及编辑态的联动后果文案。纯函数，供校正面板与测试共用。
import { fmtSeconds } from "./format";
import { MIN_SPLIT_SECONDS, SPLIT_EPS } from "./split";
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
      Math.min(innermost, draft.end) - MIN_SPLIT_SECONDS,
    );
    return Math.max(0, Math.min(snapped, upper));
  }
  const innermost =
    draft.markers.length > 0 ? Math.max(...draft.markers) : draft.start;
  const lower = ceilToGrid(
    Math.max(innermost, draft.start) + MIN_SPLIT_SECONDS,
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

export interface BoundaryConsequence {
  changed: boolean;
  // 调整会被后端拒绝（相邻段被压到不足 0.1 秒），前端提前给出同一条原因。
  rejected: boolean;
  message: string;
}

// 编辑态实时披露联动后果：找到与当前起止共享交接边界的相邻时段（左邻
// end 等于原 start、右邻 start 等于原 end），说明哪一段的哪一端会从多少
// 改到多少；首段起点与末段终点没有相邻段，改为说明留白会变成多长。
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
  items: { speaker: string; segment: TimelineSegment }[];
  names: Record<string, string>;
}): BoundaryConsequence {
  const original = side === "start" ? start : end;
  if (!boundaryChanged(original, value)) {
    return { changed: false, rejected: false, message: "" };
  }

  const isSelected = (item: { segment: TimelineSegment }) =>
    item.segment.start === start && item.segment.end === end;
  const others = items.filter((item) => !isSelected(item));

  const neighbor =
    side === "start"
      ? nearest(
          others.filter((item) => Math.abs(item.segment.end - start) < SPLIT_EPS),
          (item) => -item.segment.start,
        )
      : nearest(
          others.filter((item) => Math.abs(item.segment.start - end) < SPLIT_EPS),
          (item) => item.segment.end,
        );

  if (!neighbor) {
    const message =
      side === "start"
        ? `该起点前没有相邻时段：片头留白将从 ${fmtSeconds(start)}s 变为 ${fmtSeconds(value)}s`
        : `该终点后没有相邻时段：片尾留白将从 ${fmtSeconds(Math.max(0, duration - end))}s 变为 ${fmtSeconds(Math.max(0, duration - value))}s`;
    return { changed: true, rejected: false, message };
  }

  const name = names[neighbor.speaker] ?? neighbor.speaker;
  const span = `${fmtSeconds(neighbor.segment.start)}s–${fmtSeconds(neighbor.segment.end)}s`;
  const label = side === "start" ? "结束" : "起始";
  const compressed =
    side === "start"
      ? value - neighbor.segment.start < MIN_SPLIT_SECONDS - SPLIT_EPS
      : neighbor.segment.end - value < MIN_SPLIT_SECONDS - SPLIT_EPS;
  if (compressed) {
    return {
      changed: true,
      rejected: true,
      message: `相邻时段（${name} ${span}）将被压到不足 0.1 秒，该调整会被拒绝`,
    };
  }
  return {
    changed: true,
    rejected: false,
    message:
      `将同时把 ${name} 的 ${span} 段的${label}从 ` +
      `${fmtSeconds(original)}s 改为 ${fmtSeconds(value)}s`,
  };
}

function nearest<T>(items: T[], key: (item: T) => number): T | null {
  let best: T | null = null;
  let bestKey = Number.POSITIVE_INFINITY;
  for (const item of items) {
    const value = key(item);
    if (value < bestKey) {
      best = item;
      bestKey = value;
    }
  }
  return best;
}
