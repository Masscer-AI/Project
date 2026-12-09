import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, memo } from "react";
import MarkdownRenderer from "../MarkdownRenderer/MarkdownRenderer";
import {
  TAttachment,
  TAgentSession,
  TAgentSessionExecutionLog,
  TAgentSessionToolCall,
  TAgentTaskEvent,
  TSource,
  TVersion,
} from "../../types";
import { API_URL } from "../../modules/constants";
import { Thumbnail } from "../Thumbnail/Thumbnail";
import toast from "react-hot-toast";
import {
  deleteMessage,
  updateMessage,
  getAgentSessionsForMessage,
  getAgentSessionExecutionLogForMessage,
} from "../../modules/apiCalls";
import { useTranslation } from "react-i18next";
import { useStore } from "../../modules/store";
import { useIsFeatureEnabled } from "../../hooks/useFeatureFlag";
import { Reactions } from "../Reactions/Reactions";
import { CompletionDetailModal } from "../Completion/CompletionDetailModal";
import { CompletionRefsBar } from "../Completion/CompletionRefsBar";
import { useLocalizedToolName } from "../../utils/localizedToolName";
import {
  ExecutionLogPayload,
  hasExecutionLogPayload,
} from "./ExecutionLogPayload";

import "./Message.css";

import {
  ActionIcon,
  Tooltip,
  Badge,
  Divider,
  HoverCard,
  Menu,
  Modal,
  Button,
  Text,
  Title,
  Stack,
  Group,
  Loader as MantineLoader,
  ScrollArea,
  Table,
  Popover,
  ThemeIcon,
  UnstyledButton,
  Collapse,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconCopy,
  IconCheck,
  IconDotsVertical,
  IconPencil,
  IconTrash,
  IconFileText,
  IconSearch,
  IconChevronDown,
  IconChevronRight,
  IconPlayerPlay,
  IconBrain,
  IconTool,
  IconCircleCheck,
  IconAlertTriangle,
  IconSparkles,
  IconClock,
  type Icon,
} from "@tabler/icons-react";
import type { TMessageMetadata } from "../../types/chatTypes";

type TReaction = {
  id: number;
  template: number;
};

function formatMessageTimestamp(
  createdAt?: string,
  formatted?: string
): string | null {
  if (createdAt) {
    const date = new Date(createdAt);
    if (!Number.isNaN(date.getTime())) {
      return date.toLocaleString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    }
  }
  return formatted || null;
}

interface Link {
  url: string;
  text: string;
}

interface MessageProps {
  id?: number;
  type: string;
  text: string;
  index: number;
  versions?: TVersion[];
  attachments?: TAttachment[];
  metadata?: TMessageMetadata;
  created_at?: string;
  created_at_formatted?: string;
  readOnly?: boolean;

  onImageGenerated: (
    imageContentB64: string,
    imageName: string,
    message_id: number
  ) => void;
  onMessageEdit: (index: number, text: string, versions?: TVersion[]) => void;
  reactions?: TReaction[];
  onMessageDeleted: (index: number) => void;
  numberMessages: number;
}

