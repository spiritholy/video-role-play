// 声纹库页：跨视频收藏的人物声纹清单，支持按名字过滤与逐条删除。
// 旧模型条目仍列出（供清理），但标注为不参与校验。
import { useState } from "react";
import { useVoiceprintLibrary } from "../hooks/useVoiceprintLibrary";
import { fmtLocalDateTime } from "../lib/format";
import {
  filterVoiceprintEntries,
  isStaleLibrary,
  sortVoiceprintEntries,
} from "../lib/voiceprintLibrary";
import type { VoiceprintName } from "../types";

export function VoiceprintLibraryPage() {
  const { library, voiceprintError, loading, handleDeleteVoiceprint } =
    useVoiceprintLibrary();
  const [filter, setFilter] = useState("");

  const stale = library ? isStaleLibrary(library) : false;
  const entries = library
    ? filterVoiceprintEntries(sortVoiceprintEntries(library.names), filter)
    : [];

  return (
    <main className="app">
      <header className="app-head">
        <a className="nav-link" href="/">
          ← 视频人声擦除
        </a>
      </header>

      <h1>
        声纹库
        {library && (
          <span className="voiceprint-meta">
            已积累 {library.names.length} 个人物
          </span>
        )}
      </h1>

      <p className="voiceprint-hint">
        声纹在任务页的说话人列表里显式存入；跨视频复用需在任务页点击「用声纹库校验」。
        校验只给出建议，经你确认后才会修改时段。误入库的人物可在此删除。
      </p>

      {voiceprintError && <p className="error-text">{voiceprintError}</p>}
      {loading && <p className="empty">加载中…</p>}

      {!loading && library && (
        <>
          {stale && (
            <div className="voiceprint-banner">
              当前声纹库属于旧模型 {library.model}，以下条目不参与校验；删除后可重新入库。
            </div>
          )}

          {library.names.length === 0 ? (
            <p className="empty">
              还没有声纹。在任务页的说话人列表里点「存入声纹」。
            </p>
          ) : (
            <>
              <input
                className="voiceprint-filter"
                type="text"
                placeholder="按名字过滤"
                aria-label="按名字过滤声纹库"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              />
              {entries.length === 0 ? (
                <p className="empty">没有匹配的声纹条目。</p>
              ) : (
                <ul className="voiceprint-list">
                  {entries.map((n) => (
                    <VoiceprintRow
                      key={n.name}
                      entry={n}
                      stale={stale}
                      onDelete={handleDeleteVoiceprint}
                    />
                  ))}
                </ul>
              )}
            </>
          )}
        </>
      )}
    </main>
  );
}

function VoiceprintRow({
  entry,
  stale,
  onDelete,
}: {
  entry: VoiceprintName;
  stale: boolean;
  onDelete: (name: string) => Promise<void>;
}) {
  return (
    <li className="voiceprint-row">
      <span className="voiceprint-name">{entry.name}</span>
      {stale && <span className="voiceprint-stale">旧模型 · 不参与校验</span>}
      <span className="voiceprint-count">{entry.vectors_count} 个声纹</span>
      <span className="voiceprint-source">
        {entry.source_workspace ? `来自 ${entry.source_workspace}` : "来源未知"}
      </span>
      <span className="voiceprint-updated">
        更新于 {fmtLocalDateTime(entry.updated_at)}
      </span>
      <button
        className="delete"
        title={`从声纹库删除「${entry.name}」`}
        onClick={() => onDelete(entry.name)}
      >
        删除
      </button>
    </li>
  );
}
