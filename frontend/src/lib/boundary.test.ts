import { describe, expect, it } from "vitest";
import {
  applyBoundaryCommit,
  boundaryChanged,
  boundaryConsequence,
  boundaryDirty,
  clampBoundary,
  parseBoundaryInput,
  snapToGrid,
} from "./boundary";
import type { TimelineSegment } from "../types";

const seg = (
  speaker: string,
  start: number,
  end: number,
  index = 0,
): { speaker: string; segment: TimelineSegment } => ({
  speaker,
  segment: { start, end, index },
});

const noNames: Record<string, string> = {};

describe("parseBoundaryInput", () => {
  it("接受纯秒数字与一位以上小数，提交时由网格吸附", () => {
    expect(parseBoundaryInput("12.3")).toBe(12.3);
    expect(parseBoundaryInput("12")).toBe(12);
    expect(parseBoundaryInput(" 0.7 ")).toBe(0.7);
  });

  it("空串、非数字与负数不是合法输入", () => {
    expect(parseBoundaryInput("")).toBeNull();
    expect(parseBoundaryInput("abc")).toBeNull();
    expect(parseBoundaryInput("-1")).toBeNull();
  });
});

describe("snapToGrid", () => {
  it("吸附到 0.1 秒刻度", () => {
    expect(snapToGrid(1.04)).toBe(1);
    expect(snapToGrid(1.06)).toBe(1.1);
    expect(snapToGrid(1)).toBe(1);
  });
});

describe("clampBoundary", () => {
  it("起始不可越过最内侧间隔线，越界被夹取到间隔线前 0.1 秒", () => {
    const draft = { start: 0.2, end: 1.8, markers: [1.0, 1.4] };
    expect(clampBoundary("start", 1.0, draft)).toBe(0.9);
    expect(clampBoundary("start", 1.05, draft)).toBe(0.9);
    expect(clampBoundary("start", 0.6, draft)).toBe(0.6);
  });

  it("结束不可越过最内侧间隔线，越界被夹取到间隔线后 0.1 秒", () => {
    const draft = { start: 0.2, end: 1.8, markers: [1.0, 1.4] };
    expect(clampBoundary("end", 1.4, draft)).toBe(1.5);
    expect(clampBoundary("end", 1.0, draft)).toBe(1.5);
    expect(clampBoundary("end", 1.7, draft)).toBe(1.7);
  });

  it("起始不小于 0，结束不小于起始加 0.1 秒", () => {
    expect(clampBoundary("start", -3, { start: 0.2, end: 1.8, markers: [] })).toBe(0);
    expect(clampBoundary("start", 2.5, { start: 0.2, end: 1.8, markers: [] })).toBe(1.7);
    expect(clampBoundary("end", 0.2, { start: 0.2, end: 1.8, markers: [] })).toBe(0.3);
  });

  it("提交时吸附到网格，夹取后仍是网格值", () => {
    expect(clampBoundary("start", 0.56, { start: 0.2, end: 1.8, markers: [] })).toBe(0.6);
    expect(clampBoundary("end", 1.84, { start: 0.2, end: 1.8, markers: [] })).toBe(1.8);
  });
});

describe("applyBoundaryCommit", () => {
  it("夹取值与原显示值相同时写回原边界的精确值", () => {
    // 原边界 off-grid，但显示值仍是 1.2：原样确认不得被网格值覆盖
    expect(applyBoundaryCommit(1.2385398981324278, 1.2)).toBe(
      1.2385398981324278,
    );
    expect(applyBoundaryCommit(2, 2)).toBe(2);
  });

  it("显示值变化时写回夹取后的网格值", () => {
    expect(applyBoundaryCommit(1.2, 1.3)).toBe(1.3);
    expect(applyBoundaryCommit(1.2385398981324278, 1.3)).toBe(1.3);
  });
});

describe("boundaryChanged / boundaryDirty", () => {
  it("输入值与原显示值相同不算变更", () => {
    expect(boundaryChanged(1, 1)).toBe(false);
    expect(boundaryChanged(1, 1.04)).toBe(false);
    expect(boundaryChanged(1, 1.1)).toBe(true);
  });

  it("起止任一发生变化即草稿变脏", () => {
    expect(boundaryDirty(1, 2, 1, 2)).toBe(false);
    expect(boundaryDirty(0.9, 2, 1, 2)).toBe(true);
    expect(boundaryDirty(1, 2.1, 1, 2)).toBe(true);
  });
});