export const Message = memo(
  ({
    type,
    index,
    id,
    text,
    versions,
    reactions,
    attachments,
    metadata,
    created_at,
    created_at_formatted,
    onImageGenerated,
    onMessageEdit,
    onMessageDeleted,
    readOnly = false,
  }: MessageProps) => {
    const isScheduledUserMessage =
      type === "user" && metadata?.source === "scheduled_task";
    const [isEditing, setIsEditing] = useState(false);
    const [innerText, setInnerText] = useState(text);
    const textareaValueRef = useRef<string | null>(null);
    const [currentVersion, setCurrentVersion] = useState(0);
    const [innerReactions, setInnerReactions] = useState(
      reactions || ([] as TReaction[])
    );
    const [messageState, setMessageState] = useState({
      confirmDeleteOpened: false,
      executionLogOpened: false,
    });
    const [agentSessions, setAgentSessions] = useState<TAgentSession[] | null>(null);
    const [executionLog, setExecutionLog] = useState<TAgentSessionExecutionLog[] | null>(null);
    const [executionLogLoading, setExecutionLogLoading] = useState(false);
    const [executionLogError, setExecutionLogError] = useState<string | null>(null);

    const [completionModal, setCompletionModal] = useState<{
      id: string;
      content?: string;
      approved?: boolean;
    } | null>(null);

    const { t } = useTranslation();
    const canEditConversationData =
      useIsFeatureEnabled("can-edit-conversation-data") === true;

    const { reactionTemplates, agentTaskStatus, agentTaskEvents, agentTaskConversationId, conversationId } = useStore(
      (s) => ({
        reactionTemplates: s.reactionTemplates,
        agentTaskStatus: s.agentTaskStatus,
        agentTaskEvents: s.agentTaskEvents,
        agentTaskConversationId: s.agentTaskConversationId,
        conversationId: s.conversation?.id,
      })
    );
    const liveAgentTaskStatus =
      agentTaskStatus &&
      agentTaskConversationId &&
      agentTaskConversationId === conversationId
        ? agentTaskStatus
        : null;
    const liveAgentTaskEvents =
      !agentTaskConversationId || agentTaskConversationId === conversationId
        ? agentTaskEvents
        : [];
    const canShowExecutionLog =
      Boolean(id) && type === "assistant" && Boolean(versions?.length);

    const rawDisplayMarkdownText = versions?.[currentVersion]?.text || innerText;
    const displayMarkdownText = isScheduledUserMessage
      ? t("scheduled-task-executing", {
          title:
            metadata?.scheduled_task_title?.trim() ||
            t("scheduled-task-untitled"),
        })
      : rawDisplayMarkdownText;
    const currentSources = versions?.[currentVersion]?.sources;
    const nonCompletionSources = useMemo(
      () =>
        (currentSources || []).filter(
          (s) => (s.model_name || "").toLowerCase() !== "completion"
        ),
      [currentSources]
    );

    const openCompletionModal = (
      id: string,
      fallback?: { content?: string; approved?: boolean }
    ) => {
      setCompletionModal({ id, ...fallback });
    };

    const copyToClipboard = () => {
      const textToCopy = versions?.[currentVersion]?.text || innerText;
      navigator.clipboard.writeText(textToCopy).then(
        () => {
          toast.success(t("message-copied"));
        },
        (err) => {
          console.error("Error al copiar al portapapeles: ", err);
        }
      );
    };

    useEffect(() => {
      if (!id || !versions?.length || type !== "assistant") return;

      getAgentSessionsForMessage(id)
        .then((sessions) => setAgentSessions(sessions))
        .catch(() => setAgentSessions(null));
    }, [id, versions?.length, type]);

    useEffect(() => {
      const anchors = document.querySelectorAll(`.message-${index} a`);

      const extractedLinks: Link[] = [];

      anchors.forEach((anchor) => {
        const href = anchor.getAttribute("href");
        if (!href) return;
        const isSource = href.includes("#");
        if (isSource) {
          anchor.removeAttribute("target");
        } else {
          anchor.setAttribute("target", "_blank");
        }
        const currentHrefs = extractedLinks.map((l) => l.url);
        if (!currentHrefs.includes(href)) {
          extractedLinks.push({ url: href, text: anchor.textContent || "" });
        }
      });
      setInnerText(text);
    }, [text]);

    const toggleEditMode = () => {
      setIsEditing(!isEditing);
    };

    const handleReaction = (action: "add" | "remove", templateId: number) => {
      if (action === "add") {
        setInnerReactions([
          ...innerReactions,
          { id: templateId, template: templateId },
        ]);
      } else {
        setInnerReactions(
          innerReactions.filter((r) => r.template !== templateId)
        );
      }
    };

    const handleDelete = async () => {
      if (!id) return;
      try {
        await deleteMessage(id);
        onMessageDeleted(index);
      } catch (error) {
        console.error("Error deleting message:", error);
        toast.error(t("error-deleting-message"));
      }
      setMessageState((prev) => ({ ...prev, confirmDeleteOpened: false }));
    };

    const handleOpenExecutionLog = async () => {
      if (!id || !canShowExecutionLog) return;

      if (executionLog) {
        setMessageState((prev) => ({ ...prev, executionLogOpened: true }));
        return;
      }

      setExecutionLogLoading(true);
      setExecutionLogError(null);

      try {
        const response = await getAgentSessionExecutionLogForMessage(id);
        setExecutionLog(response.sessions);
      } catch (error) {
        console.error("Error loading execution log:", error);
        setExecutionLogError(t("execution-log-load-error"));
      } finally {
        setExecutionLogLoading(false);
        setMessageState((prev) => ({ ...prev, executionLogOpened: true }));
      }
    };

    const finishEditing = () => {
      const newValue = textareaValueRef.current;

      if (!newValue) {
        toggleEditMode();
        return;
      }

      setInnerText(newValue);

      if (id && type === "assistant" && versions && newValue) {
        const newVersions = versions.map((v, vIdx) => {
          if (currentVersion === vIdx) {
            return { ...v, text: newValue };
          }
          return v;
        });

        updateMessage(id, {
          text: newValue,
          type: type,
          versions: newVersions,
        });
        onMessageEdit(index, newValue, newVersions);
      }
      if (id && type === "user" && newValue) {
        const trimmedNew = newValue.trim();
        const trimmedOriginal = text.trim();
        if (trimmedNew === trimmedOriginal) {
          setIsEditing(false);
          return;
        }
        updateMessage(id, {
          text: newValue,
          type: type,
        });
        onMessageEdit(index, newValue);
      }

      setIsEditing(false);
    };

    const messageTimestamp = formatMessageTimestamp(
      created_at,
      created_at_formatted
    );

    return (
      <div
        className={`message ${type === "user" ? "user" : "assistant"}${
          isEditing && !readOnly ? " message--editing" : ""
        }`}
      >
        {isEditing && !readOnly ? (
          <MessageEditor
            textareaValueRef={textareaValueRef}
            text={versions?.[currentVersion]?.text || innerText}
            messageId={id}
            onImageGenerated={onImageGenerated}
          />
        ) : (
          <div>
            {isScheduledUserMessage && (
              <Group justify="flex-end" mb={6}>
                <Tooltip
                  label={
                    metadata?.scheduled_task_title
                      ? `${t("scheduled-task-message-tooltip")} — ${metadata.scheduled_task_title}`
                      : t("scheduled-task-message-tooltip")
                  }
                >
                  <Badge
                    variant="light"
                    color="gray"
                    size="sm"
                    leftSection={<IconClock size={12} />}
                  >
                    {metadata?.scheduled_task_title
                      ? metadata.scheduled_task_title.length > 40
                        ? `${metadata.scheduled_task_title.slice(0, 39)}…`
                        : metadata.scheduled_task_title
                      : t("scheduled-task-badge")}
                  </Badge>
                </Tooltip>
              </Group>
            )}
            <MarkdownRenderer
              markdown={displayMarkdownText}
              extraClass={`message-text ${type === "user" ? "user" : "assistant"}`}
              attachments={attachments}
              onCompletionLinkClick={(id) => openCompletionModal(id)}
            />
          </div>
        )}

        {!id && type === "assistant" && !!liveAgentTaskStatus && (
          <LiveAgentSteps
            status={liveAgentTaskStatus}
            events={liveAgentTaskEvents}
          />
        )}

        <section
          className={`message__attachments ${type === "user" ? "user" : ""}`}
        >
          {(attachments || [])
            .filter((attachment) => (attachment.type || "").toLowerCase() !== "completion")
            .map((attachment, aIdx) => {
              const src =
                attachment.content?.startsWith("data:") ||
                attachment.content?.startsWith("http")
                  ? attachment.content
                  : `${API_URL}${attachment.content?.startsWith("/") ? "" : "/"}${attachment.content || ""}`;
              return (
                <Thumbnail
                  {...attachment}
                  index={aIdx}
                  src={src}
                  key={aIdx}
                />
              );
            })}
          {type === "assistant" && (
            <CompletionRefsBar
              attachments={attachments}
              sources={currentSources}
              onOpenCompletion={openCompletionModal}
            />
          )}

          {nonCompletionSources.length > 0 && (
            <Group gap="xs" mt="xs" wrap="wrap">
              {nonCompletionSources.map((s, sIdx) => (
                <Source key={sIdx} source={s} />
              ))}
            </Group>
          )}

          {versions?.[currentVersion]?.web_search_results &&
            versions?.[currentVersion]?.web_search_results.map(
              (result, rIdx) => {
                if (!result) return null;
                return (
                  <WebSearchResultInspector key={rIdx} result={result} />
                );
              }
            )}
        </section>

        {messageTimestamp && (
          <Text className="message-time" size="xs" c="dimmed">
            {messageTimestamp}
          </Text>
        )}

        {}
        <div className="message-buttons">
          <Tooltip label={t("copy-to-clipboard")} withArrow>
            <ActionIcon
              variant="subtle"
              color="gray"
              size="sm"
              onClick={copyToClipboard}
            >
              <IconCopy size={18} />
            </ActionIcon>
          </Tooltip>

          {id && !readOnly && (
            <>
              {isEditing && (
                <Tooltip label={t("finish")} withArrow>
                  <ActionIcon
                    variant="filled"
                    color="violet"
                    size="sm"
                    onClick={finishEditing}
                  >
                    <IconCheck size={18} />
                  </ActionIcon>
                </Tooltip>
              )}

              <Reactions
                direction={type === "user" ? "right" : "left"}
                onReaction={handleReaction}
                messageId={id.toString()}
                currentReactions={
                  innerReactions?.map((r) => r.template) || []
                }
              />
            </>
          )}

          {}
          {id && innerReactions && innerReactions.length > 0 && (
            <Group gap={4} align="center">
              {innerReactions.map((r) => {
                const rt = reactionTemplates.find((rt) => rt.id === r.template);
                return rt ? (
                  <span key={`${r.id}-${r.template}`}>{rt.emoji}</span>
                ) : null;
              })}
            </Group>
          )}

          {}
          {versions && (
            <Group gap={4} align="center">
              {versions.map((v, vIdx) => (
                <HoverCard key={vIdx} width={240} shadow="md" withArrow>
                  <HoverCard.Target>
                    <Badge
                      variant={currentVersion === vIdx ? "filled" : "default"}
                      style={{ cursor: "pointer" }}
                      size="sm"
                      onClick={() => {
                        setCurrentVersion(vIdx);
                      }}
                    >
                      {vIdx + 1}
                    </Badge>
                  </HoverCard.Target>
                  <HoverCard.Dropdown>
                    <Stack gap="xs">
                      {v.agent_name && (
                        <>
                          <Text size="sm" fw={600} ta="center">
                            {v.agent_name}
                          </Text>
                          <Divider />
                        </>
                      )}
                      {agentSessions?.[vIdx] && (
                        <>
                          <Text size="xs">
                            <Text span c="dimmed">{t("iterations")}:</Text>{" "}
                            <strong>{agentSessions[vIdx].iterations}</strong>
                          </Text>
                          {agentSessions[vIdx].tool_calls_count > 0 && (
                            <Text size="xs">
                              <Text span c="dimmed">{t("tool-calls")}:</Text>{" "}
                              <strong>{agentSessions[vIdx].tool_calls_count}</strong>
                            </Text>
                          )}
                          {agentSessions[vIdx].total_duration != null && (
                            <Text size="xs">
                              <Text span c="dimmed">{t("duration")}:</Text>{" "}
                              <strong>{agentSessions[vIdx].total_duration!.toFixed(1)}s</strong>
                            </Text>
                          )}
                          {agentSessions[vIdx].model_slug && (
                            <Text size="xs">
                              <Text span c="dimmed">{t("model")}:</Text>{" "}
                              <strong>{agentSessions[vIdx].model_slug}</strong>
                            </Text>
                          )}
                        </>
                      )}
                      {v.usage && (
                        <>
                          <Text size="xs">
                            <Text span c="dimmed">Prompt:</Text>{" "}
                            <strong>{v.usage.prompt_tokens}</strong>
                          </Text>
                          <Text size="xs">
                            <Text span c="dimmed">Completion:</Text>{" "}
                            <strong>{v.usage.completion_tokens}</strong>
                          </Text>
                          <Text size="xs">
                            <Text span c="dimmed">Total:</Text>{" "}
                            <strong>{v.usage.total_tokens}</strong>
                          </Text>
                          {v.usage.model_slug && !agentSessions?.[vIdx]?.model_slug && (
                            <Text size="xs">
                              <Text span c="dimmed">{t("model")}:</Text>{" "}
                              <strong>{v.usage.model_slug}</strong>
                            </Text>
                          )}
                        </>
                      )}
                      {(created_at_formatted || created_at) && (
                        <Text size="xs">
                          <Text span c="dimmed">{t("created-at")}:</Text>{" "}
                          <strong>
                            {created_at_formatted ||
                              new Date(created_at!).toLocaleString()}
                          </strong>
                        </Text>
                      )}
                    </Stack>
                  </HoverCard.Dropdown>
                </HoverCard>
              ))}
            </Group>
          )}

          {canShowExecutionLog && (
            <Tooltip label={t("execution-log-title")} withArrow>
              <Button
                variant="subtle"
                color="gray"
                size="xs"
                leftSection={
                  executionLogLoading ? (
                    <MantineLoader size={14} color="gray" />
                  ) : (
                    <IconFileText size={16} />
                  )
                }
                onClick={handleOpenExecutionLog}
                disabled={executionLogLoading}
              >
                {t("execution-log-title")}
              </Button>
            </Tooltip>
          )}

          {}
          {id && !readOnly && canEditConversationData && (
            <Menu shadow="md" withArrow position="top-end">
              <Menu.Target>
                <ActionIcon variant="subtle" color="gray" size="sm">
                  <IconDotsVertical size={18} />
                </ActionIcon>
              </Menu.Target>
              <Menu.Dropdown>
                <Menu.Item
                  leftSection={
                    isEditing ? (
                      <IconCheck size={16} />
                    ) : (
                      <IconPencil size={16} />
                    )
                  }
                  onClick={toggleEditMode}
                >
                  {isEditing ? t("finish") : t("edit")}
                </Menu.Item>
                <Menu.Divider />
                <Menu.Item
                  color="red"
                  leftSection={<IconTrash size={16} />}
                  onClick={() =>
                    setMessageState((prev) => ({
                      ...prev,
                      confirmDeleteOpened: true,
                    }))
                  }
                >
                  {t("delete")}
                </Menu.Item>
              </Menu.Dropdown>
            </Menu>
          )}
        </div>

        {}
        {canEditConversationData && (
        <Modal
          opened={messageState.confirmDeleteOpened}
          onClose={() =>
            setMessageState((prev) => ({
              ...prev,
              confirmDeleteOpened: false,
            }))
          }
          title={t("delete-message")}
          centered
          size="sm"
        >
          <Stack gap="md">
            <Text size="sm">{t("im-sure")}?</Text>
            <Group justify="flex-end" gap="sm">
              <Button
                variant="default"
                size="sm"
                onClick={() =>
                  setMessageState((prev) => ({
                    ...prev,
                    confirmDeleteOpened: false,
                  }))
                }
              >
                {t("cancel")}
              </Button>
              <Button
                color="red"
                size="sm"
                leftSection={<IconTrash size={16} />}
                onClick={handleDelete}
              >
                {t("delete")}
              </Button>
            </Group>
          </Stack>
        </Modal>
        )}

        <CompletionDetailModal
          completionId={completionModal?.id ?? null}
          opened={completionModal != null}
          onClose={() => setCompletionModal(null)}
          fallbackContent={completionModal?.content}
          fallbackApproved={completionModal?.approved}
        />

        <ExecutionLogModal
          opened={messageState.executionLogOpened}
          onClose={() =>
            setMessageState((prev) => ({
              ...prev,
              executionLogOpened: false,
            }))
          }
          sessions={executionLog}
          loading={executionLogLoading}
          error={executionLogError}
          currentVersion={currentVersion}
          versions={versions}
        />
      </div>
    );
  }
);

