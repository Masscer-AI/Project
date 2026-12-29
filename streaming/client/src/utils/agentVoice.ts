import i18n from "../i18next";
import { getAgentPhrases, type TAgentPhrase } from "../modules/apiCalls";
import { useLiveVoiceStore } from "../modules/liveVoiceStore";
import {
  getNotificationSoundSettings,
  playNotificationSound,
} from "./notificationSound";

const LOAD_WAIT_MS = 2000;
const TONES = { finish: "success", fail: "error" } as const;

const loading = new Map<string, Promise<TAgentPhrase[]>>();
const lastSaid = new Map<string, number>();
let speaking: Promise<void> = Promise.resolve();

export function loadAgentPhrases(agentSlug: string): void {
  loading.set(
    agentSlug,
    getAgentPhrases(agentSlug)
      .then(({ phrases }) => phrases)
      .catch(() => [])
  );
}

async function choosePhrase(
  agentSlug: string,
  moment: TAgentPhrase["moment"]
): Promise<TAgentPhrase | undefined> {
  if (!loading.has(agentSlug)) loadAgentPhrases(agentSlug);
  const phrases = await Promise.race([
    loading.get(agentSlug)!,
    new Promise<TAgentPhrase[]>((resolve) =>
      setTimeout(() => resolve([]), LOAD_WAIT_MS)
    ),
  ]);
  const language = i18n.language?.toLowerCase().startsWith("es") ? "es" : "en";
  const options = phrases.filter(
    (phrase) =>
      phrase.audio_url &&
      phrase.moment === moment &&
      phrase.language === language
  );
  const key = `${agentSlug}:${moment}`;
  const fresh = options.filter((phrase) => phrase.id !== lastSaid.get(key));
  const pool = fresh.length > 0 ? fresh : options;
  const phrase = pool[Math.floor(Math.random() * pool.length)];
  if (phrase) lastSaid.set(key, phrase.id);
  return phrase;
}

async function say(url: string, volume: number): Promise<void> {
  const audio = new Audio(url);
  audio.volume = volume;
  const over = new Promise<void>((resolve) => {
    audio.onpause = audio.onended = audio.onerror = () => resolve();
  });
  await audio.play();
  await over;
}

function playTone(moment: TAgentPhrase["moment"]) {
  if (moment !== "start") playNotificationSound(TONES[moment]);
}

export async function announceAgent(
  agentSlug: string | null | undefined,
  moment: TAgentPhrase["moment"]
): Promise<void> {
  const settings = getNotificationSoundSettings();
  if (!settings.activated) return;
  const inCall = useLiveVoiceStore.getState().phase !== "off";
  const phrase =
    agentSlug && settings.agent_voice && !inCall
      ? await choosePhrase(agentSlug, moment)
      : undefined;
  if (!phrase?.audio_url) {
    playTone(moment);
    return;
  }
  const url = phrase.audio_url;
  speaking = speaking
    .then(() => say(url, settings.agent_voice_volume))
    .catch(() => playTone(moment));
  await speaking;
}
