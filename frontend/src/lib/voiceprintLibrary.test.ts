import { describe, expect, it } from "vitest";
import {
  filterVoiceprintEntries,
  isStaleLibrary,
  sortVoiceprintEntries,
} from "./voiceprintLibrary";
import type { VoiceprintName } from "../types";

const entry = (
  name: string,
  updated_at: string | null,
): VoiceprintName => ({
  name,
  vectors_count: 1,
  source_workspace: null,
  updated_at,
});

describe("sortVoiceprintEntries", () => {
  it("按更新时间倒序，缺失时间排最后", () => {
    const sorted = sortVoiceprintEntries([
      entry("旧", "2026-10-01T10:00:00+00:00"),
      entry("无时间", null),
      entry("新", "2026-10-30T10:00:00+00:00"),
    ]);
    expect(sorted.map((n) => n.name)).toEqual(["新", "旧", "无时间"]);
  });

  it("时间相同时按名字排序", () => {
    const sorted = sortVoiceprintEntries([
      entry("b", "2026-10-01T10:00:00+00:00"),
      entry("a", "2026-10-01T10:00:00+00:00"),
    ]);
    expect(sorted.map((n) => n.name)).toEqual(["a", "b"]);
  });
});

describe("filterVoiceprintEntries", () => {
  const names = [entry("男主", null), entry("Ross", null), entry("Rachel", null)];

  it("空过滤原样返回", () => {
    expect(filterVoiceprintEntries(names, "  ")).toEqual(names);
  });

  it("按子串过滤且大小写不敏感", () => {
    expect(filterVoiceprintEntries(names, "ro").map((n) => n.name)).toEqual(["Ross"]);
    expect(filterVoiceprintEntries(names, "主").map((n) => n.name)).toEqual(["男主"]);
  });

  it("没有匹配时返回空数组", () => {
    expect(filterVoiceprintEntries(names, "无人")).toEqual([]);
  });
});

describe("isStaleLibrary", () => {
  it("模型一致或库为空时不算旧模型", () => {
    expect(isStaleLibrary({ model: "m1", current_model: "m1" })).toBe(false);
    expect(isStaleLibrary({ model: "", current_model: "m1" })).toBe(false);
  });

  it("模型不一致时标记为旧模型", () => {
    expect(isStaleLibrary({ model: "m1", current_model: "m2" })).toBe(true);
  });
});
