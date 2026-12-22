import React, { useRef, useEffect, useState } from "react";
import { useHotkeys } from "react-hotkeys-hook";
import { v4 as uuidv4 } from "uuid";
import { useStore } from "../../modules/store";
import toast from "react-hot-toast";
import { Thumbnail } from "../Thumbnail/Thumbnail";
import { useTranslation } from "react-i18next";
import { updateAgent } from "../../modules/apiCalls";
import { SpeechHandler } from "../SpeechHandler/SpeechHandler";
import { LiveVoice } from "../LiveVoice/LiveVoice";
import { WebsiteFetcher } from "../WebsiteFetcher/WebsiteFetcher";
import { DriveFilePicker } from "../DriveFilePicker/DriveFilePicker";
import { ExistingFilePicker } from "./ExistingFilePicker";
import { TAttachment } from "../../types";

import { useIsFeatureEnabled } from "../../hooks/useFeatureFlag";
import { PoweredByMasscer } from "../PoweredByMasscer/PoweredByMasscer";
import "./ChatInput.css";

import {
  Modal,
  Button,
  ActionIcon,
  Switch,
  NumberInput,
  Stack,
  Group,
  Text,
  Title,
  Divider,
  Indicator,
  Menu,
  Textarea as MantineTextarea,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconSend,
  IconPencil,
  IconFileText,
  IconSettings,
  IconPlus,
  IconFilePlus,
  IconLink,
  IconTrash,
  IconBrandGoogleDrive,
  IconTree,
  IconUsers,
  IconAdjustments,
  IconSquareRounded,
} from "@tabler/icons-react";
import {
  cancelAgentTask,
  isLockedMasscerAgent,
  isComplianceAssistant,
} from "../../modules/apiCalls";
import { agentsInChatSelectionOrder } from "../../modules/agentSelection";
import { ToolsSelectorModal } from "../ToolsSelectorModal/ToolsSelectorModal";
import { ContextWindowMeter } from "./ContextWindowMeter";

interface ChatInputProps {
  handleSendMessage: (input: string) => Promise<boolean>;
  initialInput: string;
  readOnly?: boolean;
  readOnlyMessage?: string;
  composerMode?: "agent" | "human" | "readonly";
  contextRevision?: string | number;
}

const TEXT_EXTENSIONS = [
  "csv",
  "tsv",
  "json",
  "jsonl",
  "ndjson",
  "md",
  "markdown",
  "txt",
  "text",
  "log",
  "yml",
  "yaml",
  "xml",
  "html",
  "htm",
  "css",
  "js",
  "jsx",
  "mjs",
  "cjs",
  "ts",
  "tsx",
  "py",
  "sql",
  "ini",
  "cfg",
  "conf",
  "toml",
  "env",
  "rst",
  "tex",
  "sh",
  "bash",
  "bat",
  "ps1",
  "svg",
  "graphql",
  "gql",
];

const CHAT_FILE_ACCEPT = [
  ".png,.jpeg,.jpg,.gif,.webp,.pdf,.doc,.docx,.xls,.xlsx,.xlsm",
  TEXT_EXTENSIONS.map((ext) => `.${ext}`).join(","),
  "text/*,application/json,application/ld+json,text/csv",
].join(",");

const allowedDocumentTypes = [
  "application/pdf",
  "text/plain",
  "text/html",
  "text/xml",
  "text/csv",
  "application/xml",
  "application/json",
  "application/ld+json",
  "application/csv",
  "application/x-ndjson",
  "application/yaml",
  "application/x-yaml",
  "application/javascript",
  "application/msword",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "application/vnd.ms-excel",
  "application/msexcel",
  "application/vnd.ms-excel.sheet.macroEnabled.12",
];

const allowedImageTypes = [
  "image/png",
  "image/jpeg",
  "image/gif",
  "image/webp",
];

const allowedChatExtensions = new Set([
  "png",
  "jpeg",
  "jpg",
  "gif",
  "webp",
  "pdf",
  "doc",
  "docx",
  "xls",
  "xlsx",
  "xlsm",
  ...TEXT_EXTENSIONS,
]);