const AGENT_EVENT_META: Record<string, { icon: Icon; color: string }> = {
  loop_start: { icon: IconPlayerPlay, color: "gray" },
  iteration_start: { icon: IconBrain, color: "violet" },
  tool_call_start: { icon: IconTool, color: "blue" },
  tool_call_end: { icon: IconCircleCheck, color: "teal" },
  response: { icon: IconSparkles, color: "violet" },
  agent_version_ready: { icon: IconSparkles, color: "gray" },
  agent_complete: { icon: IconCircleCheck, color: "teal" },
  error: { icon: IconAlertTriangle, color: "red" },
};

const useAgentEventLabel = () => {
  const { t } = useTranslation();
  const localizeTool = useLocalizedToolName();
  return (event: TAgentTaskEvent): string => {
    const toolName = localizeTool(event.tool_name);
    switch (event.type) {
      case "loop_start":
        return t("agent-step-started");
      case "iteration_start":
        return event.iteration != null
          ? t("agent-step-thinking", { iteration: event.iteration })
          : t("agent-step-thinking-simple");
      case "tool_call_start":
        return t("agent-running-tool", { toolName });
      case "tool_call_end":
        return event.duration != null
          ? `${t("agent-tool-completed", { toolName })} (${event.duration.toFixed(1)}s)`
          : t("agent-tool-completed", { toolName });
      case "response":
        return t("agent-step-generating");
      case "agent_version_ready":
        return t("agent-step-version-ready");
      case "agent_complete":
        return t("agent-step-complete");
      case "error":
        return t("agent-step-error");
      default:
        return event.type;
    }
  };
};

