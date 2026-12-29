import React, { useEffect, useState, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import { useStore } from "../../modules/store";
import { AppPage } from "../../components/AppPage/AppPage";
import {
  getLiveVoiceOptions,
  getUser,
  TLiveVoiceOptions,
  updateUser,
} from "../../modules/apiCalls";
import {
  DEFAULT_NOTIFICATION_SETTINGS,
  previewNotificationSound,
  type TNotificationSettings,
} from "../../utils/notificationSound";
import {
  NOTIFICATION_TONE_CATALOG,
  type NotificationToneRef,
} from "../../utils/notificationTones";
import toast from "react-hot-toast";
import { useTranslation } from "react-i18next";
import i18n from "../../i18next";
import mermaid from "mermaid";
import { TPhoneNumber, TUserProfile } from "../../types/chatTypes";
import { debounce } from "../../modules/utils";

import {
  ActionIcon,
  Box,
  Button,
  Card,
  Divider,
  FileInput,
  Group,
  Modal,
  NativeSelect,
  PasswordInput,
  SegmentedControl,
  Slider,
  Stack,
  Switch,
  Tabs,
  Text,
  Textarea,
  TextInput,
} from "@mantine/core";
import { DatePickerInput } from "@mantine/dates";
import {
  IconAdjustments,
  IconDeviceFloppy,
  IconMoon,
  IconDeviceDesktop,
  IconPlus,
  IconSun,
  IconTrash,
  IconUpload,
  IconUser,
  IconUserCircle,
  IconVolume,
  IconPlayerPlay,
} from "@tabler/icons-react";
import { useIsFeatureEnabled } from "../../hooks/useFeatureFlag";
import {
  getDialCodeForIso,
  isoFromDialCode,
  normalizePhoneForWhatsapp,
  phoneCountrySelectData,
} from "../../utils/countryDialCodes";
import { PhoneCountrySelect } from "../../components/PhoneField/PhoneCountrySelect";

type SettingsTab = "user" | "preferences" | "notifications" | "profile";

function parseSettingsTab(raw: string | null): SettingsTab {
  if (raw === "preferences") return "preferences";
  if (raw === "notifications") return "notifications";
  if (raw === "profile") return "profile";
  return "user";
}

export default function SettingsPage() {
  const { user, setUser, startup } = useStore((s) => ({
    user: s.user,
    setUser: s.setUser,
    startup: s.startup,
  }));
  const { t } = useTranslation();
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab = parseSettingsTab(searchParams.get("tab"));
  const isLiveVoiceEnabled = useIsFeatureEnabled("live-voice-chat") === true;

  useEffect(() => {
    if (!user) {
      getUser().then((data: any) => setUser(data));
    }
  }, []);

  useEffect(() => {
    startup();
  }, [startup]);

  const setActiveTab = (value: string | null) => {
    if (!value) return;
    const next = new URLSearchParams(searchParams);
    if (value === "user") {
      next.delete("tab");
    } else {
      next.set("tab", value);
    }
    setSearchParams(next, { replace: true });
  };

  return (
    <AppPage title={t("settings")}>
        <Box px="md" w="100%" maw="42rem" mx="auto">
          <Tabs value={activeTab} onChange={setActiveTab}>
            <Tabs.List mb="md">
              <Tabs.Tab value="user" leftSection={<IconUser size={16} />}>
                {t("user")}
              </Tabs.Tab>
              <Tabs.Tab
                value="preferences"
                leftSection={<IconAdjustments size={16} />}
              >
                {t("preferences")}
              </Tabs.Tab>
              <Tabs.Tab
                value="notifications"
                leftSection={<IconVolume size={16} />}
              >
                {t("notification-sounds")}
              </Tabs.Tab>
              <Tabs.Tab
                value="profile"
                leftSection={<IconUserCircle size={16} />}
              >
                {t("profile")}
              </Tabs.Tab>
            </Tabs.List>
            <Tabs.Panel value="user">
              <UserSection />
            </Tabs.Panel>
            <Tabs.Panel value="preferences">
              <Stack gap="md">
                <PreferencesSection />
                {isLiveVoiceEnabled && <LiveVoiceSection />}
              </Stack>
            </Tabs.Panel>
            <Tabs.Panel value="notifications">
              <NotificationSoundsSection />
            </Tabs.Panel>
            <Tabs.Panel value="profile">
              <ProfileSection />
            </Tabs.Panel>
          </Tabs>
        </Box>
    </AppPage>
  );
}

const UserSection = () => {
  const { t } = useTranslation();
  const { user, setUser } = useStore((s) => ({
    user: s.user,
    setUser: s.setUser,
  }));

  const [username, setUsername] = useState(user?.username || "");
  const [email, setEmail] = useState(user?.email || "");
  const [passwordModalOpen, setPasswordModalOpen] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  useEffect(() => {
    if (user) {
      setUsername(user.username || "");
      setEmail(user.email || "");
    }
  }, [user]);

  const handleSave = async () => {
    try {
      await updateUser({ username, email });
      toast.success(t("user-updated"));
      setUser({ ...user, username, email });
    } catch (e: any) {
      toast.error(t(e.response?.data?.error || "an-error-occurred"));
    }
  };

  const handleChangePassword = async () => {
    if (newPassword.length < 8) {
      toast.error(t("password-min-length"));
      return;
    }
    if (newPassword !== confirmPassword) {
      toast.error(t("passwords-do-not-match"));
      return;
    }
    try {
      await updateUser({
        username: user?.username || username,
        email: user?.email || email,
        current_password: currentPassword,
        new_password: newPassword,
      });
      toast.success(t("password-updated"));
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordModalOpen(false);
    } catch (e: any) {
      toast.error(t(e.response?.data?.error || "an-error-occurred"));
    }
  };

  const isDirty =
    username !== (user?.username || "") || email !== (user?.email || "");

  const isPasswordReady =
    currentPassword.length > 0 &&
    newPassword.length >= 8 &&
    newPassword === confirmPassword;

  return (
    <Card withBorder p="lg">
      <Stack gap="sm">
        <TextInput
          label={t("username")}
          value={username}
          onChange={(e) => setUsername(e.currentTarget.value)}
        />
        <TextInput
          label={t("email")}
          type="email"
          value={email}
          onChange={(e) => setEmail(e.currentTarget.value)}
        />
        <Group justify="flex-end">
          <Button variant="subtle" size="xs" onClick={() => setPasswordModalOpen(true)}>
            {t("change-password")}
          </Button>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            onClick={handleSave}
            disabled={!isDirty}
          >
            {t("save")}
          </Button>
        </Group>

        <Modal
          opened={passwordModalOpen}
          onClose={() => setPasswordModalOpen(false)}
          title={t("change-password")}
          centered
        >
          <Stack gap="sm">
            <PasswordInput
              label={t("current-password")}
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.currentTarget.value)}
            />
            <PasswordInput
              label={t("new-password")}
              value={newPassword}
              onChange={(e) => setNewPassword(e.currentTarget.value)}
              description={t("password-min-length")}
            />
            <PasswordInput
              label={t("confirm-password")}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.currentTarget.value)}
              error={
                confirmPassword.length > 0 && newPassword !== confirmPassword
                  ? t("passwords-do-not-match")
                  : undefined
              }
            />
            <Group justify="flex-end" mt="sm">
              <Button
                onClick={handleChangePassword}
                disabled={!isPasswordReady}
              >
                {t("change-password")}
              </Button>
            </Group>
          </Stack>
        </Modal>
      </Stack>
    </Card>
  );
};

