// 工作区 (Workspace) 键：同源多任务共享同一份说话人命名。
import type { Task, WorkspaceItem } from "../types";

export function workspaceKey(t: Task): string {
  return t.workspace_dir ?? t.id;
}

// 未迁移工作区的明确提示：告诉用户校正没有消失，而是需要运行迁移脚本。
export function workspaceMigrationHint(
  w: Pick<WorkspaceItem, "needs_migration">,
): string | null {
  if (!w.needs_migration) return null;
  return "需要迁移：运行 scripts/migrate_time_grid.py --apply 对齐 0.1 秒时间网格";
}