function chatFileExtension(name: string): string {
  const i = name.lastIndexOf(".");
  if (i < 0) return "";
  return name.slice(i + 1).toLowerCase();
}

function isAllowedChatFile(file: File): boolean {
  if (file.type.startsWith("text/")) return true;
  if (
    allowedImageTypes.includes(file.type) ||
    allowedDocumentTypes.includes(file.type)
  ) {
    return true;
  }
  return allowedChatExtensions.has(chatFileExtension(file.name));
}

function attachChatFiles(
  files: FileList | File[],
  addAttachment: (attachment: TAttachment, saved?: boolean) => void,
  existingFilesOnly: boolean,
  onRejected: () => void,
) {
  for (const file of Array.from(files)) {
    if (!isAllowedChatFile(file)) {
      onRejected();
      continue;
    }
    const reader = new FileReader();
    reader.onload = (event) => {
      const dataUrl = event.target?.result;
      if (!dataUrl) return;
      addAttachment(
        {
          content: dataUrl as string,
          file,
          type: file.type,
          name: file.name,
          text: "",
        },
        existingFilesOnly,
      );
    };
    reader.readAsDataURL(file);
  }
}

function useChatFileDrop(enabled: boolean, existingFilesOnly: boolean) {
  const { t } = useTranslation();
  const addAttachment = useStore((s) => s.addAttachment);
  const [dragging, setDragging] = useState(false);
  const depth = useRef(0);

  const hasFiles = (event: React.DragEvent) =>
    Array.from(event.dataTransfer?.types ?? []).includes("Files");

  const onDragEnter = (event: React.DragEvent) => {
    if (!enabled || !hasFiles(event)) return;
    event.preventDefault();
    depth.current += 1;
    setDragging(true);
  };

  const onDragOver = (event: React.DragEvent) => {
    if (!enabled || !hasFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  };

  const onDragLeave = (event: React.DragEvent) => {
    if (!enabled) return;
    event.preventDefault();
    depth.current = Math.max(0, depth.current - 1);
    if (depth.current === 0) setDragging(false);
  };

  const onDrop = (event: React.DragEvent) => {
    if (!enabled) return;
    event.preventDefault();
    depth.current = 0;
    setDragging(false);
    const files = event.dataTransfer?.files;
    if (!files?.length) return;
    attachChatFiles(files, addAttachment, existingFilesOnly, () =>
      toast.error(t("file-type-not-allowed")),
    );
  };

  return {
    dragging,
    fileDropHandlers: { onDragEnter, onDragOver, onDragLeave, onDrop },
  };
}

const getCommand = (text: string): string | null => {
  const regex = /k\/(.*)$/;
  const match = text.match(regex);
  return match ? match[1] : null;
};

export const ChatInput: React.FC<ChatInputProps> = ({
  handleSendMessage,
  initialInput,
  readOnly = false,
  readOnlyMessage,
  composerMode,
  contextRevision = 0,
}) => {
  const { t } = useTranslation();
  const {
    attachments,
    addAttachment,
    chatState,
    toggleWritingMode,
    setSpecifiedUrls,
    agentTaskStatus,
    agentTaskConversationId,
    conversationId,
    agents,
  } = useStore((state) => ({
    attachments: state.chatState.attachments,
    addAttachment: state.addAttachment,
    chatState: state.chatState,
    toggleWritingMode: state.toggleWrittingMode,
    setSpecifiedUrls: state.setSpecifiedUrls,
    agentTaskStatus: state.agentTaskStatus,
    agentTaskConversationId: state.agentTaskConversationId,
    conversationId: state.conversation?.id,
    agents: state.agents,
  }));

  const showStopButton =
    !!agentTaskStatus &&
    !!agentTaskConversationId &&
    agentTaskConversationId === conversationId;

  useEffect(() => {
    console.debug("[agent-task] stop button visibility", {
      showStopButton,
      agentTaskStatus,
      agentTaskConversationId,
      conversationId,
      scopedOut:
        !!agentTaskStatus &&
        !!agentTaskConversationId &&
        agentTaskConversationId !== conversationId,
    });
  }, [
    showStopButton,
    agentTaskStatus,
    agentTaskConversationId,
    conversationId,
  ]);

  const isLockedMasscerChat =
    chatState.selectedAgents.length === 1 &&
    (() => {
      const slug = chatState.selectedAgents[0];
      const agent = agents.find((a) => a.slug === slug);
      return agent != null && isLockedMasscerAgent(agent);
    })();
  const isComplianceChat =
    chatState.selectedAgents.length === 1 &&
    (() => {
      const slug = chatState.selectedAgents[0];
      const agent = agents.find((a) => a.slug === slug);
      return agent != null && isComplianceAssistant(agent);
    })();

  const [textPrompt, setTextPrompt] = useState(initialInput);
  const isTranscribeEnabled = useIsFeatureEnabled("transcribe-on-chat");
  const isLiveVoiceEnabled = useIsFeatureEnabled("live-voice-chat");
  const liveVoiceAgent =
    chatState.selectedAgents.length === 1
      ? agents.find((a) => a.slug === chatState.selectedAgents[0]) ?? null
      : null;

  useEffect(() => {
    setTextPrompt(initialInput);
  }, [initialInput]);

  useEffect(() => {
    const command = getCommand(textPrompt);
    if (command) {
      console.log(command);
    }
  }, [textPrompt]);

  const handlePaste = (event: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const items = event.clipboardData.items;
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      if (allowedImageTypes.includes(item.type)) {
        const blob = item.getAsFile();
        const reader = new FileReader();

        reader.onload = (event) => {
          const target = event.target;
          if (!target) return;
          const dataUrl = target.result;
          if (!dataUrl) return;
          const id = uuidv4();

          if (!blob) return;

          addAttachment({
            content: dataUrl as string,
            type: "image",
            name: id,
            file: blob,
            text: "",
          });
        };
        if (blob) reader.readAsDataURL(blob);
      }
    }
  };

  const handleAudioTranscript = (
    transcript: string,
    audioUrl: string,
    base64Audio: string
  ) => {
    setTextPrompt((prev) => prev + " " + transcript);
  };

  const handleKeyDown = async (
    event: React.KeyboardEvent<HTMLTextAreaElement>
  ) => {
    if (event.key === "Enter" && event.shiftKey) return;
    if (event.key === "Enter" && chatState.writtingMode) return;
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (showStopButton) return;
      const messageSent = await handleSendMessage(textPrompt);
      if (messageSent) setTextPrompt("");
    }
  };

  const setAgentTaskStatus = useStore((state) => state.setAgentTaskStatus);

  const handleCancelAgentTask = async () => {
    if (!conversationId) return;
    console.debug("[agent-task] stop clicked — optimistic clear", {
      conversationId,
    });
    try {
      setAgentTaskStatus(null);
      await cancelAgentTask(conversationId);
      console.debug("[agent-task] cancel API ok", { conversationId });
      toast.success(t("task-cancelled") || "Task cancelled");
    } catch (error) {
      console.debug("[agent-task] cancel API failed (stop already cleared)", {
        conversationId,
        error,
      });
      toast.error(t("error-cancelling-task") || "Error cancelling task");
    }
  };

  const asyncSendMessage = async () => {
    const messageSent = await handleSendMessage(textPrompt);
    if (messageSent) setTextPrompt("");
  };

  useHotkeys("ctrl+alt+w", () => toggleWritingMode(), {
    enableOnFormTags: true,
  });

  const mode =
    composerMode ?? (readOnly ? "readonly" : "agent");
  const { dragging: draggingFiles, fileDropHandlers } = useChatFileDrop(
    mode !== "readonly",
    mode === "human",
  );

  if (mode === "readonly") {
    return (
      <div className="flex flex-col justify-center items-center p-0 w-full max-w-[900px] bg-transparent z-[2] gap-0 mt-4 overflow-visible">
        <div className="w-full rounded-lg px-4 py-3 text-center" style={{ background: "var(--bg-contrast-color)", border: "1px solid var(--hovered-color)" }}>
          <Text size="sm" c="dimmed">{readOnlyMessage ?? t("view-only-mode")}</Text>
        </div>
      </div>
    );
  }

  if (mode === "human") {
    return (
      <div className="flex flex-col justify-center items-center p-0 w-full max-w-[900px] bg-transparent z-[2] gap-0 mt-4 overflow-visible">
        <section className="chat-input-attachments flex gap-2.5 flex-nowrap overflow-x-auto empty:hidden w-full mb-3 px-4 [scrollbar-width:thin] [scrollbar-color:rgba(128,128,128,0.3)_transparent] [&::-webkit-scrollbar]:h-1 [&::-webkit-scrollbar-track]:bg-transparent [&::-webkit-scrollbar-thumb]:bg-[rgba(128,128,128,0.3)] [&::-webkit-scrollbar-thumb]:rounded-full">
          {attachments.map((a, index) => (
            <Thumbnail
              {...a}
              key={index}
              src={a.content}
              index={index}
              showFloatingButtons={true}
              mode={a.mode}
            />
          ))}
        </section>
        <section className="w-full flex flex-col items-center justify-center relative overflow-visible">
          <div
            className="flex min-h-0 w-full flex-col rounded-none md:rounded-2xl overflow-hidden relative"
            style={{
              background: "var(--bg-contrast-color)",
              border: draggingFiles
                ? "1px dashed var(--mantine-color-violet-5)"
                : "1px solid var(--hovered-color)",
            }}
            {...fileDropHandlers}
          >
            {draggingFiles && (
              <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center bg-black/40">
                <Text size="sm" fw={600}>{t("drop-files-here")}</Text>
              </div>
            )}
            <MantineTextarea
              autosize
              minRows={1}
              maxRows={6}
              classNames={{
                input:
                  "!bg-transparent !border-0 !text-base md:!text-sm !font-sans focus:!ring-0 focus:!outline-none !px-3 md:!px-5 !py-2 md:!py-3 !max-h-[calc(100dvh-12rem)] !min-h-0 !resize-none !overflow-x-hidden !overflow-y-auto",
              }}
              styles={{ input: { color: "var(--font-color)" } }}
              placeholder={t("human-takeover-composer-placeholder")}
              value={textPrompt}
              onChange={(e) => setTextPrompt(e.currentTarget.value)}
              onPaste={handlePaste}
              onKeyDown={async (event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  const messageSent = await handleSendMessage(textPrompt);
                  if (messageSent) setTextPrompt("");
                }
              }}
            />
            <div className="flex shrink-0 items-center justify-between px-1 md:px-4 pb-1 pt-1 md:pt-2">
              <div className="flex gap-2">
                <PlusMenu existingFilesOnly={true} />
              </div>
              <ActionIcon
                variant="subtle"
                color="gray"
                size="lg"
                radius="xl"
                onClick={() => void asyncSendMessage()}
                aria-label={t("send-message")}
              >
                <IconSend size={18} />
              </ActionIcon>
            </div>
            <PoweredByMasscer
              className="m-0 text-center text-xs pb-2"
              style={{ color: "var(--font-color)", opacity: 0.45 }}
            />
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="flex flex-col justify-center items-center p-0 w-full max-w-[900px] bg-transparent z-[2] gap-0 mt-4 overflow-visible">
      <section className="chat-input-attachments flex gap-2.5 flex-nowrap overflow-x-auto empty:hidden w-full mb-3 px-4 [scrollbar-width:thin] [scrollbar-color:rgba(128,128,128,0.3)_transparent] [&::-webkit-scrollbar]:h-1 [&::-webkit-scrollbar-track]:bg-transparent [&::-webkit-scrollbar-thumb]:bg-[rgba(128,128,128,0.3)] [&::-webkit-scrollbar-thumb]:rounded-full">
        {(chatState.specifiedUrls || []).map((u) => (
          <div
            key={u.url}
            title={u.url}
            className="width-150 document-attachment bg-contrast rounded padding-small"
            style={{
              display: "flex",
              gap: 8,
              alignItems: "center",
              textDecoration: "none",
              color: "inherit",
            }}
          >
            <a
              href={u.url}
              target="_blank"
              rel="noopener noreferrer"
              style={{
                display: "flex",
                gap: 8,
                alignItems: "center",
                textDecoration: "none",
                color: "inherit",
                flex: 1,
                minWidth: 0,
              }}
            >
              <IconLink size={20} />
              <p className="cut-text-to-line" style={{ flex: 1, minWidth: 0 }}>
                {u.url}
              </p>
            </a>
            <ActionIcon
              variant="subtle"
              color="red"
              size="sm"
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                const next = (chatState.specifiedUrls || []).filter(
                  (x) => x.url !== u.url
                );
                setSpecifiedUrls(next);
              }}
              aria-label={t("delete") || "Delete"}
              title={t("delete") || "Delete"}
            >
              <IconTrash size={16} />
            </ActionIcon>
          </div>
        ))}
        {attachments.map((a, index) => (
          <Thumbnail
            {...a}
            key={index}
            src={a.content}
            index={index}
            showFloatingButtons={true}
            mode={a.mode}
          />
        ))}
      </section>
      <section className="w-full flex flex-col items-center justify-center relative overflow-visible">
        <div
          className="flex min-h-0 w-full flex-col rounded-none md:rounded-2xl overflow-hidden relative"
          style={{
            background: "var(--bg-contrast-color)",
            border: draggingFiles
              ? "1px dashed var(--mantine-color-violet-5)"
              : "1px solid var(--hovered-color)",
          }}
          {...fileDropHandlers}
        >
          {draggingFiles && (
            <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center bg-black/40">
              <Text size="sm" fw={600}>{t("drop-files-here")}</Text>
            </div>
          )}
          <MantineTextarea
            autosize
            minRows={chatState.writtingMode ? 8 : 1}
            classNames={{
              input:
                "!bg-transparent !border-0 !text-base md:!text-sm !font-sans focus:!ring-0 focus:!outline-none !px-3 md:!px-5 !py-2 md:!py-3 !max-h-[calc(100dvh-12rem)] md:!max-h-[calc(100dvh-14rem)] !min-h-0 !resize-none !overflow-x-hidden !overflow-y-auto",
              wrapper: "!bg-transparent !min-h-0",
              root: "!bg-transparent !min-h-0",
            }}
            styles={{
              input: {
                color: "var(--font-color)",
              },
            }}
            value={textPrompt}
            onChange={(e) => setTextPrompt(e.currentTarget.value)}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            placeholder={t("type-your-message")}
            name="chat-input"
            variant="unstyled"
          />
          <div className="flex shrink-0 items-center justify-between px-1 md:px-4 pb-1 pt-1 md:pt-3 relative z-10 min-w-0">
            <div className="flex gap-2 relative z-20 min-w-0 flex-shrink">
              <PlusMenu
                existingFilesOnly={false}
                alwaysAllowUpload={isLockedMasscerChat}
                skipKnowledgeBase={isComplianceChat}
              />
              {!isLockedMasscerChat && <ToolsMenu />}
            </div>
            <div className="flex gap-2 items-center flex-shrink-0">
              {conversationId && (
                <ContextWindowMeter
                  conversationId={conversationId}
                  agentSlugs={chatState.selectedAgents}
                  draft={textPrompt}
                  pendingAttachments={[
                    ...attachments.map((item) => ({
                      name: item.name || "",
                      type: item.type || "attachment",
                    })),
                    ...(chatState.specifiedUrls || []).map((item) => ({
                      name: item.url,
                      type: "website",
                    })),
                  ]}
                  revision={contextRevision}
                />
              )}
              {isTranscribeEnabled && (
                <SpeechHandler onTranscript={handleAudioTranscript} />
              )}
              {isLiveVoiceEnabled &&
                conversationId &&
                composerMode !== "human" &&
                !isLockedMasscerChat && (
                  <LiveVoice
                    conversationId={conversationId}
                    agent={liveVoiceAgent}
                  />
                )}
              {showStopButton ? (
                <ActionIcon
                  onClick={handleCancelAgentTask}
                  variant="subtle"
                  color="red"
                  size="lg"
                  radius="xl"
                  aria-label={t("stop-generating") || "Stop generating"}
                  title={t("stop-generating") || "Stop generating"}
                >
                  <IconSquareRounded size={18} fill="currentColor" />
                </ActionIcon>
              ) : (
                <ActionIcon
                  onClick={asyncSendMessage}
                  variant="subtle"
                  color="gray"
                  size="lg"
                  radius="xl"
                  aria-label={t("send-message")}
                >
                  <IconSend size={18} />
                </ActionIcon>
              )}
            </div>
          </div>
          <PoweredByMasscer
            className="m-0 text-center text-xs pb-2 md:pb-3"
            style={{ color: "var(--font-color)", opacity: 0.45 }}
          />
        </div>
      </section>
    </div>
  );
};

