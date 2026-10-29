// 时段边界的行内编辑：点击时间变数字输入，Enter 提交、Esc 或失焦取消。
// 与说话人命名的「失焦即提交」有意不同——边界变更有跨段副作用且不可精确
// 还原，误提交的代价高于多点一次回车（ADR-0008）。
import { useRef, useState } from "react";
import { parseBoundaryInput, type BoundarySide } from "../../lib/boundary";
import { fmtSeconds } from "../../lib/format";

export interface BoundaryTimeEditorProps {
  side: BoundarySide;
  value: number;
  editable: boolean;
  // 提交前夹取到合法位置（不越过最内侧间隔线、吸附到 0.1 秒网格）。
  clampValue: (value: number) => number;
  // 编辑中的实时值（已夹取），null 表示退出编辑；用于披露联动后果。
  onPreview: (value: number | null) => void;
  onCommit: (value: number) => void;
}

export function BoundaryTimeEditor({
  side,
  value,
  editable,
  clampValue,
  onPreview,
  onCommit,
}: BoundaryTimeEditorProps) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  // Enter 提交后紧接着的失焦不得把刚提交的值取消掉。
  const skipBlur = useRef(false);
  const label = side === "start" ? "起始" : "结束";

  function begin() {
    if (!editable) return;
    skipBlur.current = false;
    setText(fmtSeconds(value));
    onPreview(value);
    setEditing(true);
  }

  function cancel() {
    setEditing(false);
    onPreview(null);
  }

  function commit() {
    const parsed = parseBoundaryInput(text);
    setEditing(false);
    skipBlur.current = true;
    onPreview(null);
    if (parsed === null) return;
    onCommit(clampValue(parsed));
  }

  if (!editing) {
    return (
      <button
        type="button"
        className="boundary-time"
        disabled={!editable}
        title={editable ? `点击修改${label}时间（秒，步进 0.1）` : "任务运行中或校正已锁定"}
        onClick={begin}
      >
        {fmtSeconds(value)}
      </button>
    );
  }
  return (
    <input
      className="boundary-time-input"
      type="number"
      step={0.1}
      min={0}
      autoFocus
      value={text}
      aria-label={`修改${label}时间（秒）`}
      onChange={(event) => {
        setText(event.target.value);
        const parsed = parseBoundaryInput(event.target.value);
        onPreview(parsed === null ? null : clampValue(parsed));
      }}
      onKeyDown={(event) => {
        if (event.key === "ArrowUp" || event.key === "ArrowDown") {
          // 按 0.1 秒微调，阻止数字输入的默认步进与页面滚动。
          event.preventDefault();
          const base = parseBoundaryInput(text) ?? value;
          const next = clampValue(
            base + (event.key === "ArrowUp" ? 0.1 : -0.1),
          );
          setText(fmtSeconds(next));
          onPreview(next);
          return;
        }
        if (event.key === "Enter") {
          event.preventDefault();
          commit();
          return;
        }
        if (event.key === "Escape") {
          event.preventDefault();
          cancel();
        }
      }}
      onFocus={(event) => event.currentTarget.select()}
      onBlur={() => {
        if (skipBlur.current) {
          skipBlur.current = false;
          return;
        }
        cancel();
      }}
    />
  );
}
