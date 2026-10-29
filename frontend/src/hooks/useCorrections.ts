// 人工校正 (Manual Correction) 的段级写操作：改派、时段切分、时段删除，
// 以及放弃全部校正。错误文案按任务键控，供时间轴区块就近展示。
import { useCallback, useState } from "react";
import { errorMessage } from "../api/client";
import {
  deleteCorrections,
  postSegmentMerge,
  putSegmentSpeaker,
  putSegmentSplit,
  removeSegment,
} from "../api/corrections";
import { workspaceKey } from "../lib/workspace";
import type {
  MergeOutcome,
  MutationOutcome,
  SplitOutcome,
  SplitResult,
  Task,
  TimelineSegment,
  TimelineUpdate,
} from "../types";

export interface Corrections {
  correctionError: Record<string, string | null>;
  reassignSegment: (
    task: Task,
    segment: TimelineSegment,
    target: string,
  ) => Promise<SplitOutcome>;
  splitSegment: (
    task: Task,
    segment: TimelineSegment,
    results: SplitResult[],
  ) => Promise<SplitOutcome>;
  deleteSegment: (
    task: Task,
    segment: TimelineSegment,
  ) => Promise<MutationOutcome>;
  mergeSegment: (
    task: Task,
    segment: TimelineSegment,
  ) => Promise<MergeOutcome>;
  discardCorrections: (task: Task) => Promise<void>;
}

export function useCorrections(deps: {
  applyTimeline: (data: TimelineUpdate) => void;
}): Corrections {
  const { applyTimeline } = deps;
  const [correctionError, setCorrectionError] = useState<
    Record<string, string | null>
  >({});

  const reassignSegment = useCallback(
    async (
      task: Task,
      segment: TimelineSegment,
      target: string,
    ): Promise<SplitOutcome> => {
      const result = await putSegmentSpeaker(task.id, segment.index, target);
      if (!result.ok) {
        return { ok: false, detail: errorMessage(result, "改派说话人失败") };
      }
      applyTimeline({
        taskId: task.id,
        workspaceKey: workspaceKey(task),
        timeline: result.data,
      });
      return { ok: true, detail: null, timeline: result.data };
    },
    [applyTimeline],
  );

  const splitSegment = useCallback(
    async (
      task: Task,
      segment: TimelineSegment,
      results: SplitResult[],
    ): Promise<SplitOutcome> => {
      const result = await putSegmentSplit(task.id, segment.index, results);
      if (!result.ok) {
        return { ok: false, detail: errorMessage(result, "保存切分失败") };
      }
      applyTimeline({
        taskId: task.id,
        workspaceKey: workspaceKey(task),
        timeline: result.data,
      });
      return { ok: true, detail: null, timeline: result.data };
    },
    [applyTimeline],
  );

  const deleteSegment = useCallback(
    async (
      task: Task,
      segment: TimelineSegment,
    ): Promise<MutationOutcome> => {
      setCorrectionError((prev) => ({ ...prev, [task.id]: null }));
      const result = await removeSegment(task.id, segment.index);
      if (!result.ok) {
        const detail = errorMessage(result, "删除时段失败");
        setCorrectionError((prev) => ({ ...prev, [task.id]: detail }));
        return { ok: false, detail };
      }
      applyTimeline({
        taskId: task.id,
        workspaceKey: workspaceKey(task),
        timeline: result.data,
      });
      return { ok: true, detail: null };
    },
    [applyTimeline],
  );

  const mergeSegment = useCallback(
    async (
      task: Task,
      segment: TimelineSegment,
    ): Promise<MergeOutcome> => {
      setCorrectionError((prev) => ({ ...prev, [task.id]: null }));
      const result = await postSegmentMerge(task.id, segment.index);
      if (!result.ok) {
        const detail = errorMessage(result, "合并时段失败");
        setCorrectionError((prev) => ({ ...prev, [task.id]: detail }));
        return { ok: false, detail };
      }
      applyTimeline({
        taskId: task.id,
        workspaceKey: workspaceKey(task),
        timeline: result.data,
      });
      // 段数减少会让索引前移：把后端回传的新 index 一并交给弹窗重定位。
      return { ok: true, detail: null, timeline: result.data, merged: result.data.merged };
    },
    [applyTimeline],
  );

  const discardCorrections = useCallback(
    async (task: Task) => {
      setCorrectionError((prev) => ({ ...prev, [task.id]: null }));
      const result = await deleteCorrections(task.id);
      if (!result.ok) {
        const message = errorMessage(result, "放弃校正失败");
        setCorrectionError((prev) => ({ ...prev, [task.id]: message }));
        return;
      }
      applyTimeline({
        taskId: task.id,
        workspaceKey: workspaceKey(task),
        timeline: result.data,
      });
    },
    [applyTimeline],
  );

  return {
    correctionError,
    reassignSegment,
    splitSegment,
    deleteSegment,
    mergeSegment,
    discardCorrections,
  };
}
