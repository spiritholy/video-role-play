// 校正草稿轨道：结果区间色块、可拖拽间隔线（悬停可删）、移动播放条，
// 以及贴在轨道两端的起止边界编辑。
import type { ReactNode } from "react";
import { fmtTime } from "../../lib/format";
import { isNewSlotTarget } from "../../lib/split";
import { speakerColor } from "../../lib/speakers";
import type { BoundarySide } from "../../lib/boundary";
import type { CorrectionDraft } from "../../hooks/useCorrectionDraft";
import type { Timeline } from "../../types";

export interface CorrectionTrackProps {
  draft: CorrectionDraft;
  timeline: Timeline;
  editable: boolean;
  playBounds: { from: number; to: number } | null;
  playheadPos: number | null;
  // 起止编辑器由面板构建（夹取与联动后果都在面板里），轨道只负责摆到两端。
  renderBoundary: (side: BoundarySide) => ReactNode;
}

export function CorrectionTrack({
  draft,
  timeline,
  editable,
  playBounds,
  playheadPos,
  renderBoundary,
}: CorrectionTrackProps) {
  const {
    intervals,
    targets,
    markers,
    hovered,
    pct,
    durPct,
    markerLeft,
    setHovered,
    deleteMarker,
    onMarkerPointerDown,
    onMarkerPointerMove,
    onMarkerPointerUp,
    onTrackClick,
    trackRef,
    dragGuard,
    targetLabel,
  } = draft;
  return (
    <div className="correction-track">
      <div
        className="correction-track-canvas"
        ref={trackRef}
        onPointerDown={() => {
          dragGuard.current = false;
        }}
        onClick={onTrackClick}
      >
        {intervals.map((iv, i) => {
          const label = targets[i];
          const color =
            label && !isNewSlotTarget(label)
              ? speakerColor(timeline.speakers, label)
              : "#b8bec7";
          return (
            <div
              key={iv.key}
              className="correction-interval"
              style={{
                left: pct(iv.start),
                width: durPct(iv.end - iv.start),
                background: color,
              }}
              title={`${label ? targetLabel(label) : "未指定"} · ${fmtTime(iv.start)} – ${fmtTime(iv.end)}`}
            />
          );
        })}
        {markers.map((m, index) => (
          <div
            key={`m${index}`}
            className="correction-marker"
            style={{ left: markerLeft(m) }}
            onPointerDown={(e) => onMarkerPointerDown(e, index)}
            onPointerMove={(e) => onMarkerPointerMove(e, index)}
            onPointerUp={(e) => onMarkerPointerUp(e, index)}
            onMouseEnter={() => setHovered(index)}
            onMouseLeave={() => setHovered((h) => (h === index ? null : h))}
          >
            <div className="correction-marker-line" />
            {hovered === index && editable && (
              <button
                type="button"
                className="correction-marker-delete"
                title="删除此间隔线"
                onPointerDown={(e) => e.stopPropagation()}
                onClick={(e) => {
                  e.stopPropagation();
                  deleteMarker(index);
                }}
              >
                ×
              </button>
            )}
          </div>
        ))}
        {playheadPos !== null && playBounds !== null && (
          <div className="correction-playhead" style={{ left: pct(playheadPos) }}>
            <span className="correction-playhead-time">{fmtTime(playheadPos)}</span>
          </div>
        )}
      </div>
      <div className="correction-axis">
        <span className="correction-axis-edge">
          {renderBoundary("start")}s
        </span>
        <span className="correction-axis-edge">
          {renderBoundary("end")}s
        </span>
      </div>
    </div>
  );
}