const PlusMenu = ({
  existingFilesOnly = false,
  alwaysAllowUpload = false,
  skipKnowledgeBase = false,
}: {
  existingFilesOnly?: boolean;
  alwaysAllowUpload?: boolean;
  skipKnowledgeBase?: boolean;
}) => {
  const { t } = useTranslation();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const addAttachment = useStore((s) => s.addAttachment);
  const attachments = useStore((s) => s.chatState.attachments);
  const addFilesFlag = useIsFeatureEnabled("add-files-to-chat");
  const isAddFilesEnabled = alwaysAllowUpload || addFilesFlag;
  const trainAgentsFlag = useIsFeatureEnabled("train-agents");
  const webScrapingFlag = useIsFeatureEnabled("web-scraping");
  const isTrainAgentsEnabled = !skipKnowledgeBase && trainAgentsFlag;
  const isWebScrapingEnabled = !skipKnowledgeBase && webScrapingFlag;
  const isDriveImportEnabled =
    useIsFeatureEnabled("can-manage-integrations") === true &&
    isTrainAgentsEnabled === true;

  const [ragConfigOpened, { open: openRagConfig, close: closeRagConfig }] =
    useDisclosure(false);
  const [websiteFetcherOpen, setWebsiteFetcherOpen] = useState(false);
  const [drivePickerOpen, setDrivePickerOpen] = useState(false);

  const hasAttachments = attachments.length > 0;

  const addDocument = (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = event.target.files;
    if (!files) return;
    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      if (isAllowedChatFile(file)) {
        const reader = new FileReader();
        reader.onload = (event) => {
          const target = event.target;
          if (!target) return;
          const dataUrl = target.result;
          if (!dataUrl) return;
          addAttachment({
            content: dataUrl as string,
            file: file,
            type: file.type,
            name: file.name,
            text: "",
          }, existingFilesOnly);
        };
        reader.readAsDataURL(file);
      } else {
        toast.error(t("file-type-not-allowed"));
      }
    }
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const hasAnyPlusOption =
    isAddFilesEnabled ||
    isTrainAgentsEnabled ||
    isWebScrapingEnabled ||
    isDriveImportEnabled;

  return (
    <>
      <input
        ref={fileInputRef}
        type="file"
        multiple
        onChange={addDocument}
        style={{ display: "none" }}
        accept={CHAT_FILE_ACCEPT}
      />

      {hasAnyPlusOption && (
      <Menu shadow="md" width={220} position="top-start" withArrow>
        <Menu.Target>
          <Indicator
            disabled={!hasAttachments}
            processing
            color="violet"
            size={8}
          >
            <ActionIcon variant="subtle" color="gray" size="lg">
              <IconPlus size={20} />
            </ActionIcon>
          </Indicator>
        </Menu.Target>
        <Menu.Dropdown>
          {isAddFilesEnabled && (
            <Menu.Item
              leftSection={<IconFilePlus size={18} />}
              onClick={() => fileInputRef.current?.click()}
            >
              {t("add-files")}
            </Menu.Item>
          )}
          {isTrainAgentsEnabled && (
            <Menu.Item
              leftSection={<IconFileText size={18} />}
              onClick={openRagConfig}
            >
              {t("add-existing-documents")}
            </Menu.Item>
          )}
          {isDriveImportEnabled && (
            <Menu.Item
              leftSection={<IconBrandGoogleDrive size={18} />}
              onClick={() => setDrivePickerOpen(true)}
            >
              {t("drive-import-menu")}
            </Menu.Item>
          )}
          {isWebScrapingEnabled && (
            <Menu.Item
              leftSection={<IconLink size={18} />}
              onClick={() => setWebsiteFetcherOpen(true)}
            >
              {t("fetch-urls") || "Fetch URLs"}
            </Menu.Item>
          )}
        </Menu.Dropdown>
      </Menu>
      )}

      <ExistingFilePicker
        opened={ragConfigOpened}
        onClose={closeRagConfig}
        existingFilesOnly={existingFilesOnly}
      />
      <WebsiteFetcher
        isOpen={websiteFetcherOpen}
        onClose={() => setWebsiteFetcherOpen(false)}
      />
      <DriveFilePicker
        opened={drivePickerOpen}
        onClose={() => setDrivePickerOpen(false)}
      />
    </>
  );
};

