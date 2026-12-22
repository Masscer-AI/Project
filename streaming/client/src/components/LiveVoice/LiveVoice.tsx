import React, { useEffect, useRef, useState } from "react";
import {
  ActionIcon,
  Button,
  Dialog,
  Group,
  Loader,
  Menu,
  Portal,
  Stack,
  Text,
} from "@mantine/core";
import {
  IconArrowsMaximize,
  IconArrowsMinimize,
  IconHeadset,
  IconMicrophone,
  IconMicrophoneOff,
  IconPhoneOff,
  IconWaveSine,
  IconX,
} from "@tabler/icons-react";
import toast from "react-hot-toast";
import { useTranslation } from "react-i18next";
import { LiveVoiceConnection, LiveVoiceEvent } from "../../modules/liveVoice";
import { useStore } from "../../modules/store";
import { TAgent } from "../../types/agents";
import { showOrganizationBillingBlockedToast } from "../../utils/organizationBillingToast";
import "./LiveVoice.css";

const ERROR_KEYS: Record<string, string> = {
  not_allowed: "live-voice-error-not-allowed",
  not_found: "live-voice-error-not-found",
};

const ENDED_KEYS: Record<string, string> = {
  inactivity: "live-voice-ended-inactivity",
  time_limit: "live-voice-ended-time-limit",
  replaced: "live-voice-ended-replaced",
};

type Phase = "off" | "connecting" | "on";
const KEPT_LINES = 60;

type Line = { id: number; speaker: "person" | "agent"; text: string };

interface LiveVoiceProps {
  conversationId: string;
  agents: TAgent[];
}

