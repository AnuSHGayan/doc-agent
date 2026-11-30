import { useCallback } from "react";

import type { FileVersion } from "./api/types";
import { useApp } from "./appContext";
import { ChatPanel } from "./components/ChatPanel";
import { FileList } from "./components/FileList";
import { FilePreview } from "./components/FilePreview";
import { FileUploader } from "./components/FileUploader";
import { VersionHistory } from "./components/VersionHistory";
import { useChatStream } from "./hooks/useChatStream";
import { useFiles } from "./hooks/useFiles";
import { useSession } from "./hooks/useSession";
import { recordAction } from "./telemetry";

export function App() {
  const { api, config } = useApp();
  const session = useSession(api);
  const files = useFiles(api, session.sessionId);
  const chat = useChatStream(api, session.sessionId, files.applyFileVersion);
  const ready = session.status === "ready";

  const { selectedFile, select, upload, remove } = files;
  const { stop, send } = chat;
  const { newSession } = session;

  const contentUrl = useCallback((version: FileVersion) => api.url(version.contentUrl), [api]);

  const recordDownload = useCallback(
    (version: FileVersion) => {
      // Downloads are native navigations (no fetch), so the span marks the action only.
      recordAction("ui.file.download", {
        "file.id": selectedFile?.id ?? "",
        "file.kind": selectedFile?.kind ?? "",
        "file.version": version.version,
      });
    },
    [selectedFile],
  );

  const selectVersion = useCallback(
    (version: number) => {
      if (selectedFile) select(selectedFile.id, version);
    },
    [select, selectedFile],
  );

  const handleFiles = useCallback(
    (list: File[]) => {
      void upload(list);
    },
    [upload],
  );

  const handleDelete = useCallback(
    (fileId: string) => {
      void remove(fileId);
    },
    [remove],
  );

  const handleSend = useCallback(
    (text: string) => {
      void send(text);
    },
    [send],
  );

  const newChat = useCallback(() => {
    stop();
    newSession();
  }, [stop, newSession]);

  return (
    <div className="app">
      <header className="app__header">
        <h1 className="app__title">Document Agent</h1>
        <button type="button" className="button" onClick={newChat} disabled={session.status === "loading"}>
          New chat
        </button>
      </header>

      {session.status === "error" && (
        <p className="banner error" role="alert">
          Could not start a session: {session.error}
        </p>
      )}

      <main className="app__main">
        <aside className="panel panel--files" aria-label="Files">
          <FileUploader
            disabled={!ready}
            uploads={files.uploads}
            onFiles={handleFiles}
            onDismiss={files.dismissUpload}
          />
          {files.filesError && (
            <p className="error" role="alert">
              {files.filesError}
            </p>
          )}
          <FileList
            files={files.files}
            selectedFileId={files.selection?.fileId ?? null}
            onSelect={select}
            onDelete={handleDelete}
          />
          {selectedFile && files.selectedVersion && (
            <>
              <FilePreview
                file={selectedFile}
                version={files.selectedVersion}
                preview={files.preview}
                contentUrl={contentUrl(files.selectedVersion)}
                onDownload={() => {
                  if (files.selectedVersion) recordDownload(files.selectedVersion);
                }}
              />
              <VersionHistory
                file={selectedFile}
                selectedVersion={files.selection?.version ?? null}
                contentUrl={contentUrl}
                onSelect={selectVersion}
                onDownload={recordDownload}
              />
            </>
          )}
        </aside>

        <section className="panel panel--chat" aria-label="Chat">
          <ChatPanel
            messages={chat.messages}
            streaming={chat.streaming}
            disabled={!ready}
            historyError={chat.historyError}
            traceUiUrl={config.traceUiUrl}
            onSend={handleSend}
            onStop={stop}
          />
        </section>
      </main>
    </div>
  );
}
