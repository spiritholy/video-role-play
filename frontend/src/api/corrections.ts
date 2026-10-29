// 人工校正 (Manual Correction) 的写接口：替换时段（保存校正草稿）、时段删除、
// 放弃全部校正，以及说话人命名。成功时一律返回校正后的最新时间轴。
import { request, jsonInit, type ApiResult } from "./client";
import type {
  CorrectionSaveBody,
  MergeResponse,
  Timeline,
} from "../types";

export interface SpeakerNameResult {
  label: string;
  name: string | null;
}

// 保存校正草稿：起止变更与间隔线一次原子提交到同一替换端点。
export function putSegmentReplace(
  taskId: string,
  index: number,
  body: CorrectionSaveBody,
): Promise<ApiResult<Timeline>> {
  return request<Timeline>(
    `/api/tasks/${taskId}/segments/${index}`,
    jsonInit("PUT", body),
  );
}

export function postSegmentMerge(
  taskId: string,
  index: number,
): Promise<ApiResult<MergeResponse>> {
  return request<MergeResponse>(
    `/api/tasks/${taskId}/segments/${index}/merge`,
    { method: "POST" },
  );
}

export function removeSegment(
  taskId: string,
  index: number,
): Promise<ApiResult<Timeline>> {
  return request<Timeline>(`/api/tasks/${taskId}/segments/${index}`, {
    method: "DELETE",
  });
}

export function deleteCorrections(taskId: string): Promise<ApiResult<Timeline>> {
  return request<Timeline>(`/api/tasks/${taskId}/corrections`, {
    method: "DELETE",
  });
}

export function putSpeakerName(
  taskId: string,
  label: string,
  name: string,
): Promise<ApiResult<SpeakerNameResult>> {
  return request<SpeakerNameResult>(
    `/api/tasks/${taskId}/speakers/${encodeURIComponent(label)}/name`,
    jsonInit("PUT", { name }),
  );
}
