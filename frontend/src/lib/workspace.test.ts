import { describe, expect, it } from "vitest";
import { workspaceMigrationHint } from "./workspace";

describe("workspaceMigrationHint", () => {
  it("未迁移工作区给出运行迁移脚本的明确提示", () => {
    const hint = workspaceMigrationHint({ needs_migration: true });
    expect(hint).toContain("需要迁移");
    expect(hint).toContain("scripts/migrate_time_grid.py");
  });

  it("已迁移工作区不提示", () => {
    expect(workspaceMigrationHint({ needs_migration: false })).toBeNull();
  });
});
