// 选中时段操作面板：试听、新建槽位、删除时段，保存动作按区间数路由——
// 单区间（没有间隔线）改选说话人后保存=整段改派，多区间保存=时段切分。
import { useEffect, useState } from "react";
import type { MutableRefObject } from "react";
import { fmtSeconds } from "../../lib/format";
import { computeMergeChain } from "../../lib/merge";
import { orderedSegmentsOf } from "../../lib/segments";
import { planSplitSave, splitPlayBounds } from "../../lib/split";
import { useCorrectionDraft } from "../../hooks/useCorrectionDraft";
import { SpeakerName } from "../timeline/SpeakerName";
import { SplitIntervalList } from "./SplitIntervalList";
import { SplitTrack } from "./SplitTrack";
import type {
  MergeOutcome,
  MergedSegment,
  Playing,
  SplitInterval,
  SplitOutcome,
  SplitResult,
  Timeline,
  TimelineSegment,
} from "../../types";

// 校正窗口快捷键动作：由 DetailModal 的 keydown 监听触发，与按钮走同一路径。
export interface PanelShortcuts {
  play: () => void;
  deleteSegment: () => void;
  merge: () => void;
}

export interface SplitPanelProps {
  taskId: string;
  segment: TimelineSegment;
  originalSpeaker: string;
  speakerColorValue: string;
  timeline: Timeline;
  names: Record<string, string>;
  editable: boolean;
  playing: Playing | null;
  playPos: number | null;
  onPlay: (seg: Pick<TimelineSegment, "start" | "end">) => void;
  onDelete: (
    segment: TimelineSegment,
  ) => Promise<{ ok: boolean; detail: string | null }>;
  onMerge: (segment: TimelineSegment) => Promise<MergeOutcome>;
  onReassign: (
    segment: TimelineSegment,
    target: string,
  ) => Promise<SplitOutcome>;
  onRename: (label: string, name: string) => Promise<string | null | undefined>;
  onSplit: (
    segment: TimelineSegment,
    results: SplitResult[],
  ) => Promise<{ ok: boolean; detail: string | null; timeline?: Timeline }>;
  onSaved: (timeline: Timeline, merged?: MergedSegment) => void;
  onDirtyChange: (dirty: boolean) => void;
  shortcutRef: MutableRefObject<PanelShortcuts | null>;
}