const AgentEventRow = ({ event }: { event: TAgentTaskEvent }) => {
  const labelFor = useAgentEventLabel();
  const meta = AGENT_EVENT_META[event.type] || {
    icon: IconSparkles,
    color: "gray",
  };
  const Icon = meta.icon;
  const isError = Boolean(event.error);
  return (
    <Group gap="xs" wrap="nowrap" align="center">
      <ThemeIcon
        size={20}
        radius="xl"
        variant="light"
        color={isError ? "red" : meta.color}
      >
        <Icon size={12} />
      </ThemeIcon>
      <Text size="xs" c={isError ? "red" : undefined} style={{ lineHeight: 1.3 }}>
        {labelFor(event)}
        {isError ? ` — ${event.error}` : ""}
      </Text>
    </Group>
  );
};

const AgentEventTimeline = ({ events }: { events: TAgentTaskEvent[] }) => {
  const { t } = useTranslation();

  if (!events || events.length === 0) {
    return (
      <Text size="xs" c="dimmed">
        {t("agent-no-steps")}
      </Text>
    );
  }

  return (
    <Stack gap={6}>
      {events.map((event, idx) => (
        <AgentEventRow key={`${event.type}-${idx}-${event.ts ?? ""}`} event={event} />
      ))}
    </Stack>
  );
};