const MERMAID_THEMES = ["dark", "forest", "neutral", "base", "light"];

const PreferencesSection = () => {
  const { t } = useTranslation();
  const { userPreferences, setPreferences, theming, setTheming } = useStore(
    (s) => ({
      userPreferences: s.userPreferences,
      setPreferences: s.setPreferences,
      theming: s.theming,
      setTheming: s.setTheming,
    })
  );

  const debouncedSetOpacity = debounce((opacity: number) => {
    setPreferences({ background_image_opacity: opacity });
  }, 500);

  const currentLang = i18n.language || "en";

  const setLanguage = (lng: string) => {
    i18n.changeLanguage(lng);
    localStorage.setItem("language", lng);
  };

  return (
    <Card withBorder p="lg">
      <Stack gap="md">
        {}
        <NativeSelect
          label={t("language")}
          value={currentLang}
          onChange={(e) => setLanguage(e.currentTarget.value)}
          data={[
            { value: "en", label: "English" },
            { value: "es", label: "Español" },
          ]}
        />

        {}
        <div>
          <Text size="sm" fw={500} mb={4}>
            {t("theme")}
          </Text>
          <SegmentedControl
            value={userPreferences.theme || "dark"}
            onChange={(val) =>
              setPreferences({ theme: val as "light" | "dark" | "system" })
            }
            data={[
              {
                value: "light",
                label: (
                  <Group gap={6} wrap="nowrap">
                    <IconSun size={14} /> {t("light")}
                  </Group>
                ),
              },
              {
                value: "dark",
                label: (
                  <Group gap={6} wrap="nowrap">
                    <IconMoon size={14} /> {t("dark")}
                  </Group>
                ),
              },
              {
                value: "system",
                label: (
                  <Group gap={6} wrap="nowrap">
                    <IconDeviceDesktop size={14} /> {t("system")}
                  </Group>
                ),
              },
            ]}
            fullWidth
          />
        </div>

        {}
        <div>
          <Text size="sm" fw={500} mb={4}>
            {t("chat-background-image")}
          </Text>
          <ImageInput
            onResult={(result) =>
              setPreferences({ background_image_source: result })
            }
          />
          <Text size="sm" fw={500} mt="sm" mb={4}>
            {t("opacity-chat-background-image")}
          </Text>
          <Slider
            defaultValue={userPreferences.background_image_opacity ?? 0.5}
            min={0}
            max={1}
            step={0.01}
            onChangeEnd={debouncedSetOpacity}
            label={(v) => `${Math.round(v * 100)}%`}
          />
        </div>

        {}
        <div>
          <Text size="sm" fw={500} mb={4}>
            {t("mermaid-theme")}
          </Text>
          <Text size="xs" c="dimmed" mb="xs">
            {t("mermaid-theme-description")}
          </Text>
          <SegmentedControl
            value={theming.mermaid || "dark"}
            onChange={(val) => setTheming({ mermaid: val as any })}
            data={MERMAID_THEMES.map((th) => ({
              value: th,
              label: th.charAt(0).toUpperCase() + th.slice(1),
            }))}
            fullWidth
          />
          <MermaidPreview />
        </div>
      </Stack>
    </Card>
  );
};

