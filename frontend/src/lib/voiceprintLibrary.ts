// 声纹库清单的展示规则：最近更新优先、名字过滤、旧模型判定。
import type { VoiceprintList, VoiceprintName } from "../types";

// 更新时间倒序（最近入库/改动在前），缺失时间的条目排最后，同时间按名字。
export function sortVoiceprintEntries(names: VoiceprintName[]): VoiceprintName[] {
  return [...names].sort((a, b) => {
    const at = a.updated_at ?? "";
    const bt = b.updated_at ?? "";
    if (at !== bt) {
      if (!at) return 1;
      if (!bt) return -1;
      return bt.localeCompare(at);
    }
    return a.name.localeCompare(b.name, "zh-CN");
  });
}

// 名字子串过滤（大小写不敏感），空过滤原样返回。
export function filterVoiceprintEntries(
  names: VoiceprintName[],
  filter: string,
): VoiceprintName[] {
  const query = filter.trim().toLocaleLowerCase();
  if (!query) return names;
  return names.filter((n) => n.name.toLocaleLowerCase().includes(query));
}

// 库内条目是否全部属于旧模型：模型不一致时校验视为不存在。
export function isStaleLibrary(
  library: Pick<VoiceprintList, "model" | "current_model">,
): boolean {
  return Boolean(library.model) && library.model !== library.current_model;
}