describe("boundaryConsequence", () => {
  const items = [
    seg("SPEAKER_01", 0.5, 1.0, 0),
    seg("SPEAKER_00", 1.0, 2.0, 1),
    seg("SPEAKER_02", 2.0, 2.5, 2),
  ];

  it("调整起始时披露左侧相邻段的结束将同步移动", () => {
    const result = boundaryConsequence({
      side: "start",
      value: 0.8,
      start: 1.0,
      end: 2.0,
      duration: 10,
      items,
      names: { SPEAKER_01: "男主" },
    });
    expect(result.changed).toBe(true);
    expect(result.rejected).toBe(false);
    expect(result.message).toBe(
      "将同时把 男主 的 0.5s–1.0s 段的结束从 1.0s 改为 0.8s",
    );
  });

  it("调整结束时披露右侧相邻段的起始将同步移动", () => {
    const result = boundaryConsequence({
      side: "end",
      value: 2.2,
      start: 1.0,
      end: 2.0,
      duration: 10,
      items,
      names: noNames,
    });
    expect(result.message).toBe(
      "将同时把 SPEAKER_02 的 2.0s–2.5s 段的起始从 2.0s 改为 2.2s",
    );
  });

  it("相邻段会被压到不足 0.1 秒时提示调整将被拒绝", () => {
    const compressed = [
      seg("SPEAKER_01", 0.9, 1.0, 0),
      seg("SPEAKER_00", 1.0, 2.0, 1),
    ];
    const result = boundaryConsequence({
      side: "start",
      value: 0.9,
      start: 1.0,
      end: 2.0,
      duration: 10,
      items: compressed,
      names: { SPEAKER_01: "男主" },
    });
    expect(result.rejected).toBe(true);
    expect(result.message).toContain("男主");
    expect(result.message).toContain("不足 0.1 秒");
  });

  it("首段起点无相邻段时提示片头留白会变成多长", () => {
    const result = boundaryConsequence({
      side: "start",
      value: 0.5,
      start: 1.0,
      end: 2.0,
      duration: 10,
      items: items.slice(1),
      names: noNames,
    });
    expect(result.rejected).toBe(false);
    expect(result.message).toBe(
      "该起点前没有相邻时段：片头留白将从 1.0s 变为 0.5s",
    );
  });

  it("中段起始与前一时刻隔开空隙时说明间隙变化", () => {
    const gapped = [
      seg("SPEAKER_01", 0.5, 1.0, 0),
      seg("SPEAKER_00", 1.2, 2.0, 1),
    ];
    const result = boundaryConsequence({
      side: "start",
      value: 1.1,
      start: 1.2,
      end: 2.0,
      duration: 10,
      items: gapped,
      names: { SPEAKER_01: "男主" },
    });
    expect(result.rejected).toBe(false);
    expect(result.message).toBe("与前一时段之间的间隙将从 0.2s 变为 0.1s");
  });

  it("邻居跨过整个新段时提示将把该段拆分为两段", () => {
    const nested = [
      seg("SPEAKER_00", 0.0, 10.0, 0),
      seg("SPEAKER_01", 2.0, 6.0, 1),
    ];
    const result = boundaryConsequence({
      side: "start",
      value: 3.0,
      start: 2.0,
      end: 6.0,
      duration: 10,
      items: nested,
      names: noNames,
    });
    expect(result.rejected).toBe(false);
    expect(result.message).toBe(
      "将把 SPEAKER_00 的 0.0s–10.0s 段拆分为两段，以消解这里遗留的重叠",
    );
  });

  it("末段终点无相邻段时提示片尾留白会变成多长", () => {
    const result = boundaryConsequence({
      side: "end",
      value: 8.0,
      start: 1.0,
      end: 2.0,
      duration: 10,
      items: items.slice(0, 2),
      names: noNames,
    });
    expect(result.rejected).toBe(false);
    expect(result.message).toBe(
      "该终点后没有相邻时段：片尾留白将从 8.0s 变为 2.0s",
    );
  });

  it("输入值与原显示值相同时没有联动文案", () => {
    const result = boundaryConsequence({
      side: "start",
      value: 1.0,
      start: 1.0,
      end: 2.0,
      duration: 10,
      items,
      names: noNames,
    });
    expect(result).toEqual({ changed: false, rejected: false, message: "" });
  });
});