export const LiveVoice: React.FC<LiveVoiceProps> = ({ conversationId, agents }) => {
  const { t } = useTranslation();
  const setAgentTaskStatus = useStore((state) => state.setAgentTaskStatus);
  const setConversation = useStore((state) => state.setConversation);
  const [agent, setAgent] = useState<TAgent | null>(null);
  const [phase, setPhase] = useState<Phase>("off");
  const [lines, setLines] = useState<Line[]>([]);
  const [busy, setBusy] = useState(false);
  const [working, setWorking] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [muted, setMuted] = useState(false);
  const [expanded, setExpanded] = useState(true);
  const linesEnd = useRef<HTMLDivElement | null>(null);
  const connection = useRef<LiveVoiceConnection | null>(null);
  const explained = useRef(false);
  const wanted = useRef(false);

  const handleEvent = (event: LiveVoiceEvent) => {
    if (event.type === "ready") {
      setPhase("on");
    } else if (event.type === "line") {
      const line = { id: event.id, speaker: event.speaker, text: event.text };
      setLines((previous) =>
        (previous.some((item) => item.id === line.id)
          ? previous.map((item) => (item.id === line.id ? line : item))
          : [...previous, line]
        ).slice(-KEPT_LINES)
      );
    } else if (event.type === "busy") {
      setBusy(event.busy);
    } else if (event.type === "task") {
      setWorking(event.status === "started");
      if (event.status === "started") {
        setAgentTaskStatus(t("agent-preparing-request"), conversationId);
      }
    } else if (event.type === "saved") {
      if (useStore.getState().conversation?.id === conversationId) {
        setConversation(conversationId);
      }
    } else if (event.type === "error") {
      explained.current = true;
      if (event.code === "billing") {
        showOrganizationBillingBlockedToast(event.billing_reason ?? undefined);
      } else {
        toast.error(t(ERROR_KEYS[event.code] ?? "live-voice-error-unavailable"));
      }
    } else if (event.type === "ended") {
      explained.current = true;
      if (event.failed) {
        toast.error(t("live-voice-error-failed"));
      } else if (ENDED_KEYS[event.reason]) {
        toast(t(ENDED_KEYS[event.reason]));
      }
    }
  };

  const handleClosed = () => {
    if (!explained.current) toast.error(t("live-voice-error-unavailable"));
    connection.current = null;
    wanted.current = false;
    setPhase("off");
    setLines([]);
    setBusy(false);
    setWorking(false);
    setSpeaking(false);
    setMuted(false);
  };

  const start = async (chosen: TAgent | undefined) => {
    if (!chosen) {
      toast.error(t("live-voice-select-one-agent"));
      return;
    }
    setAgent(chosen);
    setExpanded(true);
    explained.current = false;
    wanted.current = true;
    setPhase("connecting");
    try {
      const opened = await LiveVoiceConnection.open(
        {
          token: localStorage.getItem("token") ?? "",
          conversation_id: conversationId,
          agent_slug: chosen.slug,
          timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
          locale: navigator.language,
        },
        { onEvent: handleEvent, onSpeaking: setSpeaking, onClosed: handleClosed }
      );
      if (wanted.current) {
        connection.current = opened;
      } else {
        explained.current = true;
        opened.close();
      }
    } catch (error) {
      console.error("Could not start live voice:", error);
      toast.error(t("live-voice-error-microphone"));
      wanted.current = false;
      setPhase("off");
    }
  };

  const end = () => {
    wanted.current = false;
    connection.current?.end();
  };

  const toggleMuted = () => {
    connection.current?.setMuted(!muted);
    setMuted(!muted);
  };

  useEffect(
    () => () => {
      explained.current = true;
      wanted.current = false;
      connection.current?.close();
    },
    [conversationId]
  );

  useEffect(() => {
    linesEnd.current?.scrollIntoView({ block: "end" });
  }, [lines, expanded]);

  const state =
    phase === "connecting"
      ? "connecting"
      : speaking
        ? "speaking"
        : busy
          ? "thinking"
          : working
            ? "working"
            : muted
              ? "muted"
              : "listening";
  const muteButton = (
    <ActionIcon
      variant={muted ? "filled" : "subtle"}
      color={muted ? "red" : "gray"}
      size="xl"
      radius="xl"
      disabled={phase !== "on"}
      onClick={toggleMuted}
      aria-label={t(muted ? "live-voice-unmute" : "live-voice-mute")}
      title={t(muted ? "live-voice-unmute" : "live-voice-mute")}
    >
      {muted ? <IconMicrophoneOff size={22} /> : <IconMicrophone size={22} />}
    </ActionIcon>
  );

  const statusKey =
    phase === "connecting"
      ? "live-voice-connecting"
      : speaking
        ? "live-voice-speaking"
        : busy
          ? "live-voice-thinking"
          : working
            ? "live-voice-working"
            : muted
              ? "live-voice-muted"
              : "live-voice-listening";
  const waiting = phase === "connecting" || (!speaking && (busy || working));

  const choosing = phase === "off" && agents.length > 1;
  const button = (
    <ActionIcon
      variant={phase === "off" ? "subtle" : "filled"}
      color={phase === "off" ? "gray" : "teal"}
      size="lg"
      radius="xl"
      onClick={choosing ? undefined : phase === "off" ? () => start(agents[0]) : end}
      aria-label={t(phase === "off" ? "live-voice-start" : "live-voice-end")}
      title={t(phase === "off" ? "live-voice-start" : "live-voice-end")}
    >
      <IconHeadset size={20} />
    </ActionIcon>
  );

  return (
    <>
      {choosing ? (
        <Menu position="top-end" withinPortal>
          <Menu.Target>{button}</Menu.Target>
          <Menu.Dropdown>
            <Menu.Label>{t("live-voice-choose-agent")}</Menu.Label>
            {agents.map((item) => (
              <Menu.Item key={item.slug} onClick={() => start(item)}>
                {item.name}
              </Menu.Item>
            ))}
          </Menu.Dropdown>
        </Menu>
      ) : (
        button
      )}
      {phase !== "off" && expanded && (
        <Portal>
          <div className="live-voice-screen" data-state={state}>
            <div className="live-voice-glow" />
            <Group className="live-voice-top" justify="space-between" wrap="nowrap">
              <ActionIcon
                className="live-voice-round"
                variant="filled"
                color="dark"
                size="xl"
                radius="xl"
                onClick={() => setExpanded(false)}
                aria-label={t("live-voice-minimize")}
                title={t("live-voice-minimize")}
              >
                <IconArrowsMinimize size={20} />
              </ActionIcon>
              <Text className="live-voice-pill" fw={600} truncate>
                {agent?.name}
              </Text>
              <ActionIcon
                className="live-voice-round"
                variant="filled"
                color="dark"
                size="xl"
                radius="xl"
                onClick={end}
                aria-label={t("live-voice-end")}
                title={t("live-voice-end")}
              >
                <IconX size={20} />
              </ActionIcon>
            </Group>
            <div className="live-voice-lines">
              {lines.map((line) => (
                <div
                  key={line.id}
                  className={
                    line.speaker === "person"
                      ? "live-voice-line-person"
                      : "live-voice-line-agent"
                  }
                >
                  {line.text}
                </div>
              ))}
              <div ref={linesEnd} />
            </div>
            <div className="live-voice-bottom">
              <Group className="live-voice-bar" justify="space-between" wrap="nowrap">
                {muteButton}
                <Group gap="xs" wrap="nowrap">
                  {waiting ? <Loader size="xs" color="gray" /> : <IconWaveSine size={18} />}
                  <Text size="sm" aria-live="polite">
                    {t(statusKey)}
                  </Text>
                </Group>
                <ActionIcon
                  variant="filled"
                  color="red"
                  size="xl"
                  radius="xl"
                  onClick={end}
                  aria-label={t("live-voice-end")}
                  title={t("live-voice-end")}
                >
                  <IconPhoneOff size={22} />
                </ActionIcon>
              </Group>
            </div>
          </div>
        </Portal>
      )}
      <Dialog
        opened={phase !== "off" && !expanded}
        position={{ top: 76, right: 16 }}
        size="md"
        radius="md"
        withBorder
      >
        <Stack gap="sm">
          <Group gap="xs" wrap="nowrap">
            {waiting ? <Loader size="xs" /> : <IconWaveSine size={18} />}
            <Text fw={600} size="sm" truncate>
              {agent?.name}
            </Text>
            <Text size="sm" c="dimmed" aria-live="polite">
              {t(statusKey)}
            </Text>
          </Group>
          {lines.slice(-2).map((line) => (
            <Text
              key={line.id}
              size="sm"
              c={line.speaker === "person" ? "dimmed" : undefined}
              lineClamp={3}
            >
              {line.text}
            </Text>
          ))}
          <Group justify="flex-end" gap="xs">
            <ActionIcon
              variant="subtle"
              color="gray"
              size="lg"
              radius="xl"
              onClick={() => setExpanded(true)}
              aria-label={t("live-voice-expand")}
              title={t("live-voice-expand")}
            >
              <IconArrowsMaximize size={18} />
            </ActionIcon>
            {muteButton}
            <Button
              color="red"
              size="xs"
              leftSection={<IconPhoneOff size={16} />}
              onClick={end}
            >
              {t("live-voice-end")}
            </Button>
          </Group>
        </Stack>
      </Dialog>
    </>
  );
};
