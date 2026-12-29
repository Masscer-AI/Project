import { useEffect, useRef, useState } from "react";
import {
  ActionIcon,
  Badge,
  Button,
  Group,
  Loader,
  Modal,
  SegmentedControl,
  Stack,
  Text,
  TextInput,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconDeviceFloppy,
  IconMessage,
  IconPlayerPlay,
  IconRefresh,
} from "@tabler/icons-react";
import toast from "react-hot-toast";
import { useTranslation } from "react-i18next";
import {
  editAgentPhrase,
  getAgentPhrases,
  regenerateAgentPhrases,
  type TAgentPhrase,
  type TAgentPhrases,
} from "../../modules/apiCalls";
import type { TAgent } from "../../types/agents";

const POLL_MS = 3000;
const MAX_PHRASE_CHARS = 160;
const MOMENTS = ["start", "finish", "fail"] as const;

const PhraseRow = ({
  phrase,
  disabled,
  onPlay,
  onSave,
}: {
  phrase: TAgentPhrase;
  disabled: boolean;
  onPlay: (url: string) => void;
  onSave: (phrase: TAgentPhrase, text: string) => Promise<void>;
}) => {
  const { t } = useTranslation();
  const [text, setText] = useState(phrase.text);
  const [saving, setSaving] = useState(false);
  const changed = text.trim() !== phrase.text;

  const save = async () => {
    setSaving(true);
    await onSave(phrase, text.trim());
    setSaving(false);
  };

  return (
    <Group gap="xs" wrap="nowrap">
      <Tooltip label={t("agent-phrases-play")}>
        <ActionIcon
          variant="light"
          size="lg"
          disabled={!phrase.audio_url || changed}
          onClick={() => phrase.audio_url && onPlay(phrase.audio_url)}
          aria-label={t("agent-phrases-play")}
        >
          <IconPlayerPlay size={16} />
        </ActionIcon>
      </Tooltip>
      <TextInput
        aria-label={t("agent-phrases-text")}
        value={text}
        maxLength={MAX_PHRASE_CHARS}
        disabled={disabled || saving}
        onChange={(e) => setText(e.currentTarget.value)}
        style={{ flex: 1 }}
      />
      {phrase.is_custom && !changed && (
        <Badge size="sm" variant="light">
          {t("agent-phrases-edited")}
        </Badge>
      )}
      {changed && (
        <Tooltip label={t("agent-phrases-save")}>
          <ActionIcon
            variant="light"
            size="lg"
            loading={saving}
            disabled={disabled || !text.trim()}
            onClick={save}
            aria-label={t("agent-phrases-save")}
          >
            <IconDeviceFloppy size={16} />
          </ActionIcon>
        </Tooltip>
      )}
    </Group>
  );
};

