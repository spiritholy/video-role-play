import { describe, expect, it } from "vitest";
import {
  MERGE_GAP_LIMIT,
  MERGE_MAX_GAP_SECONDS,
  NO_MERGE_CANDIDATE,
  computeMergeChain,
  type MergeItem,
} from "./merge";

const item = (
  speaker: string,
  index: number,
  start: number,
  end: number,
): MergeItem => ({ speaker, segment: { index, start, end } });

describe("computeMergeChain", () => {
  it("从选中段向两侧收拢同说话人连续邻居，间隙计入合并跨度", () => {
    const items = [
      item("SPEAKER_00", 0, 0.5, 1),
      item("SPEAKER_00", 1, 1, 2),
      item("SPEAKER_00", 2, 2.2, 3),
    ];
    const plan = computeMergeChain(items, items[1]);
    expect(plan).toMatchObject({
      ok: true,
      count: 3,
      start: 0.5,
      end: 3,
      span: 2.5,
      gapSeconds: 0.2,
      merged: { speaker: "SPEAKER_00", start: 0.5, end: 3, index: 0 },
    });
    expect(MERGE_MAX_GAP_SECONDS).toBe(3);
  });

  it("每一步优先扩展到间隙更小的一侧，有限预算收拢更多碎段", () => {
    // 选中 [3.5,4]：左侧间隙 2.5 秒，右侧两步各 0.5 秒。先右后右，
    // 左侧 2.5 秒于是超出 3 秒累计预算，链落在 [3.5,6]。
    const items = [
      item("SPEAKER_00", 0, 0, 1),
      item("SPEAKER_00", 1, 3.5, 4),
      item("SPEAKER_00", 2, 4.5, 5),
      item("SPEAKER_00", 3, 5.5, 6),
    ];
    const plan = computeMergeChain(items, items[1]);
    expect(plan).toMatchObject({
      ok: true,
      count: 3,
      start: 3.5,
      end: 6,
      gapSeconds: 1,
      stops: { left: "budget-exhausted", right: null },
    });
    if (!plan.ok) throw new Error("应当可合并");
    expect(plan.steps.map((s) => [s.side, s.gap])).toEqual([
      ["right", 0.5],
      ["right", 0.5],
    ]);
  });

  it("中间夹其他说话人时在该侧停下，不吞并他人区间", () => {
    const items = [
      item("SPEAKER_00", 0, 0, 1),
      item("SPEAKER_01", 1, 2, 3),
      item("SPEAKER_00", 2, 5, 6),
      item("SPEAKER_00", 3, 6.5, 7),
    ];
    const plan = computeMergeChain(items, items[2]);
    expect(plan).toMatchObject({
      ok: true,
      count: 2,
      start: 5,
      end: 7,
      stops: { left: "other-speaker", right: null },
    });
  });

  it("两侧都被其他说话人夹住时拒绝合并", () => {
    const items = [
      item("SPEAKER_01", 0, 0, 1),
      item("SPEAKER_00", 1, 2, 3),
      item("SPEAKER_01", 2, 4, 5),
    ];
    expect(computeMergeChain(items, items[1])).toEqual({
      ok: false,
      reason: NO_MERGE_CANDIDATE,
    });
  });

  it("单个间隙超过 3 秒时在该处截断；恰好 3 秒仍可合并", () => {
    const blocked = [
      item("SPEAKER_00", 0, 0, 1),
      item("SPEAKER_00", 1, 4.1, 5),
    ];
    expect(computeMergeChain(blocked, blocked[0])).toEqual({
      ok: false,
      reason: MERGE_GAP_LIMIT,
    });

    const allowed = [
      item("SPEAKER_00", 0, 0, 1),
      item("SPEAKER_00", 1, 4, 5),
    ];
    expect(computeMergeChain(allowed, allowed[0])).toMatchObject({
      ok: true,
      count: 2,
      start: 0,
      end: 5,
      gapSeconds: 3,
      stops: { left: null, right: null },
    });
  });

  it("累计纳入间隙超过 3 秒时截断，截断后的新时段可再次合并", () => {
    const items = [
      item("SPEAKER_00", 0, 0, 1),
      item("SPEAKER_00", 1, 2.2, 3),
      item("SPEAKER_00", 2, 4.4, 5),
      item("SPEAKER_00", 3, 6.6, 7),
    ];
    const first = computeMergeChain(items, items[0]);
    expect(first).toMatchObject({
      ok: true,
      count: 3,
      start: 0,
      end: 5,
      gapSeconds: 2.6,
      stops: { left: null, right: "budget-exhausted" },
    });
    // 截断后对新时段（[0,5]）再按一次：与 [6.6,7] 间隙 1.6 秒可继续拼合。
    const mergedItem = item("SPEAKER_00", 0, 0, 5);
    const second = computeMergeChain([mergedItem, items[3]], mergedItem);
    expect(second).toMatchObject({ ok: true, count: 2, start: 0, end: 7 });
  });
});