const LiveVoiceSection = () => {
  const { t } = useTranslation();
  const { userPreferences, setPreferences } = useStore((s) => ({
    userPreferences: s.userPreferences,
    setPreferences: s.setPreferences,
  }));
  const [options, setOptions] = useState<TLiveVoiceOptions | null>(null);

  useEffect(() => {
    getLiveVoiceOptions()
      .then((loaded) => setOptions(loaded ?? null))
      .catch(() => setOptions(null));
  }, []);

  if (!options) return null;

  return (
    <Card withBorder p="lg">
      <Stack gap="md">
        <div>
          <Text fw={600}>{t("live-voice-settings-title")}</Text>
          <Text size="sm" c="dimmed">
            {t("live-voice-settings-description")}
          </Text>
        </div>
        <NativeSelect
          label={t("live-voice-voice")}
          description={t("live-voice-voice-description")}
          value={userPreferences.live_voice || ""}
          onChange={(e) => setPreferences({ live_voice: e.currentTarget.value })}
          data={options.voices.map((voice) => ({
            value: voice.id === options.default_voice ? "" : voice.id,
            label:
              voice.accent && voice.gender
                ? `${voice.name} · ${t(`live-voice-accent-${voice.accent}`)}, ${t(`live-voice-gender-${voice.gender}`)}`
                : voice.name,
          }))}
        />
        <NativeSelect
          label={t("live-voice-model")}
          description={t("live-voice-model-description")}
          value={userPreferences.live_model || ""}
          onChange={(e) => setPreferences({ live_model: e.currentTarget.value })}
          data={options.models.map((model) => ({
            value: model.id === options.default_model ? "" : model.id,
            label: model.video
              ? t("live-voice-model-with-video", { name: model.name })
              : model.name,
          }))}
        />
      </Stack>
    </Card>
  );
};