export function SplitPanel({
  taskId,
  segment,
  originalSpeaker,
  speakerColorValue,
  timeline,
  names,
  editable,
  playing,
  playPos,
  onPlay,
  onDelete,
  onMerge,
  onReassign,
  onRename,
  onSplit,
  onSaved,
  onDirtyChange,
  shortcutRef,
}: SplitPanelProps) {
  const draft = useCorrectionDraft({
    segment,
    originalSpeaker,
    editable,
    onDirtyChange,
  });
  const {
    start,
    end,
    slots,
    targets,
    intervals,
    dirty,
    error,
    setError,
    discardDraft,
    addSlot,
  } = draft;
  const [saving, setSaving] = useState(false);

  const originalSpeakerInfo = timeline.speakers.find(
    (sp) => sp.label === originalSpeaker,
  );

  const playingThis =
    playing !== null &&
    playing.taskId === taskId &&
    playing.speaker === originalSpeaker &&
    playing.start === start &&
    playing.end === end;


  // 试听某个结果区间时高亮对应行：仅比较区间起止与原说话人。
  function isIntervalPlaying(iv: SplitInterval): boolean {
    return (
      playing !== null &&
      playing.taskId === taskId &&
      playing.speaker === originalSpeaker &&
      playing.start === iv.start &&
      playing.end === iv.end
    );
  }

  // 移动播放条：整段试听覆盖 [start, end]，区间试听只在对应区间内移动。
  const playBounds = splitPlayBounds(
    playing,
    taskId,
    originalSpeaker,
    start,
    end,
    intervals,
  );
  const playheadPos =
    playBounds !== null && playPos !== null
      ? Math.min(playBounds.to, Math.max(playBounds.from, playPos))
      : null;

  async function save() {
    const plan = planSplitSave(intervals, targets, originalSpeaker);
    if (!plan.ok) {
      setError(plan.error);
      return;
    }
    setSaving(true);
    const outcome =
      plan.action.kind === "reassign"
        ? await onReassign(segment, plan.action.target)
        : await onSplit(segment, plan.action.results);
    setSaving(false);
    if (!outcome.ok) {
      setError(
        outcome.detail ??
          (plan.action.kind === "reassign" ? "保存改派失败" : "保存切分失败"),
      );
      return;
    }
    if (outcome.timeline) {
      onSaved(outcome.timeline);
    }
    // 弹窗保持打开：清空当前草稿，停留的时段不残留间隔线/分配。
    discardDraft();
  }

  async function confirmDelete() {
    if (!editable || dirty || saving) return;
    if (
      !window.confirm(
        "删除该时段？该区间将不再归属任何说话人，不参与擦除与声纹校验。" +
          "\n\n删除后只能通过「放弃全部校正」恢复。",
      )
    ) {
      return;
    }
    setSaving(true);
    const outcome = await onDelete(segment);
    setSaving(false);
    if (!outcome.ok) {
      setError(outcome.detail ?? "删除时段失败");
      return;
    }
    // 删除成功后保持弹窗打开：选中时段由 DetailModal 依新时间轴自动切换。
  }

  // 合并链在浏览器端算好，确认弹窗才能在执行前披露段数/跨度/纳入间隙。
  async function confirmMerge() {
    if (!editable || dirty || saving) return;
    const plan = computeMergeChain(orderedSegmentsOf(timeline), {
      speaker: originalSpeaker,
      segment,
    });
    if (!plan.ok) {
      setError(plan.reason);
      return;
    }
    const message =
      `将合并 ${plan.count} 个时段为 1 个：合并后总跨度 ${fmtSeconds(plan.span)}s，` +
      `纳入间隙 ${fmtSeconds(plan.gapSeconds)}s。` +
      "\n\n纳入的间隙会出现在擦除掩码中（原本不擦除，重新擦除时会被一并擦掉）。" +
      "\n\n合并不可单独撤销，只能通过「放弃全部校正」恢复。是否继续？";
    if (!window.confirm(message)) {
      return;
    }
    setSaving(true);
    const outcome = await onMerge(segment);
    setSaving(false);
    if (!outcome.ok) {
      setError(outcome.detail ?? "合并时段失败");
      return;
    }
    setError(null);
    if (outcome.timeline) {
      // 段数减少、索引前移：按后端回传的合并后时段定位，弹窗保持打开。
      onSaved(outcome.timeline, outcome.merged);
    }
  }

  function playWholeSegment() {
    onPlay({ start, end });
  }

  // 无依赖数组：每次渲染重新注册，保证闭包里 start/end/dirty/saving 最新。
  useEffect(() => {
    shortcutRef.current = {
      play: playWholeSegment,
      deleteSegment: () => void confirmDelete(),
      merge: () => void confirmMerge(),
    };
    return () => {
      shortcutRef.current = null;
    };
  });

  return (
    <div className="operation-panel">
      <div className="operation-panel-head">
        <span className="dot" style={{ background: speakerColorValue }} />
        <SpeakerName
          label={originalSpeaker}
          name={names[originalSpeaker] ?? originalSpeakerInfo?.name ?? null}
          auto={Boolean(originalSpeakerInfo?.auto && !names[originalSpeaker])}
          editable={editable}
          onRename={onRename}
        />
        <span className="operation-panel-meta">
          {fmtSeconds(start)}s – {fmtSeconds(end)}s
        </span>
        {playingThis && <span className="operation-panel-playing">试听中</span>}
      </div>
      <p className="operation-panel-hint">
        点击拉宽时间轴添加切分间隔线，拖动微调位置，悬停间隔线可删除；未添加间隔线时，在下方改选说话人即为整段改派；试听始终播放整个选中时段（空格键），按 Delete 键删除该时段，按 M 键合并同说话人连续碎段；点击说话人名字可改名。
      </p>
      <div className="operation-panel-actions">
        <button type="button" onClick={playWholeSegment}>
          试听整个选中时段
        </button>
        <button type="button" onClick={addSlot} disabled={!editable}>
          新建说话人槽位
        </button>
        <button
          type="button"
          disabled={!editable || dirty || saving}
          title={
            !editable
              ? "任务运行中或校正已锁定"
              : dirty
                ? "有未保存的草稿（切分或改派），请先放弃草稿"
                : "向两侧收拢同说话人连续碎段，碎段之间的短间隙一并纳入（M 键）"
          }
          onClick={() => void confirmMerge()}
        >
          合并同说话人碎段
        </button>
        <button
          type="button"
          className="danger"
          disabled={!editable || dirty || saving}
          title={
            !editable
              ? "任务运行中或校正已锁定"
              : dirty
                ? "有未保存的草稿（切分或改派），请先放弃草稿"
                : "删除该时段：区间不再归属任何说话人"
          }
          onClick={() => void confirmDelete()}
        >
          删除该时段
        </button>
        {dirty && (
          <button type="button" onClick={discardDraft} disabled={!editable}>
            放弃草稿
          </button>
        )}
      </div>
      <SplitTrack
        draft={draft}
        timeline={timeline}
        editable={editable}
        playBounds={playBounds}
        playheadPos={playheadPos}
      />
      <SplitIntervalList
        draft={draft}
        timeline={timeline}
        names={names}
        editable={editable}
        onPlay={onPlay}
        isIntervalPlaying={isIntervalPlaying}
      />
      {slots.length > 0 && (
        <p className="operation-panel-hint">
          新建说话人槽位保存后按现有规则顺延为 SPEAKER_XX；同一个槽位分配给多个区间时映射为同一个标签。
        </p>
      )}
      {error && <p className="error-text">{error}</p>}
      <div className="split-panel-actions">
        <button
          type="button"
          className="primary"
          onClick={() => void save()}
          disabled={saving || !editable}
        >
          {saving ? "保存中…" : intervals.length === 1 ? "保存改派" : "保存切分"}
        </button>
      </div>
    </div>
  );
}