const AgentPhrasesModal = ({
  agent,
  opened,
  onClose,
}: {
  agent: TAgent;
  opened: boolean;
  onClose: () => void;
}) => {
  const { t, i18n } = useTranslation();
  const [data, setData] = useState<TAgentPhrases | null>(null);
  const [failed, setFailed] = useState(false);
  const [language, setLanguage] = useState<string>(
    i18n.language?.toLowerCase().startsWith("es") ? "es" : "en"
  );
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const generating = data?.generating ?? false;

  useEffect(() => {
    if (!opened) return;
    let cancelled = false;
    const load = () =>
      getAgentPhrases(agent.slug)
        .then((loaded) => {
          if (cancelled) return;
          setData(loaded);
          setFailed(false);
        })
        .catch(() => {
          if (!cancelled) setFailed(true);
        });
    void load();
    const timer = generating ? setInterval(load, POLL_MS) : null;
    return () => {
      cancelled = true;
      if (timer) clearInterval(timer);
    };
  }, [opened, agent.slug, generating]);

  useEffect(() => {
    if (!opened) audioRef.current?.pause();
    return () => audioRef.current?.pause();
  }, [opened]);

  const play = (url: string) => {
    audioRef.current?.pause();
    const audio = new Audio(url);
    audioRef.current = audio;
    audio.play().catch((error) => {
      if (error?.name !== "AbortError") toast.error(t("agent-phrases-play-error"));
    });
  };

  const save = async (phrase: TAgentPhrase, text: string) => {
    try {
      const saved = await editAgentPhrase(agent.slug, phrase.id, text);
      setData(
        (prev) =>
          prev && {
            ...prev,
            phrases: prev.phrases.map((item) =>
              item.id === saved.id ? saved : item
            ),
          }
      );
      toast.success(t("agent-phrases-saved"));
    } catch {
      toast.error(t("agent-phrases-error"));
    }
  };

  const regenerate = async () => {
    try {
      setData(await regenerateAgentPhrases(agent.slug));
    } catch {
      toast.error(t("agent-phrases-error"));
    }
  };

  return (
    <Modal opened={opened} onClose={onClose} title={t("agent-phrases")} size="lg">
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          {t("agent-phrases-description")}
        </Text>
        {failed && !data && <Text size="sm">{t("agent-phrases-load-error")}</Text>}
        {!failed && !data && <Loader size="sm" />}
        {generating && (
          <Group gap="xs" wrap="nowrap">
            <Loader size="xs" />
            <Text size="sm">{t("agent-phrases-generating")}</Text>
          </Group>
        )}
        {data && data.phrases.length === 0 && !generating && (
          <Text size="sm">{t("agent-phrases-empty")}</Text>
        )}
        {data && data.phrases.length > 0 && (
          <>
            <SegmentedControl
              value={language}
              onChange={setLanguage}
              data={[
                { value: "es", label: t("spanish") },
                { value: "en", label: t("english") },
              ]}
            />
            {MOMENTS.map((moment) => (
              <Stack key={moment} gap={6}>
                <Text size="sm" fw={500}>
                  {t(`agent-phrases-${moment}`)}
                </Text>
                {data.phrases
                  .filter(
                    (phrase) =>
                      phrase.moment === moment && phrase.language === language
                  )
                  .map((phrase) => (
                    <PhraseRow
                      key={`${phrase.id}:${phrase.text}`}
                      phrase={phrase}
                      disabled={generating}
                      onPlay={play}
                      onSave={save}
                    />
                  ))}
              </Stack>
            ))}
            {!generating &&
              data.phrases.some((phrase) => !phrase.audio_url) && (
                <Text size="sm" c="red">
                  {t("agent-phrases-not-recorded")}
                </Text>
              )}
            <Text size="xs" c="dimmed">
              {t("agent-phrases-kept")}
            </Text>
          </>
        )}
        {data && (
          <Group>
            <Button
              variant="default"
              leftSection={<IconRefresh size={16} />}
              disabled={generating}
              onClick={regenerate}
            >
              {data.phrases.length > 0
                ? t("agent-phrases-regenerate")
                : t("agent-phrases-generate")}
            </Button>
          </Group>
        )}
      </Stack>
    </Modal>
  );
};

export const AgentPhrasesField = ({
  agent,
  voiceChanged,
}: {
  agent: TAgent;
  voiceChanged: boolean;
}) => {
  const { t } = useTranslation();
  const [opened, { open, close }] = useDisclosure(false);
  const hasVoice = Boolean(agent.default_voice_id);

  const help = () => {
    if (voiceChanged) return t("agent-phrases-save-voice");
    if (!hasVoice) return t("agent-phrases-no-voice");
    return t("agent-phrases-description");
  };

  return (
    <Stack gap={6}>
      <Text size="sm" fw={500}>
        {t("agent-phrases")}
      </Text>
      <Text size="xs" c="dimmed">
        {help()}
      </Text>
      <Group>
        <Button
          variant="default"
          size="sm"
          leftSection={<IconMessage size={16} />}
          disabled={!hasVoice || voiceChanged}
          onClick={open}
        >
          {t("agent-phrases-view")}
        </Button>
      </Group>
      <AgentPhrasesModal agent={agent} opened={opened} onClose={close} />
    </Stack>
  );
};
