import React, { useEffect, useState, useRef } from "react";
import { WidgetMessage } from "./WidgetMessage";
import { SimpleChatInput } from "./SimpleChatInput";
import ConversationList from "./ConversationList";
import { useWidgetStore, WidgetConfig } from "./widgetStore";
import { TMessage } from "../types/chatTypes";
import { TAttachment, TConversation, TVersion } from "../types";
import {
  initWidgetConversation,
  listWidgetConversations,
  getWidgetConversation,
  triggerWidgetAgentTask,
  uploadWidgetAttachments,
  buildClientDatetimePayload,
  getWidgetSocketRoute,
} from "../modules/apiCalls";
import { showOrganizationBillingBlockedToast } from "../utils/organizationBillingToast";
import { playNotificationSound } from "../utils/notificationSound";
import { SocketManager } from "../modules/socketManager";
import "./ChatWidget.css";
import "./WidgetMessage.css";

function readFileAsDataURL(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(new Error("Failed to read file"));
    r.readAsDataURL(file);
  });
}

function buildWidgetMessageAttachmentsFromUpload(
  uploaded: { id: string; url: string }[],
  files: File[]
): TAttachment[] {
  return uploaded.map((att, i) => {
    const file = files[i];
    const mime = (file?.type || "").trim() || "application/octet-stream";
    const name = (file?.name || "").trim() || `attachment-${i + 1}`;
    return {
      id: att.id,
      attachment_id: att.id,
      type: mime,
      content: att.url,
      name,
    };
  });
}

interface ChatWidgetProps {
  config: WidgetConfig;
  sessionToken: string;
  widgetToken: string;
  streamingUrl: string;
}

