// 声纹库页的数据与删除：进入页面拉取一次，删除后重拉；不做轮询。
// 删除递增库版本，使已有声纹校验建议作废，故删除后需要重新拉取清单。
import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import { deleteVoiceprintEntry, listVoiceprints } from "../api/voiceprints";
import type { VoiceprintList } from "../types";

export interface VoiceprintLibrary {
  library: VoiceprintList | null;
  voiceprintError: string | null;
  loading: boolean;
  handleDeleteVoiceprint: (name: string) => Promise<void>;
}

export function useVoiceprintLibrary(): VoiceprintLibrary {
  const [library, setLibrary] = useState<VoiceprintList | null>(null);
  const [voiceprintError, setVoiceprintError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    const result = await listVoiceprints();
    setLoading(false);
    if (!result.ok) {
      setVoiceprintError(errorMessage(result, "声纹库加载失败"));
      return;
    }
    setVoiceprintError(null);
    setLibrary(result.data);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleDeleteVoiceprint = useCallback(
    async (name: string) => {
      const confirmed = window.confirm(
        `从声纹库删除「${name}」？\n\n删除后声纹库校验不再比对这个人，已有校验建议会作废。`,
      );
      if (!confirmed) return;
      setVoiceprintError(null);
      const result = await deleteVoiceprintEntry(name);
      if (!result.ok) {
        setVoiceprintError(errorMessage(result, "删除声纹失败"));
        return;
      }
      await load();
    },
    [load],
  );

  return { library, voiceprintError, loading, handleDeleteVoiceprint };
}
