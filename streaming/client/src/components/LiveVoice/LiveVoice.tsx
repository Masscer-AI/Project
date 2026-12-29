import React, { useEffect, useRef, useState } from "react";
import {
  ActionIcon,
  Badge,
  Button,
  Dialog,
  Group,
  Loader,
  Portal,
  Stack,
  Text,
} from "@mantine/core";
import {
  IconArrowsMaximize,
  IconArrowsMinimize,
  IconExternalLink,
  IconMicrophone,
  IconMicrophoneOff,
  IconPhoneOff,
  IconScreenShare,
  IconScreenShareOff,
  IconVideo,
  IconVideoOff,
  IconWaveSine,
  IconX,
} from "@tabler/icons-react";
import toast from "react-hot-toast";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import {
  LiveVideoSource,
  LiveVoiceConnection,
  LiveVoiceEvent,
  LiveVoiceTaskStatus,
} from "../../modules/liveVoice";
import { useLiveVoiceStore } from "../../modules/liveVoiceStore";
import { showOrganizationBillingBlockedToast } from "../../utils/organizationBillingToast";
import "./LiveVoice.css";

const ERROR_KEYS: Record<string, string> = {
  not_allowed: "live-voice-error-not-allowed",
  no_agents: "live-voice-error-no-agents",
};

const ENDED_KEYS: Record<string, string> = {
  inactivity: "live-voice-ended-inactivity",
  time_limit: "live-voice-ended-time-limit",
  replaced: "live-voice-ended-replaced",
};

const TASK_COLORS: Record<LiveVoiceTaskStatus, string> = {
  queued: "gray",
  started: "yellow",
  finished: "teal",
  failed: "red",
  stopped: "gray",
};

const KEPT_LINES = 60;

type Line = { id: number; speaker: "person" | "agent"; text: string };
type Task = {
  id: number;
  agentName: string;
  text: string;
  conversationId: string | null;
  status: LiveVoiceTaskStatus;
};