type ExecutionLogRow =
  | { kind: "event"; key: string; event: TAgentTaskEvent }
  | {
      kind: "tool";
      key: string;
      start?: TAgentTaskEvent;
      end?: TAgentTaskEvent;
      toolCall?: TAgentSessionToolCall;
    };

const pairExecutionLogRows = (
  events: TAgentTaskEvent[] | null | undefined,
  toolCalls: TAgentSessionToolCall[] | null | undefined,
): ExecutionLogRow[] => {
  const unused = [...(toolCalls ?? [])];
  const takeToolCall = (toolName?: string | null) => {
    if (unused.length === 0) return undefined;
    if (toolName) {
      const matchAt = unused.findIndex((call) => call.tool_name === toolName);
      if (matchAt >= 0) return unused.splice(matchAt, 1)[0];
    }
    return unused.shift();
  };

  const rows: ExecutionLogRow[] = [];
  const list = events ?? [];
  for (let i = 0; i < list.length; i++) {
    const event = list[i];
    if (event.type !== "tool_call_start" && event.type !== "tool_call_end") {
      rows.push({
        kind: "event",
        key: `event-${i}-${event.type}-${event.ts ?? ""}`,
        event,
      });
      continue;
    }

    if (event.type === "tool_call_start") {
      const next = list[i + 1];
      const paired =
        next?.type === "tool_call_end" &&
        (!event.tool_name || !next.tool_name || next.tool_name === event.tool_name);
      const end = paired ? next : undefined;
      if (paired) i += 1;
      const toolName = end?.tool_name || event.tool_name;
      rows.push({
        kind: "tool",
        key: `tool-${i}-${event.ts ?? toolName ?? ""}`,
        start: event,
        end,
        toolCall: takeToolCall(toolName),
      });
      continue;
    }

    rows.push({
      kind: "tool",
      key: `tool-end-${i}-${event.ts ?? ""}`,
      end: event,
      toolCall: takeToolCall(event.tool_name),
    });
  }

  unused.forEach((toolCall, index) => {
    rows.push({
      kind: "tool",
      key: `tool-extra-${toolCall.call_id}-${index}`,
      toolCall,
    });
  });

  return rows;
};

