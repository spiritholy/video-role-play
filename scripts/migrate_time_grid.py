#!/usr/bin/env python3
"""既有工作区迁移到 0.1 秒时间网格（ADR-0009）。

默认干跑，只报告每个工作区的段数变化、微段清理数与边界位移，不写任何
文件；确认输出无误后加 `--apply` 实际执行。实际执行前会在每个工作区内
`.migration-backup/<时间戳>/` 留一份原文件备份，任一份快照自检不为
active 则整批回滚。

用法：
    backend/.venv/bin/python scripts/migrate_time_grid.py [--workspaces-dir DIR]
    backend/.venv/bin/python scripts/migrate_time_grid.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app import migration  # noqa: E402


def _print_plan(plan: migration.WorkspaceMigration) -> None:
    if not plan.needed:
        print(f"- {plan.name}: 无需迁移（{plan.reason}）")
        return
    version = plan.snapshot_version
    snapshot = (
        f"校正快照 v{version} -> v2"
        if plan.snapshot_needs_migration
        else "无校正快照"
    )
    print(
        f"- {plan.name}: 段数 {plan.before_count} -> {plan.after_count}，"
        f"清理微段 {plan.micro_segments}，"
        f"边界位移 最大 {plan.max_boundary_shift:.3f}s / "
        f"合计 {plan.total_boundary_shift:.3f}s，{snapshot}"
    )
    print(f"  原因：{plan.reason}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspaces-dir",
        type=Path,
        default=REPO_ROOT / "workspaces",
        help="工作区根目录（默认：仓库根 workspaces/）",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="只报告将改动什么，不写任何文件（默认行为）",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="实际执行迁移；执行前强制生成带时间戳的备份",
    )
    args = parser.parse_args(argv)

    root: Path = args.workspaces_dir
    plans = migration.inspect_root(root)
    todo = [plan for plan in plans if plan.needed]
    if not args.apply:
        print(f"干跑模式（不写任何文件）：工作区根目录 {root}")
        for plan in plans:
            _print_plan(plan)
        print(f"共 {len(todo)} 个工作区需要迁移；确认无误后加 --apply 执行。")
        return 0

    print(f"实际执行迁移：工作区根目录 {root}")
    if not todo:
        print("没有需要迁移的工作区。")
        return 0
    try:
        migrated = migration.apply_migration(root)
    except migration.MigrationError as e:
        print(f"迁移失败：{e}", file=sys.stderr)
        if e.rolled_back:
            print("已从备份整批回滚，原文件未留下半迁移状态。", file=sys.stderr)
        else:
            print("原文件未被改动。", file=sys.stderr)
        return 1
    for plan in migrated:
        _print_plan(plan)
        print(f"  备份：{plan.path / migration.BACKUP_DIRNAME}")
    print(f"迁移完成：{len(migrated)} 个工作区。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
