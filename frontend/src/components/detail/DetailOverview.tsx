// 详情弹窗顶部的全片总览：所有说话人时间对齐的轨道 + 悬停跟随的放大镜。
import { useState, type MouseEvent as ReactMouseEvent } from "react";
import { fmtTime } from "../../lib/format";
import {
  magnifierPosition,
  magnifierTimeFromClientX,
  magnifierWindow,
} from "../../lib/magnifier";
import { speakerColor } from "../../lib/speakers";
import { SegmentTrack } from "../timeline/SegmentTrack";
import { SpeakerName } from "../timeline/SpeakerName";
import { TimelineMagnifier } from "./TimelineMagnifier";
import type { Playing, Timeline, TimelineSegment } from "../../types";

export interface DetailOverviewProps {
  taskId: string;
  timeline: Timeline;
  names: Record<string, string>;
  duration: number;
  playing: Playing | null;
  editable: boolean;
  selectedKey: string | null;
  onSelect: (speakerLabel: string, seg: TimelineSegment) => void;
  onRename: (label: string, name: string) => Promise<string | null | undefined>;
}

export function DetailOverview({
  taskId,
  timeline,
  names,
  duration,
  playing,
  editable,
  selectedKey,
  onSelect,
  onRename,
}: DetailOverviewProps) {
  const [hoverTime, setHoverTime] = useState<number | null>(null);
  const [hoverClientX, setHoverClientX] = useState(0);
  const [hoverClientY, setHoverClientY] = useState(0);

  // 固定 8 秒放大镜窗口：以悬停时间为中心，靠近片头/片尾时整体平移保持 8 秒。
  const { windowStart, windowEnd, windowSeconds, centerPct } = magnifierWindow(
    duration,
    hoverTime,
  );

  // 放大镜只在时段轨道区域内触发：悬停名字列、标题或时间轴不显示；时间按
  // 悬停行自己的轨道换算（各行名字列宽度不同，轨道左边缘并不一致）。
  function handleOverviewMove(event: ReactMouseEvent<HTMLDivElement>) {
    if (duration <= 0) return;
    const trackEl =
      event.target instanceof Element
        ? event.target.closest<HTMLElement>(".overview-track")
        : null;
    const rect = trackEl?.getBoundingClientRect();
    if (!rect || rect.width <= 0) {
      setHoverTime(null);
      return;
    }
    setHoverClientX(event.clientX);
    setHoverClientY(event.clientY);
    setHoverTime(magnifierTimeFromClientX(event.clientX, rect, duration));
  }

  const magnifier = magnifierPosition(
    hoverClientX,
    hoverClientY,
    centerPct,
    window.innerWidth,
  );

  return (
    <div
      className="detail-overview"
      onMouseMove={handleOverviewMove}
      onMouseLeave={() => setHoverTime(null)}
    >
      <p className="detail-overview-title">
        全片总览（点击或 ← → 键选中时段，空格试听、Delete 删除，点击名字可改名；悬停显示固定 8 秒放大镜）
      </p>
      {timeline.speakers.map((sp) => {
        const color = speakerColor(timeline.speakers, sp.label);
        return (
          <div key={sp.label} className="overview-row">
            <span className="overview-chip">
              <span className="dot" style={{ background: color }} />
              <SpeakerName
                label={sp.label}
                name={names[sp.label] ?? sp.name ?? null}
                auto={Boolean(sp.auto && !names[sp.label])}
                editable={editable}
                onRename={onRename}
              />
              <span className="overview-chip-time">{fmtTime(sp.speech_time)}</span>
            </span>
            <SegmentTrack
              taskId={taskId}
              duration={duration}
              speaker={sp}
              color={color}
              playing={playing}
              selectedKey={selectedKey}
              onSelect={onSelect}
              variant="overview"
            />
          </div>
        );
      })}
      {duration > 0 && (
        <div className="overview-axis">
          <span />
          <div className="overview-axis-canvas">
            {Array.from({ length: 5 }, (_, i) => (
              <span key={i}>{fmtTime((duration * i) / 4)}</span>
            ))}
          </div>
        </div>
      )}
      {hoverTime !== null && windowSeconds > 0 && (
        <TimelineMagnifier
          timeline={timeline}
          windowStart={windowStart}
          windowEnd={windowEnd}
          windowSeconds={windowSeconds}
          centerPct={centerPct}
          hoverTime={hoverTime}
          left={magnifier.left}
          top={magnifier.top}
        />
      )}
    </div>
  );
}