const ChatWidget: React.FC<ChatWidgetProps> = ({
  config,
  sessionToken,
  widgetToken,
  streamingUrl: propStreamingUrl,
}) => {
  const {
    messages,
    conversation,
    conversations,
    view,
    isOpen,
    setMessages,
    setConversation,
    setConversations,
    setView,
    setIsOpen,
    setAgentTaskStatus,
    agentTaskStatus,
  } = useWidgetStore();

  const [listLoading, setListLoading] = useState(false);

  const chatMessageContainerRef = useRef<HTMLDivElement>(null);
  const [isInitialized, setIsInitialized] = useState(false);
  const initializationRef = useRef(false);
  const socketRef = useRef<SocketManager | null>(null);
  const [socketReady, setSocketReady] = useState(false);
  const widgetTheme = config.style?.theme ?? "default";
  const showHistory = config.style?.show_history === true;
  const isDarkTheme = widgetTheme === "dark";
  const widgetPrimaryColor = config.style?.primary_color?.trim();
  const allowVisitorAttachments =
    config.style?.allow_visitor_attachments === true;
  const widgetCssVars = {
    "--widget-primary":
      widgetPrimaryColor && widgetPrimaryColor.length > 0
        ? widgetPrimaryColor
        : "#000000",
    "--widget-bg": isDarkTheme ? "#111827" : "#ffffff",
    "--widget-input-bg": isDarkTheme ? "#0f172a" : "#f8f9fa",
    "--widget-input-focus-bg": isDarkTheme ? "#111827" : "#ffffff",
    "--widget-border": isDarkTheme
      ? "rgba(255, 255, 255, 0.12)"
      : "rgba(0, 0, 0, 0.08)",
    "--widget-input-border": isDarkTheme
      ? "rgba(255, 255, 255, 0.2)"
      : "rgba(0, 0, 0, 0.1)",
    "--widget-scrollbar-thumb": isDarkTheme
      ? "rgba(255, 255, 255, 0.2)"
      : "rgba(0, 0, 0, 0.1)",
    "--widget-scrollbar-thumb-hover": isDarkTheme
      ? "rgba(255, 255, 255, 0.28)"
      : "rgba(0, 0, 0, 0.15)",
    "--widget-text": isDarkTheme ? "#e5e7eb" : "#333333",
    "--widget-muted": isDarkTheme ? "#9ca3af" : "#666666",
    "--widget-placeholder": isDarkTheme ? "#9ca3af" : "#999999",
    "--widget-assistant-bg": isDarkTheme ? "#1f2937" : "#f0f0f0",
    "--widget-assistant-text": isDarkTheme ? "#e5e7eb" : "#333333",
    "--widget-code-bg": isDarkTheme
      ? "rgba(255, 255, 255, 0.12)"
      : "rgba(0, 0, 0, 0.1)",
    "--widget-pre-bg": isDarkTheme
      ? "rgba(255, 255, 255, 0.06)"
      : "rgba(0, 0, 0, 0.05)",
    "--widget-table-border": isDarkTheme ? "#374151" : "#dddddd",
    "--widget-table-header-bg": isDarkTheme ? "#111827" : "#f5f5f5",
    "--widget-link": isDarkTheme ? "#60a5fa" : "#007bff",
    "--widget-blockquote-border": isDarkTheme ? "#4b5563" : "#cccccc",
    "--widget-focus-ring": isDarkTheme
      ? "rgba(255, 255, 255, 0.16)"
      : "rgba(0, 0, 0, 0.1)",
  } as React.CSSProperties;

  useEffect(() => {
    if (initializationRef.current) return;
    initializationRef.current = true;

    const openConversation = (conv: TConversation) => {
      setConversation(conv);
      const loadedMessages = (conv.messages as TMessage[]) || [];
      if (
        loadedMessages.length === 0 &&
        typeof config.first_message === "string" &&
        config.first_message.trim()
      ) {
        setMessages([
          {
            type: "assistant",
            text: config.first_message.trim(),
            attachments: [],
            versions: [],
          },
        ]);
      } else {
        setMessages(loadedMessages);
      }
      setView("chat");
    };

    const initializeWidget = async () => {
      try {
        localStorage.setItem(
          `masscer_widget_session_${widgetToken}`,
          sessionToken
        );

        const streamingUrl =
          propStreamingUrl ||
          (window as any).WIDGET_STREAMING_URL ||
          (window.location.protocol === "https:" ? "https://" : "http://") +
            (window.location.hostname === "localhost" ||
            window.location.hostname === "127.0.0.1"
              ? window.location.hostname + ":8001"
              : window.location.host);

        const newSocket = new SocketManager(streamingUrl);
        socketRef.current = newSocket;
        setSocketReady(true);

        if (newSocket) {
          const socketRoute = await getWidgetSocketRoute(widgetToken, sessionToken);
          newSocket.registerWidgetSession(socketRoute.route_key);
        }

        const showHistoryFlag = config.style?.show_history === true;

        const conv = await initWidgetConversation(widgetToken, sessionToken);
        openConversation(conv);

        if (showHistoryFlag) {
          try {
            const prevConversations = await listWidgetConversations(
              widgetToken,
              sessionToken
            );
            setConversations(prevConversations);
          } catch {
            setConversations([]);
          }
        } else {
          setConversations([]);
        }

        setIsInitialized(true);
      } catch (error) {
        console.error("Error initializing widget:", error);
        initializationRef.current = false;
      }
    };

    initializeWidget();

    return () => {
      if (socketRef.current) {
        socketRef.current.disconnect();
        socketRef.current = null;
        setSocketReady(false);
      }
      initializationRef.current = false;
    };
  }, []);

  const toolHoldRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingStatusRef = useRef<string | null>(null);
  const TOOL_STATUS_MIN_MS = 1500;

  useEffect(() => {
    if (!socketReady || !socketRef.current) return;

    const socketInstance = socketRef.current;

    const applyStatus = (status: string | null, isToolEvent: boolean) => {
      if (isToolEvent) {
        if (toolHoldRef.current) clearTimeout(toolHoldRef.current);
        useWidgetStore.getState().setAgentTaskStatus(status);
        pendingStatusRef.current = null;
        toolHoldRef.current = setTimeout(() => {
          toolHoldRef.current = null;
          if (pendingStatusRef.current !== null) {
            useWidgetStore.getState().setAgentTaskStatus(pendingStatusRef.current);
            pendingStatusRef.current = null;
          }
        }, TOOL_STATUS_MIN_MS);
      } else {
        if (toolHoldRef.current) {
          pendingStatusRef.current = status;
        } else {
          useWidgetStore.getState().setAgentTaskStatus(status);
        }
      }
    };

    const handleAgentEvents = (raw: {
      user_id?: number;
      message?: {
        type: string;
        conversation_id?: string;
        version?: TVersion;
        tool_name?: string;
        agent_name?: string;
        total?: number;
        index?: number;
        waiting?: boolean;
      };
    }) => {
      const data = raw?.message;
      const conv = useWidgetStore.getState().conversation;
      if (!data || !conv?.id || data.conversation_id !== conv.id) return;

      if (data.type === "agent_version_ready" && data.version) {
        const currentMessages = useWidgetStore.getState().messages;
        const newMessages = [...currentMessages];
        const last = newMessages[newMessages.length - 1];
        if (!last || last.type !== "assistant") return;

        const versions = [...(last.versions || [])];
        const existingIdx = versions.findIndex(
          (v) => v.agent_slug === data.version!.agent_slug
        );
        if (existingIdx >= 0) versions[existingIdx] = data.version!;
        else versions.push(data.version!);

        newMessages[newMessages.length - 1] = {
          ...last,
          versions,
          text: versions[0]?.text ?? last.text,
        };
        useWidgetStore.getState().setMessages(newMessages);
        scrollToBottom();
        return;
      }

      switch (data.type) {
        case "tool_call_start":
          applyStatus(
            `Running tool: ${data.tool_name || "..."}`,
            true
          );
          break;
        case "tool_call_end":
          applyStatus(
            `Tool completed: ${data.tool_name || "..."}`,
            true
          );
          break;
        case "compacting":
          if (data.waiting) {
            applyStatus(
              "Compacting the conversation. The assistant will continue when this finishes.",
              false
            );
          }
          break;
        case "compaction_failed":
          if (data.waiting) {
            applyStatus(
              "Couldn't compact the conversation. Continuing with the current context.",
              false
            );
          }
          break;
        case "loop_start":
        case "iteration_start":
          applyStatus("Agent is processing...", false);
          break;
        case "agent_complete": {
          if (!useWidgetStore.getState().agentTaskStatus) break;
          const total = data.total as number | undefined;
          const index = data.index as number | undefined;
          const agentName = (data.agent_name as string) || "...";
          const handoffTo = data.handoff_to as string | undefined;
          if (handoffTo) {
            applyStatus(`Handing off to ${handoffTo}...`, false);
            break;
          }
          const status =
            total != null && total > 1 && index != null && index < total
              ? `${agentName} response complete (${index}/${total})`
              : `${agentName} response complete`;
          applyStatus(status, false);
          break;
        }
        case "error":
          if (toolHoldRef.current) {
            clearTimeout(toolHoldRef.current);
            toolHoldRef.current = null;
            pendingStatusRef.current = null;
          }
          playNotificationSound("error");
          useWidgetStore.getState().setAgentTaskStatus(null);
          break;
        default:
          break;
      }
    };

    const handleAgentFinished = (raw: {
      user_id?: number;
      message?: {
        conversation_id?: string;
        message_id?: number;
        versions?: TVersion[];
        attachments?: TAttachment[];
        next_agent_slug?: string;
        status?: string;
        error?: string;
        billing_reason?: string;
      };
    }) => {
      const data = raw?.message;
      const conv = useWidgetStore.getState().conversation;
      if (!data || !conv?.id || data.conversation_id !== conv.id) return;

      if (data.status === "cancelled") {
        if (toolHoldRef.current) {
          clearTimeout(toolHoldRef.current);
          toolHoldRef.current = null;
          pendingStatusRef.current = null;
        }
        useWidgetStore.getState().setAgentTaskStatus(null);
        scrollToBottom();
        return;
      }

      if (data.status === "error") {
        if (toolHoldRef.current) {
          clearTimeout(toolHoldRef.current);
          toolHoldRef.current = null;
          pendingStatusRef.current = null;
        }
        playNotificationSound("error");
        if (data.error === "organization_billing_blocked") {
          showOrganizationBillingBlockedToast(
            typeof data.billing_reason === "string"
              ? data.billing_reason
              : undefined
          );
          const msgs = useWidgetStore.getState().messages;
          if (msgs.length >= 2) {
            const last = msgs[msgs.length - 1];
            const before = msgs[msgs.length - 2];
            if (last?.type === "assistant" && !last.id && before?.type === "user") {
              useWidgetStore.getState().setMessages(msgs.slice(0, -2));
            }
          }
        }
        useWidgetStore.getState().setAgentTaskStatus(null);
        scrollToBottom();
        return;
      }

      if (toolHoldRef.current) {
        clearTimeout(toolHoldRef.current);
        toolHoldRef.current = null;
        pendingStatusRef.current = null;
      }

      const currentMessages = useWidgetStore.getState().messages;
      const newMessages = [...currentMessages];

      for (let i = newMessages.length - 1; i >= 0; i--) {
        if (newMessages[i].type === "assistant") {
          if (data.message_id) newMessages[i].id = data.message_id;
          if (data.versions) {
            newMessages[i].versions = data.versions;
            if (data.versions.length > 0 && data.versions[0].text) {
              newMessages[i].text = data.versions[0].text;
            }
          }
          if (data.attachments && data.attachments.length > 0) {
            newMessages[i].attachments = data.attachments;
          }
          break;
        }
      }

      useWidgetStore.getState().setMessages(newMessages);

      if (data.next_agent_slug) {
        useWidgetStore
          .getState()
          .setAgentTaskStatus(`Handing off to ${data.next_agent_slug}...`);
        useWidgetStore.getState().addMessage({
          type: "assistant",
          text: "",
          attachments: [],
          agent_slug: data.next_agent_slug,
          versions: [{
            text: "",
            type: "assistant",
            agent_slug: data.next_agent_slug,
            agent_name: data.next_agent_slug,
          }],
        });
      } else {
        useWidgetStore.getState().setAgentTaskStatus(null);
        playNotificationSound("success");
      }
    };

    socketInstance.on("agent_events_channel", handleAgentEvents);
    socketInstance.on("agent_loop_finished", handleAgentFinished);

    return () => {
      socketInstance.off("agent_events_channel", handleAgentEvents);
      socketInstance.off("agent_loop_finished", handleAgentFinished);
      if (toolHoldRef.current) {
        clearTimeout(toolHoldRef.current);
        toolHoldRef.current = null;
        pendingStatusRef.current = null;
      }
    };
  }, [socketReady]);

  const scrollToBottom = () => {
    if (chatMessageContainerRef.current) {
      chatMessageContainerRef.current.scrollTop =
        chatMessageContainerRef.current.scrollHeight;
    }
  };

  const handleSelectConversation = async (conv: TConversation) => {
    const full = await getWidgetConversation(widgetToken, sessionToken, conv.id);
    setConversation(full);
    setMessages((full.messages as TMessage[]) || []);
    setView("chat");
  };

  const handleNewConversation = async () => {
    setListLoading(true);
    try {
      const conv = await initWidgetConversation(widgetToken, sessionToken);
      setConversation(conv);
      const loadedMessages = (conv.messages as TMessage[]) || [];
      if (
        loadedMessages.length === 0 &&
        typeof config.first_message === "string" &&
        config.first_message.trim()
      ) {
        setMessages([
          {
            type: "assistant",
            text: config.first_message.trim(),
            attachments: [],
            versions: [],
          },
        ]);
      } else {
        setMessages(loadedMessages);
      }
      setView("chat");
    } catch (error) {
      console.error("Error creating new conversation:", error);
    } finally {
      setListLoading(false);
    }
  };

  const handleBackToList = async () => {
    if (!showHistory) return;
    try {
      const updated = await listWidgetConversations(widgetToken, sessionToken);
      setConversations(updated);
    } catch (_) {
    }
    setView("list");
  };

  const handleSendMessage = async (
    input: string,
    files: File[]
  ): Promise<boolean> => {
    const trimmed = input.trim();
    if ((!trimmed && files.length === 0) || !conversation) return false;
    const agentSlug = config.agent_slug || "widget-agent";
    const agentName = config.agent_name || "Assistant";

    let attachmentIds: string[] = [];
    let userAttachments: TAttachment[] = [];
    if (files.length > 0 && allowVisitorAttachments) {
      try {
        const attachments = await Promise.all(
          files.map(async (f) => ({
            content: await readFileAsDataURL(f),
            name: f.name,
          }))
        );
        const up = await uploadWidgetAttachments(
          widgetToken,
          sessionToken,
          {
            conversation_id: conversation.id,
            attachments,
          }
        );
        const created = up.attachments ?? [];
        attachmentIds = created.map((a) => a.id);
        userAttachments = buildWidgetMessageAttachmentsFromUpload(created, files);
      } catch (e) {
        console.error("Widget attachment upload failed:", e);
        return false;
      }
    }

    const userText = trimmed || (attachmentIds.length ? "See attached file(s)." : "");

    const userMessage: TMessage = {
      type: "user",
      text: userText,
      attachments: userAttachments,
      index: useWidgetStore.getState().messages.length,
    };

    const assistantMessage: TMessage = {
      type: "assistant",
      text: "",
      attachments: [],
      agent_slug: agentSlug,
      versions: [{
        text: "",
        type: "assistant",
        agent_slug: agentSlug,
        agent_name: agentName,
      }],
    };

    useWidgetStore.getState().addMessage(userMessage);
    useWidgetStore.getState().addMessage(assistantMessage);

    const user_inputs: Array<
      | { type: "input_text"; text: string }
      | { type: "input_attachment"; attachment_id: string }
    > = [{ type: "input_text", text: userText }];
    for (const id of attachmentIds) {
      user_inputs.push({ type: "input_attachment", attachment_id: id });
    }

    try {
      await triggerWidgetAgentTask(widgetToken, sessionToken, {
        conversation_id: conversation.id,
        user_inputs,
        client_datetime: buildClientDatetimePayload(),
      });

      scrollToBottom();
      return true;
    } catch (error) {
      console.error("Error sending message:", error);
      return false;
    }
  };

  if (!isInitialized) {
    return (
      <div className="chat-widget-loading">
        <div className="loading-spinner">Loading...</div>
      </div>
    );
  }

  return (
    <>
      {!isOpen && (
        <button
          className="chat-widget-bubble"
          style={widgetCssVars}
          onClick={() => setIsOpen(true)}
          aria-label="Open chat"
        >
          {config.avatar_image ? (
            <img
              src={config.avatar_image}
              alt={config.name || "Chat avatar"}
              className="chat-widget-bubble-avatar"
            />
          ) : (
            <svg
              width="24"
              height="24"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            </svg>
          )}
        </button>
      )}

      {isOpen && (
        <div className="chat-widget-container" style={widgetCssVars}>
          <div className="chat-widget-header">
            <div className="chat-widget-header-main">
              {view === "chat" && showHistory && conversations.length > 0 && (
                <button
                  className="chat-widget-back"
                  onClick={handleBackToList}
                  aria-label="Back to conversations"
                >
                  ‹
                </button>
              )}
              {config.avatar_image && (
                <img
                  src={config.avatar_image}
                  alt={config.name || "Chat avatar"}
                  className="chat-widget-header-avatar"
                />
              )}
              <h3>{config.name || "Chat"}</h3>
            </div>
            <button
              className="chat-widget-close"
              onClick={() => setIsOpen(false)}
              aria-label="Close chat"
            >
              ×
            </button>
          </div>

          {view === "list" && showHistory ? (
            <ConversationList
              conversations={conversations}
              onSelect={handleSelectConversation}
              onNewConversation={handleNewConversation}
              isLoading={listLoading}
            />
          ) : (
            <>
              <div ref={chatMessageContainerRef} className="chat-widget-messages">
                {messages.map((msg, index) => {
                  const hasMessageText =
                    (msg.text ?? "").trim().length > 0 ||
                    (msg.versions ?? []).some(
                      (version) => (version.text ?? "").trim().length > 0
                    );

                  const isInProgress =
                    index === messages.length - 1 &&
                    msg.type === "assistant" &&
                    !msg.id &&
                    !hasMessageText;

                  return (
                    <WidgetMessage
                      {...msg}
                      key={msg.id ?? `${index}-${msg.type}`}
                      index={index}
                      numberMessages={messages.length}
                      isLastAssistantInProgress={isInProgress}
                      agentTaskStatus={agentTaskStatus}
                    />
                  );
                })}
              </div>
              <div className="chat-widget-input-container">
                <SimpleChatInput
                  onSendMessage={handleSendMessage}
                  disabled={!conversation}
                  allowAttachments={allowVisitorAttachments}
                />
              </div>
            </>
          )}
        </div>
      )}
    </>
  );
};

export default ChatWidget;
