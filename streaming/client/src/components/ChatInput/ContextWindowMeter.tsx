import { useEffect, useRef, useState } from "react";
import { Popover, Text, UnstyledButton } from "@mantine/core";
import { useTranslation } from "react-i18next";
import {
  buildClientDatetimePayload,
  fetchComposerContext,
  ComposerContextReport,
  ComposerContextSegments,
} from "../../modules/apiCalls";
import { useStore } from "../../modules/store";

type PendingAttachment = { name: string; type: string };

type ContextWindowMeterProps = {
  conversationId: string;
  agentSlugs: string[];
  draft: string;
  pendingAttachments: PendingAttachment[];
  revision: string | number;
};

const SEGMENT_COLORS: Record<keyof ComposerContextSegments, string> = {
  instructions: "#8d8d8d",
  tools: "#8b7cf6",
  conversation: "#e08a62",
};

function formatPercent(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function compactTokens(value: number): string {
  if (value >= 1_000_000) {
    const millions = value / 1_000_000;
    const digits = millions >= 10 ? 1 : 2;
    return `${trimNumber(millions.toFixed(digits))}M`;
  }
  if (value >= 1_000) {
    const thousands = value / 1_000;
    const digits = thousands >= 100 ? 0 : 1;
    return `${trimNumber(thousands.toFixed(digits))}K`;
  }
  return String(value);
}

function trimNumber(value: string): string {
  return value.replace(/\.0$/, "").replace(/(\.\d)0$/, "$1");
}

export const ContextWindowMeter = ({
  conversationId,
  agentSlugs,
  draft,
  pendingAttachments,
  revision,
}: ContextWindowMeterProps) => {
  const { t } = useTranslation();
  const modality = useStore(
    (state) => state.userPreferences.multiagentic_modality
  );
  const [report, setReport] = useState<ComposerContextReport | null>(null);
  const requestId = useRef(0);
  const attachmentKey = pendingAttachments
    .map((item) => `${item.type}:${item.name}`)
    .join("|");
  const agentKey = agentSlugs.join("|");

  useEffect(() => {
    if (!conversationId || agentSlugs.length === 0) {
      setReport(null);
      return;
    }
    const id = ++requestId.current;
    const handle = window.setTimeout(() => {
      void fetchComposerContext({
        conversation_id: conversationId,
        agent_slugs: agentSlugs,
        draft_text: draft,
        pending_attachments: pendingAttachments,
        multiagentic_modality: modality === "grupal" ? "grupal" : "isolated",
        client_datetime: buildClientDatetimePayload(),
      })
        .then((next) => {
          if (id !== requestId.current) return;
          setReport(next.status === "ready" ? next : null);
        })
        .catch(() => {
          if (id !== requestId.current) return;
          setReport(null);
        });
    }, 600);
    return () => window.clearTimeout(handle);
  }, [
    conversationId,
    agentKey,
    draft,
    attachmentKey,
    modality,
    revision,
  ]);

  if (!report || report.percent == null || report.context_window == null) {
    return null;
  }

  const percent = report.percent;
  const percentLabel = formatPercent(percent);
  const used = report.input_tokens ?? 0;
  const tone = percent >= 90 ? "red" : percent >= 70 ? "yellow" : "dimmed";
  const segments = report.segments;
  const rows: { key: keyof ComposerContextSegments; label: string }[] = [
    { key: "instructions", label: t("context-window-instructions") },
    { key: "tools", label: t("context-window-tools") },
    { key: "conversation", label: t("context-window-conversation") },
  ];
  const others = (report.agents ?? []).filter(
    (agent) => agent.agent_slug !== report.agent_slug
  );

  return (
    <Popover position="top" shadow="md" width={280} withinPortal>
      <Popover.Target>
        <UnstyledButton
          aria-label={t("context-window-usage")}
          px={6}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            flexShrink: 0,
          }}
        >
          <span
            aria-hidden
            style={{
              display: "flex",
              width: 56,
              height: 4,
              borderRadius: 99,
              overflow: "hidden",
              background: "rgba(255,255,255,0.12)",
            }}
          >
            {segments &&
              rows.map((row) => (
                <span
                  key={row.key}
                  style={{
                    width: `${(segments[row.key] / report.context_window!) * 100}%`,
                    background: SEGMENT_COLORS[row.key],
                  }}
                />
              ))}
          </span>
          <Text size="xs" c={tone} style={{ whiteSpace: "nowrap" }}>
            {percentLabel}%
          </Text>
        </UnstyledButton>
      </Popover.Target>
      <Popover.Dropdown p="sm">
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            gap: 12,
            alignItems: "baseline",
          }}
        >
          <Text size="sm" fw={600}>
            {t("context-window-full", { percent: percentLabel })}
          </Text>
          <Text size="xs" c="dimmed" style={{ whiteSpace: "nowrap" }}>
            {t("context-window-of", {
              used: compactTokens(used),
              window: compactTokens(report.context_window),
            })}
          </Text>
        </div>
        <div
          aria-hidden
          style={{
            display: "flex",
            height: 6,
            marginTop: 10,
            borderRadius: 99,
            overflow: "hidden",
            background: "rgba(255,255,255,0.08)",
          }}
        >
          {segments &&
            rows.map((row) => (
              <div
                key={row.key}
                style={{
                  width: `${(segments[row.key] / report.context_window!) * 100}%`,
                  background: SEGMENT_COLORS[row.key],
                }}
              />
            ))}
        </div>
        {segments && (
          <div style={{ marginTop: 12, display: "grid", gap: 6 }}>
            {rows.map((row) => (
              <div
                key={row.key}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                }}
              >
                <span
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    minWidth: 0,
                  }}
                >
                  <span
                    style={{
                      width: 8,
                      height: 8,
                      borderRadius: 2,
                      background: SEGMENT_COLORS[row.key],
                      flexShrink: 0,
                    }}
                  />
                  <Text size="xs" c="dimmed">
                    {row.label}
                  </Text>
                </span>
                <Text size="xs" c="dimmed">
                  {compactTokens(segments[row.key])}
                </Text>
              </div>
            ))}
          </div>
        )}
        {others.length > 0 && (
          <div style={{ marginTop: 10, display: "grid", gap: 4 }}>
            {others.map((agent) => (
              <Text key={agent.agent_slug} size="xs" c="dimmed">
                {t("context-window-meter-agent", {
                  name: agent.agent_name,
                  percent:
                    agent.percent == null ? "—" : formatPercent(agent.percent),
                })}
              </Text>
            ))}
          </div>
        )}
      </Popover.Dropdown>
    </Popover>
  );
};