const formatToolDuration = (duration?: number | null) =>
  duration != null && Number.isFinite(duration) ? ` (${duration.toFixed(1)}s)` : "";

const LiveAgentSteps = ({
  status,
  events,
}: {
  status: string | null;
  events: TAgentTaskEvent[];
}) => {
  const { t } = useTranslation();
  const hasEvents = events && events.length > 0;

  return (
    <Group gap="xs" mt="xs" align="center">
      <MantineLoader size="sm" color="violet" />
      <Text size="sm" c="dimmed">
        {status || t("thinking...")}
      </Text>
      {hasEvents && (
        <Popover width={320} position="top-start" withArrow shadow="md">
          <Popover.Target>
            <UnstyledButton>
              <Group gap={4} align="center">
                <Badge
                  size="sm"
                  variant="light"
                  color="violet"
                  rightSection={<IconChevronDown size={12} />}
                  style={{ cursor: "pointer" }}
                >
                  {t("agent-steps")} ({events.length})
                </Badge>
              </Group>
            </UnstyledButton>
          </Popover.Target>
          <Popover.Dropdown>
            <ScrollArea.Autosize mah={280}>
              <AgentEventTimeline events={events} />
            </ScrollArea.Autosize>
          </Popover.Dropdown>
        </Popover>
      )}
    </Group>
  );
};

const ExecutionLogToolStep = ({
  start,
  end,
  toolCall,
}: {
  start?: TAgentTaskEvent;
  end?: TAgentTaskEvent;
  toolCall?: TAgentSessionToolCall;
}) => {
  const { t } = useTranslation();
  const localizeTool = useLocalizedToolName();
  const [opened, { toggle }] = useDisclosure(false);
  const toolSlug = toolCall?.tool_name || end?.tool_name || start?.tool_name;
  const toolName = localizeTool(toolSlug);
  const duration = end?.duration ?? start?.duration;
  const error = toolCall?.error || end?.error || start?.error || null;
  const finished = Boolean(end) || (!start && Boolean(toolCall));
  const label = finished
    ? `${t("agent-tool-completed", { toolName })}${formatToolDuration(duration)}`
    : t("agent-running-tool", { toolName });
  const hasInput = hasExecutionLogPayload(toolCall?.arguments);
  const hasResult = hasExecutionLogPayload(toolCall?.result);
  const expandable = hasInput || hasResult;
  const meta = error
    ? AGENT_EVENT_META.error
    : finished
      ? AGENT_EVENT_META.tool_call_end
      : AGENT_EVENT_META.tool_call_start;
  const StepIcon = meta.icon;

  const summary = (
    <Group gap="xs" wrap="nowrap" align="center">
      <ThemeIcon
        size={20}
        radius="xl"
        variant="light"
        color={error ? "red" : meta.color}
      >
        <StepIcon size={12} />
      </ThemeIcon>
      <Text
        size="xs"
        c={error ? "red" : undefined}
        style={{ lineHeight: 1.3, flex: 1, minWidth: 0 }}
      >
        {label}
        {error ? ` — ${error}` : ""}
      </Text>
      {expandable && (
        <IconChevronRight
          size={14}
          style={{
            flexShrink: 0,
            transform: opened ? "rotate(90deg)" : undefined,
            transition: "transform 150ms ease",
          }}
        />
      )}
    </Group>
  );

  if (!expandable) {
    return summary;
  }

  return (
    <Stack gap={6}>
      <UnstyledButton
        onClick={toggle}
        aria-expanded={opened}
        style={{ width: "100%", cursor: "pointer" }}
      >
        {summary}
      </UnstyledButton>
      <Collapse in={opened}>
        <Stack gap="xs" ml={28}>
          {toolCall?.iteration != null && (
            <Text size="xs" c="dimmed">
              {t("execution-log-iteration", { iteration: toolCall.iteration })}
            </Text>
          )}
          {opened && hasInput && (
            <ExecutionLogPayload
              label={t("execution-log-input")}
              kind="input"
              toolName={toolSlug}
              value={toolCall?.arguments}
            />
          )}
          {opened && hasResult && (
            <ExecutionLogPayload
              label={t("execution-log-result")}
              kind="result"
              toolName={toolSlug}
              value={toolCall?.result}
            />
          )}
        </Stack>
      </Collapse>
    </Stack>
  );
};