const ToolsMenu = () => {
  const { t } = useTranslation();
  const { chatState, toggleWritingMode } = useStore((state) => ({
    chatState: state.chatState,
    toggleWritingMode: state.toggleWrittingMode,
  }));

  const [settingsOpened, { open: openSettings, close: closeSettings }] =
    useDisclosure(false);
  const [toolsOpened, { open: openTools, close: closeTools }] =
    useDisclosure(false);

  const hasActiveTools =
    Object.values(chatState.toolsByAgent).some((names) => names.length > 0) ||
    (chatState.specifiedUrls?.length ?? 0) > 0 ||
    chatState.writtingMode;

  return (
    <>
      <Menu shadow="md" width={220} position="top-start" withArrow>
        <Menu.Target>
          <Indicator
            disabled={!hasActiveTools}
            processing
            color="violet"
            size={8}
          >
            <ActionIcon variant="subtle" color="gray" size="lg">
              <IconSettings size={20} />
            </ActionIcon>
          </Indicator>
        </Menu.Target>
        <Menu.Dropdown>
          <Menu.Item
            leftSection={<IconAdjustments size={18} />}
            onClick={openTools}
          >
            {t("select-tools") || "Select tools"}
          </Menu.Item>
          <Menu.Item
            leftSection={<IconPencil size={18} />}
            rightSection={
              <Switch
                checked={chatState.writtingMode}
                onChange={() => toggleWritingMode()}
                color="violet"
                size="xs"
                styles={{ track: { cursor: "pointer" } }}
              />
            }
            onClick={() => toggleWritingMode()}
          >
            {t("turn-on-off-writing-mode") || "Writing mode"}
          </Menu.Item>
          <Menu.Item
            leftSection={<IconSettings size={18} />}
            onClick={openSettings}
          >
            {t("conversation-settings") || "Settings"}
          </Menu.Item>
        </Menu.Dropdown>
      </Menu>

      <SelectToolsModal opened={toolsOpened} onClose={closeTools} />

      <ConversationConfigModal
        opened={settingsOpened}
        onClose={closeSettings}
      />
    </>
  );
};