export const LiveVoice: React.FC = () => {
  const { t } = useTranslation();
  const phase = useLiveVoiceStore((state) => state.phase);
  const setPhase = useLiveVoiceStore((state) => state.setPhase);
  const toggles = useLiveVoiceStore((state) => state.toggles);
  const [lines, setLines] = useState<Line[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [busy, setBusy] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [muted, setMuted] = useState(false);
  const [expanded, setExpanded] = useState(true);
  const [videoAvailable, setVideoAvailable] = useState(false);
  const [video, setVideo] = useState<{
    stream: MediaStream;
    source: LiveVideoSource;
  } | null>(null);
  const preview = useRef<HTMLVideoElement | null>(null);
  const linesEnd = useRef<HTMLDivElement | null>(null);
  const connection = useRef<LiveVoiceConnection | null>(null);
  const explained = useRef(false);
  const wanted = useRef(false);
  const handledToggles = useRef(toggles);

  const handleEvent = (event: LiveVoiceEvent) => {
    if (event.type === "ready") {
      setVideoAvailable(event.video === true);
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
      const task = {
        id: event.id,
        agentName: event.agent_name,
        text: event.text,
        conversationId: event.conversation_id,
        status: event.status,
      };
      setTasks((previous) =>
        previous.some((item) => item.id === task.id)
          ? previous.map((item) => (item.id === task.id ? task : item))
          : [...previous, task]
      );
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
    setTasks([]);
    setBusy(false);
    setSpeaking(false);
    setMuted(false);
    setVideoAvailable(false);
    setVideo(null);
  };

  const handleVideo = (
    stream: MediaStream | null,
    source: LiveVideoSource | null
  ) => setVideo(stream && source ? { stream, source } : null);

  const toggleVideo = async (source: LiveVideoSource) => {
    if (video?.source === source) {
      connection.current?.stopVideo();
      return;
    }
    try {
      await connection.current?.shareVideo(source);
    } catch (error) {
      console.error("Could not share video:", error);
      toast.error(t(`live-voice-error-${source}`));
    }
  };

  const start = async () => {
    explained.current = false;
    wanted.current = true;
    setExpanded(true);
    setPhase("connecting");
    try {
      const opened = await LiveVoiceConnection.open(
        {
          token: localStorage.getItem("token") ?? "",
          timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
          locale: navigator.language,
        },
        {
          onEvent: handleEvent,
          onSpeaking: setSpeaking,
          onVideo: handleVideo,
          onClosed: handleClosed,
        }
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

  useEffect(() => {
    if (toggles === handledToggles.current) return;
    handledToggles.current = toggles;
    if (phase === "off") {
      void start();
    } else {
      end();
    }
  }, [toggles]);

  useEffect(
    () => () => {
      explained.current = true;
      wanted.current = false;
      connection.current?.close();
    },
    []
  );

  useEffect(() => {
    linesEnd.current?.scrollIntoView({ block: "end" });
  }, [lines, expanded]);

  useEffect(() => {
    if (preview.current) preview.current.srcObject = video?.stream ?? null;
  }, [video, expanded]);

  if (phase === "off") return null;

  const working = tasks.filter((task) => task.status === "started").length;
  const state =
    phase === "connecting"
      ? "connecting"
      : speaking
        ? "speaking"
        : busy
          ? "thinking"
          : working > 0
            ? "working"
            : muted
              ? "muted"
              : "listening";
  const statusText =
    state === "working"
      ? t("live-voice-agents-working", { count: working })
      : t(`live-voice-${state}`);
  const waiting = state === "connecting" || state === "thinking" || state === "working";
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

  const canShareScreen =
    typeof navigator.mediaDevices?.getDisplayMedia === "function";
  const videoButtons = videoAvailable && (
    <>
      <ActionIcon
        variant={video?.source === "camera" ? "filled" : "subtle"}
        color={video?.source === "camera" ? "teal" : "gray"}
        size="xl"
        radius="xl"
        onClick={() => toggleVideo("camera")}
        aria-label={t(video?.source === "camera" ? "live-voice-camera-off" : "live-voice-camera-on")}
        title={t(video?.source === "camera" ? "live-voice-camera-off" : "live-voice-camera-on")}
      >
        {video?.source === "camera" ? <IconVideo size={22} /> : <IconVideoOff size={22} />}
      </ActionIcon>
      {canShareScreen && (
        <ActionIcon
          variant={video?.source === "screen" ? "filled" : "subtle"}
          color={video?.source === "screen" ? "teal" : "gray"}
          size="xl"
          radius="xl"
          onClick={() => toggleVideo("screen")}
          aria-label={t(video?.source === "screen" ? "live-voice-screen-off" : "live-voice-screen-on")}
          title={t(video?.source === "screen" ? "live-voice-screen-off" : "live-voice-screen-on")}
        >
          {video?.source === "screen" ? (
            <IconScreenShare size={22} />
          ) : (
            <IconScreenShareOff size={22} />
          )}
        </ActionIcon>
      )}
    </>
  );

  if (!expanded) {
    return (
      <Dialog opened position={{ bottom: 16, right: 16 }} size="md" radius="md" withBorder>
        <Stack gap="sm">
          <Group gap="xs" wrap="nowrap">
            {waiting ? <Loader size="xs" /> : <IconWaveSine size={18} />}
            <Text fw={600} size="sm">
              {t("live-voice-title")}
            </Text>
            <Text size="sm" c="dimmed" aria-live="polite" truncate>
              {statusText}
            </Text>
          </Group>
          <Group justify="flex-end" gap="xs">
            <ActionIcon
              variant="subtle"
              color="gray"
              size="xl"
              radius="xl"
              onClick={() => setExpanded(true)}
              aria-label={t("live-voice-expand")}
              title={t("live-voice-expand")}
            >
              <IconArrowsMaximize size={20} />
            </ActionIcon>
            {muteButton}
            {videoButtons}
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
    );
  }

  return (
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
            {t("live-voice-title")}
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
        {video && (
          <video
            ref={preview}
            className="live-voice-preview"
            autoPlay
            muted
            playsInline
          />
        )}
        <div className="live-voice-lines">
          {lines.length === 0 && phase === "on" && (
            <Text className="live-voice-hint">{t("live-voice-hint")}</Text>
          )}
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
        {tasks.length > 0 && (
          <div className="live-voice-tasks">
            {tasks.map((task) => (
              <div key={task.id} className="live-voice-task">
                <Group gap="xs" wrap="nowrap" justify="space-between">
                  <Text fw={600} size="sm" truncate>
                    {task.agentName}
                  </Text>
                  <Badge
                    color={TASK_COLORS[task.status]}
                    variant="light"
                    size="sm"
                    leftSection={
                      task.status === "started" ? (
                        <Loader size={10} color="yellow" />
                      ) : undefined
                    }
                  >
                    {t(`live-voice-task-${task.status}`)}
                  </Badge>
                </Group>
                <Text size="xs" c="dimmed" lineClamp={2}>
                  {task.text}
                </Text>
                {task.conversationId && (
                  <Button
                    component={Link}
                    to={`/chat?conversation=${task.conversationId}`}
                    onClick={() => setExpanded(false)}
                    variant="subtle"
                    color="gray"
                    size="compact-xs"
                    rightSection={<IconExternalLink size={12} />}
                  >
                    {t("live-voice-open-chat")}
                  </Button>
                )}
              </div>
            ))}
          </div>
        )}
        <div className="live-voice-bottom">
          <Group className="live-voice-bar" justify="space-between" wrap="nowrap">
            <Group gap={4} wrap="nowrap">
              {muteButton}
              {videoButtons}
            </Group>
            <Group gap="xs" wrap="nowrap">
              {waiting ? <Loader size="xs" color="gray" /> : <IconWaveSine size={18} />}
              <Text size="sm" aria-live="polite">
                {statusText}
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
  );
};