const ExecutionLogSessionTrace = ({
  events,
  toolCalls,
}: {
  events: TAgentTaskEvent[] | null | undefined;
  toolCalls: TAgentSessionToolCall[] | null | undefined;
}) => {
  const { t } = useTranslation();
  const rows = pairExecutionLogRows(events, toolCalls);

  if (rows.length === 0) {
    return (
      <Text size="sm" c="dimmed">
        {t("execution-log-no-tools")}
      </Text>
    );
  }

  return (
    <details open>
      <summary style={{ cursor: "pointer", fontWeight: 500 }}>
        <Text span size="sm">
          {t("agent-steps")} ({rows.length})
        </Text>
      </summary>
      <Stack gap={6} mt="sm">
        {rows.map((row) =>
          row.kind === "event" ? (
            <AgentEventRow key={row.key} event={row.event} />
          ) : (
            <ExecutionLogToolStep
              key={row.key}
              start={row.start}
              end={row.end}
              toolCall={row.toolCall}
            />
          ),
        )}
      </Stack>
    </details>
  );
};

const ExecutionLogAnonymization = ({
  log,
}: {
  log: NonNullable<TAgentSessionExecutionLog["anonymization"]>;
}) => {
  const { t } = useTranslation();
  const replacements = log.replacements ?? [];
  return (
    <Stack gap="xs">
      <Text size="sm" fw={600}>
        {t("execution-log-anonymization-title")}
      </Text>
      <Text size="sm" c="dimmed">
        {log.enabled
          ? t("execution-log-anonymization-on")
          : t("execution-log-anonymization-off")}
      </Text>
      {log.enabled && replacements.length === 0 && (
        <Text size="sm">{t("execution-log-anonymization-none")}</Text>
      )}
      {log.skipped_files === 1 && (
        <Text size="sm">{t("execution-log-anonymization-skipped-one")}</Text>
      )}
      {log.skipped_files > 1 && (
        <Text size="sm">
          {t("execution-log-anonymization-skipped-other", {
            count: log.skipped_files,
          })}
        </Text>
      )}
      {replacements.length > 0 && (
        <Table withTableBorder withColumnBorders>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t("execution-log-anonymization-detected")}</Table.Th>
              <Table.Th>{t("execution-log-anonymization-replaced")}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {replacements.map((row) => (
              <Table.Tr key={`${row.kind}:${row.value}:${row.token}`}>
                <Table.Td>
                  <Text size="sm" ff="monospace" style={{ wordBreak: "break-all" }}>
                    {row.value}
                  </Text>
                  <Text size="xs" c="dimmed">
                    {row.kind}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Text size="sm" ff="monospace">
                    {row.token}
                  </Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Stack>
  );
};

const ExecutionLogModal = ({
  opened,
  onClose,
  sessions,
  loading,
  error,
  currentVersion,
  versions,
}: {
  opened: boolean;
  onClose: () => void;
  sessions: TAgentSessionExecutionLog[] | null;
  loading: boolean;
  error: string | null;
  currentVersion: number;
  versions?: TVersion[];
}) => {
  const { t } = useTranslation();
  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={t("execution-log-title")}
      centered
      size="xl"
    >
      <Stack gap="md">
        {loading && (
          <Group gap="xs">
            <MantineLoader size="sm" color="violet" />
            <Text size="sm" c="dimmed">
              {t("execution-log-loading")}
            </Text>
          </Group>
        )}

        {!loading && error && (
          <Text size="sm" c="red">
            {error}
          </Text>
        )}

        {!loading && !error && (!sessions || sessions.length === 0) && (
          <Text size="sm" c="dimmed">
            {t("execution-log-empty")}
          </Text>
        )}

        {!loading && !error && sessions && sessions.length > 0 && (
          <ScrollArea.Autosize mah={500}>
            <Stack gap="md">
              {sessions.map((session, sessionIdx) => {
                const isCurrentVersion = currentVersion === sessionIdx;
                const agentDisplayName =
                  (session.agent_name && session.agent_name.trim()) ||
                  versions?.[sessionIdx]?.agent_name?.trim() ||
                  session.agent_slug ||
                  t("execution-log-agent-fallback", {
                    index: session.agent_index + 1,
                  });
                return (
                  <div
                    key={session.session_id}
                    className="rounded-xl p-4"
                    style={{
                      border: `1px solid ${isCurrentVersion ? "var(--highlighted-color-opaque)" : "var(--hovered-color)"}`,
                      background: "var(--code-bg-color)",
                    }}
                  >
                    <Stack gap="sm">
                      <Group justify="space-between" align="center" wrap="wrap">
                        <div>
                          <Text fw={600}>{agentDisplayName}</Text>
                          <Text size="xs" c="dimmed">
                            {t("execution-log-version", {
                              version: session.agent_index + 1,
                            })}
                            {session.model_slug ? ` • ${session.model_slug}` : ""}
                            {session.total_duration != null
                              ? ` • ${session.total_duration.toFixed(1)}s`
                              : ""}
                          </Text>
                        </div>
                      </Group>

                      {session.anonymization && (
                        <ExecutionLogAnonymization log={session.anonymization} />
                      )}

                      <ExecutionLogSessionTrace
                        events={session.event_log}
                        toolCalls={session.tool_calls}
                      />
                    </Stack>
                  </div>
                );
              })}
            </Stack>
          </ScrollArea.Autosize>
        )}
      </Stack>
    </Modal>
  );
};

const Source = ({ source }: { source: TSource }) => {
  const [isVisible, setIsVisible] = useState(false);
  const { t } = useTranslation();

  return (
    <>
      <Badge
        variant="outline"
        color="gray"
        size="lg"
        style={{ cursor: "pointer" }}
        leftSection={<IconFileText size={14} />}
        onClick={() => setIsVisible(true)}
      >
        {t(source.model_name)} {source.model_id}
      </Badge>

      <Modal
        opened={isVisible}
        onClose={() => setIsVisible(false)}
        title={
          <Group gap="xs">
            <IconFileText size={18} />
            <Text fw={600} size="sm">
              {t(source.model_name)} {source.model_id}
            </Text>
          </Group>
        }
        centered
        size="lg"
      >
        <Stack gap="md">
          {source.extra && (
            <Text size="xs" c="dimmed">
              {source.extra}
            </Text>
          )}
          <ScrollArea.Autosize mah={400}>
            <Text
              size="sm"
              style={{ whiteSpace: "pre-wrap", wordBreak: "break-word", lineHeight: 1.6 }}
            >
              {source.content}
            </Text>
          </ScrollArea.Autosize>
        </Stack>
      </Modal>
    </>
  );
};

const WebSearchResultInspector = ({ result }: { result: any }) => {
  const { t } = useTranslation();
  const [isVisible, setIsVisible] = useState(false);

  const handleOpenWebsite = () => {
    window.open(result.url, "_blank");
  };

  return (
    <div className="rounded-xl p-4 shadow-md" style={{ background: "var(--code-bg-color)", border: "1px solid var(--hovered-color)" }}>
      <p
        onClick={handleOpenWebsite}
        className="truncate cursor-pointer rounded-lg p-3 transition-all text-sm web-search-url"
        style={{ background: "var(--bg-secondary-color)", border: "1px solid var(--hovered-color)", color: "var(--font-color-secondary)" }}
        title={result.url}
      >
        {result.url}
      </p>
      <Button
        variant="default"
        size="xs"
        leftSection={<IconSearch size={16} />}
        onClick={() => setIsVisible(true)}
        mt="xs"
      >
        {t("inspect-content")}
      </Button>

      <Modal
        opened={isVisible}
        onClose={() => setIsVisible(false)}
        title={result.url}
        centered
        size="lg"
      >
        <Stack gap="md">
          <Title order={4} className="break-all">
            {result.url}
          </Title>
          <pre className="whitespace-pre-wrap break-all">{result.content}</pre>
        </Stack>
      </Modal>
    </div>
  );
};

const MESSAGE_EDIT_MAX_H = () => {
  const rem =
    parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  return Math.min(
    Math.round(window.innerHeight - 18 * rem),
    Math.round(20 * rem)
  );
};

const MessageEditor = ({
  text,
  textareaValueRef,
}: {
  text: string;
  textareaValueRef: React.MutableRefObject<string | null>;
  messageId?: number;
  onImageGenerated?: (
    imageContentB64: string,
    imageName: string,
    message_id: number
  ) => void;
}) => {
  const [innerText, setInnerText] = useState(text);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    textareaValueRef.current = text;
  }, [text, textareaValueRef]);

  useLayoutEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    const scrollH = el.scrollHeight;
    const maxH = MESSAGE_EDIT_MAX_H();
    const next = Math.min(scrollH, maxH);
    el.style.height = `${next}px`;
    el.style.overflowY = scrollH > maxH ? "auto" : "hidden";
  }, [innerText, text]);

  return (
    <div className="message-editor-root w-full min-w-0">
      <textarea
        autoComplete="on"
        rows={1}
        ref={textareaRef}
        className="message-editor-textarea w-full min-h-0 max-h-[min(calc(100dvh-18rem),20rem)] px-4 py-3 font-sans rounded-xl text-base leading-relaxed focus:outline-none resize-none overflow-y-auto [scrollbar-width:thin]"
        style={{
          background: "var(--code-bg-color)",
          color: "var(--font-color)",
          border: "1px solid var(--highlighted-color-opaque)",
        }}
        onChange={(e) => {
          const val = e.currentTarget.value;
          textareaValueRef.current = val;
          setInnerText(val);
        }}
        defaultValue={text}
      />
    </div>
  );
};