const SelectToolsModal = ({
  opened,
  onClose,
}: {
  opened: boolean;
  onClose: () => void;
}) => {
  const { t } = useTranslation();
  const { chatState, agents, setAgentToolNames } = useStore((state) => ({
    chatState: state.chatState,
    agents: state.agents,
    setAgentToolNames: state.setAgentToolNames,
  }));
  const savingRef = useRef<Record<string, string[]>>({});

  const selectedAgents = agentsInChatSelectionOrder(
    agents,
    chatState.selectedAgents
  );

  const handleChange = async (slug: string, names: string[]) => {
    const previous =
      chatState.toolsByAgent[slug] ??
      agents.find((a) => a.slug === slug)?.pre_approved_tools ??
      [];
    setAgentToolNames(slug, names);
    savingRef.current[slug] = previous;
    try {
      const saved = await updateAgent(slug, { pre_approved_tools: names });
      const savedTools = Array.isArray(saved?.pre_approved_tools)
        ? saved.pre_approved_tools
        : names;
      setAgentToolNames(slug, savedTools);
    } catch (e) {
      console.error(e);
      setAgentToolNames(slug, savingRef.current[slug] ?? previous);
      toast.error(t("agent-tools-save-error") || "Could not save agent tools");
    }
  };

  return (
    <ToolsSelectorModal
      opened={opened}
      onClose={onClose}
      title={t("select-tools") || "Select tools"}
      description={t("chat-tools-desc")}
      agents={selectedAgents.map((a) => ({ slug: a.slug, name: a.name }))}
      valueByAgent={chatState.toolsByAgent}
      onChange={handleChange}
      emptyMessage={t("select-at-least-one-agent-to-chat")}
    />
  );
};