const NotificationSoundsSection = () => {
  const { t } = useTranslation();
  const { userPreferences, setPreferences } = useStore((s) => ({
    userPreferences: s.userPreferences,
    setPreferences: s.setPreferences,
  }));

  const settings: TNotificationSettings = {
    ...DEFAULT_NOTIFICATION_SETTINGS,
    ...(userPreferences.notification_settings ?? {}),
  };

  const updateNotificationSettings = (
    patch: Partial<TNotificationSettings>
  ) => {
    setPreferences({
      notification_settings: {
        ...settings,
        ...patch,
      },
    });
  };

  const toneOptions = NOTIFICATION_TONE_CATALOG.map((tone) => ({
    value: tone.ref,
    label: t(tone.labelKey),
  }));

  const preview = (kind: "success" | "error") => {
    previewNotificationSound(kind, settings);
  };

  return (
    <Card withBorder p="lg">
      <Stack gap="md">
        <Switch
          label={t("notification-sounds-enabled")}
          description={t("notification-sounds-enabled-description")}
          checked={settings.activated}
          onChange={(e) =>
            updateNotificationSettings({ activated: e.currentTarget.checked })
          }
        />

        <div>
          <Text size="sm" fw={500} mb={4}>
            {t("notification-sounds-volume")}
          </Text>
          <Slider
            value={settings.volume}
            min={0}
            max={1}
            step={0.01}
            disabled={!settings.activated}
            onChangeEnd={(volume) => updateNotificationSettings({ volume })}
            label={(v) => `${Math.round(v * 100)}%`}
          />
        </div>

        <NativeSelect
          label={t("notification-sounds-success-tone")}
          description={t("notification-sounds-tone-description")}
          value={settings.success_tone_ref}
          disabled={!settings.activated}
          onChange={(e) => {
            const success_tone_ref = e.currentTarget
              .value as NotificationToneRef;
            updateNotificationSettings({ success_tone_ref });
            previewNotificationSound("success", {
              ...settings,
              success_tone_ref,
            });
          }}
          data={toneOptions}
        />

        <NativeSelect
          label={t("notification-sounds-failure-tone")}
          description={t("notification-sounds-tone-description")}
          value={settings.failure_tone_ref}
          disabled={!settings.activated}
          onChange={(e) => {
            const failure_tone_ref = e.currentTarget
              .value as NotificationToneRef;
            updateNotificationSettings({ failure_tone_ref });
            previewNotificationSound("error", {
              ...settings,
              failure_tone_ref,
            });
          }}
          data={toneOptions}
        />

        <Switch
          label={t("agent-voice-enabled")}
          description={t("agent-voice-enabled-description")}
          checked={settings.agent_voice}
          disabled={!settings.activated}
          onChange={(e) =>
            updateNotificationSettings({ agent_voice: e.currentTarget.checked })
          }
        />

        <div>
          <Text size="sm" fw={500} mb={4}>
            {t("agent-voice-volume")}
          </Text>
          <Slider
            key={settings.agent_voice_volume}
            defaultValue={settings.agent_voice_volume}
            min={0}
            max={1}
            step={0.01}
            disabled={!settings.activated || !settings.agent_voice}
            onChangeEnd={(agent_voice_volume) =>
              updateNotificationSettings({ agent_voice_volume })
            }
            label={(v) => `${Math.round(v * 100)}%`}
          />
        </div>

        <Group gap="sm">
          <Button
            variant="light"
            size="xs"
            leftSection={<IconPlayerPlay size={14} />}
            disabled={!settings.activated || settings.volume <= 0}
            onClick={() => preview("success")}
          >
            {t("notification-sounds-preview-success")}
          </Button>
          <Button
            variant="light"
            size="xs"
            color="red"
            leftSection={<IconPlayerPlay size={14} />}
            disabled={!settings.activated || settings.volume <= 0}
            onClick={() => preview("error")}
          >
            {t("notification-sounds-preview-failure")}
          </Button>
        </Group>
      </Stack>
    </Card>
  );
};

