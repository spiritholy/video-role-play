import { describe, expect, it } from "vitest";
import type { SplitInterval } from "../types";
import { NO_CHANGES, planCorrectionSave } from "./correction";
import { NEW_SLOT_TOKEN } from "./split";

const iv = (start: number, end: number, i: number): SplitInterval => ({
  key: `iv${i}`,
  start,
  end,
});

describe("planCorrectionSave", () => {
  const two = [iv(10, 15, 0), iv(15, 20, 1)];
  const base = {
    start: 10,
    end: 20,
    originalStart: 10,
    originalEnd: 20,
    originalSpeaker: "SPEAKER_00",
  };

  it("单区间改归属：起止沿用原值，一次替换提交", () => {
    expect(
      planCorrectionSave({
        ...base,
        intervals: [iv(10, 20, 0)],
        targets: ["SPEAKER_01"],
      }),
    ).toEqual({
      ok: true,
      body: {
        start: 10,
        end: 20,
        results: [{ start: 10, end: 20, target: "SPEAKER_01" }],
      },
    });
  });

  it("只改起止、归属全不变时仍可保存", () => {
    expect(
      planCorrectionSave({
        ...base,
        start: 9.5,
        intervals: [iv(9.5, 20, 0)],
        targets: ["SPEAKER_00"],
      }),
    ).toEqual({
      ok: true,
      body: {
        start: 9.5,
        end: 20,
        results: [{ start: 9.5, end: 20, target: "SPEAKER_00" }],
      },
    });
  });

  it("起止与间隔线混在一份草稿里：结果区间覆盖草稿起止", () => {
    expect(
      planCorrectionSave({
        ...base,
        start: 9.5,
        end: 20.5,
        intervals: [iv(9.5, 15, 0), iv(15, 20.5, 1)],
        targets: ["SPEAKER_00", "new-slot-1"],
      }),
    ).toEqual({
      ok: true,
      body: {
        start: 9.5,
        end: 20.5,
        results: [
          { start: 9.5, end: 15, target: "SPEAKER_00" },
          { start: 15, end: 20.5, target: NEW_SLOT_TOKEN, slot: "new-slot-1" },
        ],
      },
    });
  });

  it("无任何变化时不发起请求", () => {
    expect(
      planCorrectionSave({
        ...base,
        intervals: [iv(10, 20, 0)],
        targets: ["SPEAKER_00"],
      }),
    ).toEqual({ ok: false, error: NO_CHANGES });
    // 只有间隔线、归属仍全是原说话人：同样没有可保存的变化
    expect(
      planCorrectionSave({
        ...base,
        intervals: two,
        targets: ["SPEAKER_00", "SPEAKER_00"],
      }),
    ).toEqual({ ok: false, error: NO_CHANGES });
  });

  it("结果区间窄于 0.1 秒时拒绝", () => {
    expect(
      planCorrectionSave({
        ...base,
        intervals: [iv(10, 10.05, 0), iv(10.05, 20, 1)],
        targets: ["SPEAKER_01", "SPEAKER_00"],
      }),
    ).toEqual({ ok: false, error: "每个结果区间至少 0.1 秒" });
  });

  it("有区间未指定说话人时拒绝", () => {
    expect(
      planCorrectionSave({ ...base, intervals: two, targets: ["SPEAKER_01", ""] }),
    ).toEqual({ ok: false, error: "所有结果区间都必须指定说话人" });
    expect(
      planCorrectionSave({ ...base, intervals: two, targets: ["SPEAKER_01"] }),
    ).toEqual({ ok: false, error: "所有结果区间都必须指定说话人" });
  });

  it("没有结果区间时拒绝", () => {
    expect(
      planCorrectionSave({ ...base, intervals: [], targets: [] }),
    ).toEqual({ ok: false, error: "没有可保存的结果区间" });
  });
});