export const FileLoader = () => {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const { t } = useTranslation();
  const addAttachment = useStore((s) => s.addAttachment);

  const addDocument = (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = event.target.files;
    if (!files) return;
    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      if (isAllowedChatFile(file)) {
        const reader = new FileReader();
        reader.onload = (event) => {
          const target = event.target;
          if (!target) return;
          const dataUrl = target.result;
          if (!dataUrl) return;
          addAttachment({
            content: dataUrl as string,
            file: file,
            type: file.type,
            name: file.name,
            text: "",
          });
        };
        reader.readAsDataURL(file);
      } else {
        toast.error(t("file-type-not-allowed"));
      }
    }
  };

  return (
    <>
      <input
        ref={fileInputRef}
        type="file"
        multiple
        onChange={addDocument}
        style={{ display: "none" }}
        id="fileInput"
        accept={CHAT_FILE_ACCEPT}
      />
      <label htmlFor="fileInput">
        <Button
          component="span"
          onClick={() => fileInputRef.current?.click()}
          leftSection={<IconFilePlus size={18} />}
          variant="light"
          fullWidth
        >
          {t("add-files")}
        </Button>
      </label>
    </>
  );
};

const ConversationConfigModal = ({
  opened,
  onClose,
}: {
  opened: boolean;
  onClose: () => void;
}) => {
  const { userPreferences, setPreferences, chatState, updateChatState } =
    useStore((s) => ({
      userPreferences: s.userPreferences,
      setPreferences: s.setPreferences,
      chatState: s.chatState,
      updateChatState: s.updateChatState,
    }));
  const { t } = useTranslation();
  const isMultiAgentEnabled = useIsFeatureEnabled("multi-agent-chat");
  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={<Title order={4}>{t("conversation-settings")}</Title>}
      size="lg"
      centered
      overlayProps={{ backgroundOpacity: 0.55, blur: 3 }}
    >
      <Stack gap="md">
        <div>
          <Text fw={500} mb={4}>
            {t("max-memory-messages")}
          </Text>
          <Text size="sm" c="dimmed" mb="xs">
            {t("max-memory-messages-description")}
          </Text>
          <NumberInput
            value={userPreferences.max_memory_messages}
            onChange={(val) =>
              setPreferences({
                max_memory_messages: typeof val === "number" ? val : 0,
              })
            }
            min={0}
          />
        </div>

        <Divider />

        <Group justify="space-between">
          <div>
            <Text fw={500}>{t("auto-scroll")}</Text>
            <Text size="sm" c="dimmed">
              {t("auto-scroll-description")}
            </Text>
          </div>
          <Switch
            checked={userPreferences.autoscroll}
            onChange={(e) =>
              setPreferences({ autoscroll: e.currentTarget.checked })
            }
            color="violet"
          />
        </Group>

        {isMultiAgentEnabled && (
          <>
            <Divider />

            <Group justify="space-between">
              <div>
                <Text fw={500}>{t("multiagentic-modality")}</Text>
                <Text size="sm" c="dimmed">
                  {userPreferences.multiagentic_modality === "isolated"
                    ? t("isolated-modality-description")
                    : t("grupal-modality-description")}
                </Text>
              </div>
              <Group gap="xs">
                <IconUsers
                  size={18}
                  opacity={
                    userPreferences.multiagentic_modality !== "isolated" ? 1 : 0.3
                  }
                />
                <Switch
                  checked={userPreferences.multiagentic_modality === "isolated"}
                  onChange={(e) => {
                    setPreferences({
                      multiagentic_modality: e.currentTarget.checked
                        ? "isolated"
                        : "grupal",
                    });
                  }}
                  color="violet"
                />
                <IconTree
                  size={18}
                  opacity={
                    userPreferences.multiagentic_modality === "isolated" ? 1 : 0.3
                  }
                />
              </Group>
            </Group>
          </>
        )}
      </Stack>
    </Modal>
  );
};