const ImageInput = ({ onResult }: { onResult: (b64: string) => void }) => {
  const handleFile = (file: File | null) => {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      toast.error("Please select a valid image file.");
      return;
    }
    const reader = new FileReader();
    reader.onloadend = () => onResult(reader.result as string);
    reader.readAsDataURL(file);
  };

  const { t } = useTranslation();

  return (
    <FileInput
      placeholder={t("upload-image")}
      accept="image/*"
      onChange={handleFile}
      leftSection={<IconUpload size={16} />}
    />
  );
};

const exampleCode = `graph TD; A-->B; A-->C; B-->D; C-->D;`;
const makeThemeCode = (theme: string) =>
  `%%{init: {'theme':'${theme}'}}%%\n${exampleCode}`;

const MermaidPreview = () => {
  const preRef = useRef<HTMLPreElement>(null);
  const { theming } = useStore((s) => ({ theming: s.theming }));

  useEffect(() => {
    mermaid.initialize({ startOnLoad: true, look: "classic" });
  }, []);

  useEffect(() => {
    if (preRef.current) {
      preRef.current.removeAttribute("data-processed");
      mermaid.run();
    }
  }, [theming.mermaid]);

  return (
    <Box mt="sm" style={{ display: "flex", justifyContent: "center" }}>
      <pre ref={preRef} className="mermaid">
        {makeThemeCode(theming.mermaid)}
      </pre>
    </Box>
  );
};

const emptyPhoneNumber = (): TPhoneNumber => ({
  country_code: "",
  number: "",
  is_default: false,
});

const COUNTRY_SELECT_OPTIONS = phoneCountrySelectData();

const ProfileSection = () => {
  const { t } = useTranslation();
  const { user, setUser } = useStore((s) => ({
    user: s.user,
    setUser: s.setUser,
  }));

  const [profile, setProfile] = useState<Partial<TUserProfile>>(
    user?.profile || {}
  );
  const [phoneNumbers, setPhoneNumbers] = useState<TPhoneNumber[]>(
    user?.profile?.phone_numbers || []
  );
  const [phoneIsos, setPhoneIsos] = useState<(string | null)[]>(
    (user?.profile?.phone_numbers || []).map((p) =>
      isoFromDialCode(p.country_code)
    )
  );
  const [saving, setSaving] = useState(false);
  const [isDirty, setIsDirty] = useState(false);
  const isDirtyRef = useRef(false);
  const phoneNumbersRef = useRef(phoneNumbers);
  phoneNumbersRef.current = phoneNumbers;

  useEffect(() => {
    isDirtyRef.current = isDirty;
  }, [isDirty]);

  useEffect(() => {
    if (!user?.profile || isDirtyRef.current) return;
    const phones = user.profile.phone_numbers || [];
    setProfile({
      ...user.profile,
      phone_numbers: phones,
    });
    setPhoneNumbers(phones);
    setPhoneIsos(phones.map((p) => isoFromDialCode(p.country_code)));
  }, [user]);

  const updateField = (key: string, value: any) => {
    setProfile((prev) => ({ ...prev, [key]: value }));
    setIsDirty(true);
  };

  const updatePhoneAt = (index: number, patch: Partial<TPhoneNumber>) => {
    setPhoneNumbers((prev) => {
      const next = prev.map((phone, i) => {
        if (i !== index) {
          if (patch.is_default === true) {
            return { ...phone, is_default: false };
          }
          return phone;
        }
        return { ...phone, ...patch };
      });
      phoneNumbersRef.current = next;
      return next;
    });
    setIsDirty(true);
  };

  const setPhoneCountry = (index: number, iso: string | null) => {
    setPhoneIsos((prev) => {
      const next = [...prev];
      while (next.length <= index) next.push(null);
      next[index] = iso;
      return next;
    });
    updatePhoneAt(index, {
      country_code: iso ? getDialCodeForIso(iso) : "",
      ...(iso
        ? normalizePhoneForWhatsapp(
            getDialCodeForIso(iso),
            phoneNumbersRef.current[index]?.number || ""
          )
        : {}),
    });
  };

  const addPhoneNumber = () => {
    setPhoneNumbers((prev) => {
      const next = [...prev, emptyPhoneNumber()];
      if (next.length === 1) {
        next[0] = { ...next[0], is_default: true };
      }
      phoneNumbersRef.current = next;
      return next;
    });
    setPhoneIsos((prev) => [...prev, null]);
    setIsDirty(true);
  };

  const removePhoneAt = (index: number) => {
    setPhoneNumbers((prev) => {
      const next = prev.filter((_, i) => i !== index);
      if (next.length > 0 && !next.some((p) => p.is_default)) {
        next[0] = { ...next[0], is_default: true };
      }
      phoneNumbersRef.current = next;
      return next;
    });
    setPhoneIsos((prev) => prev.filter((_, i) => i !== index));
    setIsDirty(true);
  };

  const handleSave = async () => {
    if (!user) return;
    setSaving(true);
    try {
      const cleanedPhones = phoneNumbersRef.current
        .map((p) => {
          const normalized = normalizePhoneForWhatsapp(
            p.country_code || "",
            p.number || ""
          );
          return {
            country_code: normalized.country_code,
            number: normalized.number,
            is_default: Boolean(p.is_default),
          };
        })
        .filter((p) => p.country_code && p.number);

      const payloadProfile: Record<string, unknown> = {
        name: profile.name || "",
        bio: profile.bio || "",
        sex: profile.sex || "",
        birthday: profile.birthday ? profile.birthday : null,
        avatar_url: profile.avatar_url || "",
        phone_numbers: cleanedPhones,
      };

      const response = await updateUser({
        username: user.username,
        email: user.email,
        profile: payloadProfile as unknown as TUserProfile,
      });
      toast.success(t("user-updated"));
      isDirtyRef.current = false;
      setIsDirty(false);
      if (response?.user) {
        setUser(response.user);
      } else {
        setUser(await getUser());
      }
    } catch (e: any) {
      const details = e.response?.data?.details;
      const phoneError = details?.phone_numbers;
      if (phoneError) {
        const msg = Array.isArray(phoneError)
          ? typeof phoneError[0] === "string"
            ? phoneError[0]
            : JSON.stringify(phoneError[0])
          : String(phoneError);
        toast.error(t(msg));
      } else {
        toast.error(t(e.response?.data?.error || "an-error-occurred"));
      }
    } finally {
      setSaving(false);
    }
  };

  const handleAvatarChange = (file: File | null) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onloadend = () => updateField("avatar_url", reader.result as string);
    reader.readAsDataURL(file);
  };

  return (
    <Card withBorder p="lg">
      <Text size="sm" c="dimmed" mb="md">
        {t("profile-helptext")}
      </Text>

      <Stack gap="sm">
        <TextInput
          label={t("name")}
          value={profile.name || ""}
          onChange={(e) => updateField("name", e.currentTarget.value)}
        />
        <DatePickerInput
          label={t("birthday")}
          value={profile.birthday ? new Date(profile.birthday) : null}
          onChange={(val: any) => {
            if (!val) {
              updateField("birthday", "");
              return;
            }
            const d = val instanceof Date ? val : new Date(val);
            updateField("birthday", d.toISOString().split("T")[0]);
          }}
          clearable
        />
        <TextInput
          label={t("sex")}
          value={profile.sex || ""}
          onChange={(e) => updateField("sex", e.currentTarget.value)}
        />
        <Textarea
          label={t("bio")}
          value={profile.bio || ""}
          onChange={(e) => updateField("bio", e.currentTarget.value)}
          minRows={3}
          autosize
        />
        <div>
          <Text size="sm" fw={500} mb={4}>
            {t("avatar")}
          </Text>
          <Group gap="sm" align="center">
            {profile.avatar_url && (
              <img
                src={profile.avatar_url}
                alt="avatar"
                style={{
                  width: 48,
                  height: 48,
                  borderRadius: "50%",
                  objectFit: "cover",
                }}
              />
            )}
            <FileInput
              placeholder={t("upload-image")}
              accept="image/*"
              onChange={handleAvatarChange}
              leftSection={<IconUpload size={16} />}
              style={{ flex: 1 }}
            />
          </Group>
        </div>

        <Divider my="xs" />

        <div>
          <Text size="sm" fw={500}>
            {t("phone-numbers")}
          </Text>
          <Text size="xs" c="dimmed" mb="sm">
            {t("phone-numbers-helptext")}
          </Text>

          <Stack gap="sm">
            {phoneNumbers.length === 0 && (
              <Text size="sm" c="dimmed">
                {t("phone-numbers-empty")}
              </Text>
            )}
            {phoneNumbers.map((phone, index) => (
              <Box
                key={index}
                p="sm"
                style={{
                  border: "1px solid var(--mantine-color-dark-4)",
                  borderRadius: "var(--mantine-radius-default)",
                }}
              >
                <Stack gap="sm">
                  <PhoneCountrySelect
                    label={t("phone-country")}
                    placeholder={t("phone-country-placeholder")}
                    data={COUNTRY_SELECT_OPTIONS}
                    value={phoneIsos[index] || null}
                    onChange={(val) => setPhoneCountry(index, val)}
                    nothingFoundMessage={t("phone-country-not-found")}
                    comboboxProps={{ withinPortal: true }}
                  />
                  <TextInput
                    label={t("phone-number")}
                    placeholder="5512345678"
                    description={
                      phone.country_code
                        ? `+${phone.country_code}`
                        : t("phone-number-pick-country-first")
                    }
                    value={phone.number}
                    onChange={(e) => {
                      const val = e.currentTarget.value.replace(/\D/g, "");
                      updatePhoneAt(index, { number: val });
                    }}
                    onBlur={() => {
                      const normalized = normalizePhoneForWhatsapp(
                        phone.country_code || "",
                        phone.number || ""
                      );
                      updatePhoneAt(index, normalized);
                    }}
                  />
                  <Group justify="space-between" align="center" wrap="nowrap">
                    <Switch
                      label={t("phone-default")}
                      checked={Boolean(phone.is_default)}
                      onChange={(e) =>
                        updatePhoneAt(index, {
                          is_default: e.currentTarget.checked,
                        })
                      }
                    />
                    <ActionIcon
                      variant="subtle"
                      color="gray"
                      onClick={() => removePhoneAt(index)}
                      aria-label={t("phone-remove")}
                    >
                      <IconTrash size={16} />
                    </ActionIcon>
                  </Group>
                </Stack>
              </Box>
            ))}
            <Group>
              <Button
                variant="default"
                size="xs"
                leftSection={<IconPlus size={14} />}
                onClick={addPhoneNumber}
                disabled={phoneNumbers.length >= 10}
              >
                {t("phone-add")}
              </Button>
            </Group>
          </Stack>
        </div>

        <Group justify="flex-end" mt="xs">
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            onClick={handleSave}
            loading={saving}
            disabled={!isDirty}
          >
            {t("save-profile")}
          </Button>
        </Group>
      </Stack>
    </Card>
  );
};
