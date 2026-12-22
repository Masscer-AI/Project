import React, { useState, useEffect, useRef } from "react";
import { useStore } from "../../modules/store";
import { TAgent } from "../../types/agents";
import {
  Modal,
  Button,
  ActionIcon,
  TextInput,
  Textarea,
  NativeSelect,
  Select,
  MultiSelect,
  Slider,
  Group,
  Stack,
  Text,
  Title,
  Badge,
  Card,
  Checkbox,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { createLLM, deleteLLM, updateAgent, regenerateAgentDescription, makeAuthenticatedRequest, getUserOrganizations, getOrganizationRoles, getVoices, getLiveVoiceOptions, TLiveVoiceOptions, previewVoice, isLockedMasscerAgent, isPlatformAssistant, isComplianceAssistant, restartComplianceConversation } from "../../modules/apiCalls";
import { TConversation } from "../../types";
import { useNavigate } from "react-router-dom";
import toast from "react-hot-toast";
import { useTranslation } from "react-i18next";
import { useIsFeatureEnabled } from "../../hooks/useFeatureFlag";
import type { TVoiceCatalogEntry } from "../../types/agents";
import { useLocalizedToolName } from "../../utils/localizedToolName";
import { AgentIcon, AGENT_ICON_NAMES, DEFAULT_AGENT_ICON } from "../AgentIcon/AgentIcon";
import { agentsInChatSelectionOrder } from "../../modules/agentSelection";
import { AppHeader } from "../AppHeader/AppHeader";
import { ToolsSelectorModal } from "../ToolsSelectorModal/ToolsSelectorModal";
import {
  IconSparkles,
  IconPlus,
  IconSettings,
  IconTrash,
  IconDeviceFloppy,
  IconPlayerStopFilled,
  IconVolume,
  IconX,
  IconAdjustments,
  IconRefresh,
  IconArrowLeft,
} from "@tabler/icons-react";

export type AgentsModalControls = {
  opened: boolean;
  onOpen: () => void;
  onClose: () => void;
};

export const ChatHeader = ({
  right,
  agentsModal,
  hideAgents = false,
  showAgents = true,
  onComplianceRestarted,
}: {
  right?: React.ReactNode;
  agentsModal?: AgentsModalControls;
  hideAgents?: boolean;
  showAgents?: boolean;
  onComplianceRestarted?: (conversation: TConversation) => void;
}) => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [restartOpened, { open: openRestart, close: closeRestart }] =
    useDisclosure(false);
  const [restarting, setRestarting] = useState(false);

  const handleRestartCompliance = async () => {
    setRestarting(true);
    try {
      const conversation = await restartComplianceConversation();
      closeRestart();
      onComplianceRestarted?.(conversation);
      toast.success(t("compliance-restart-success"));
    } catch (error) {
      console.error("Error restarting compliance conversation:", error);
      toast.error(t("compliance-restart-error"));
    } finally {
      setRestarting(false);
    }
  };

  return (
    <AppHeader
      flush
      right={
        <section className="min-w-0 flex-1 md:flex-shrink-0 md:ml-auto overflow-hidden text-right md:text-right">
          {right && right}
        </section>
      }
    >
        {!hideAgents && showAgents && (
          <AgentsModal
            opened={agentsModal?.opened}
            onOpen={agentsModal?.onOpen}
            onClose={agentsModal?.onClose}
          />
        )}
        {hideAgents && (
          <Group gap="xs" wrap="nowrap">
            <Tooltip label={t("compliance-back-to-hub")}>
              <ActionIcon
                variant="subtle"
                color="gray"
                size="sm"
                aria-label={t("compliance-back-to-hub")}
                onClick={() => navigate("/compliance")}
              >
                <IconArrowLeft size={16} />
              </ActionIcon>
            </Tooltip>
            <Badge size="sm" color="violet" variant="light">
              {t("compliance-assistant-badge")}
            </Badge>
            <Tooltip label={t("compliance-restart")}>
              <ActionIcon
                variant="subtle"
                color="gray"
                size="sm"
                aria-label={t("compliance-restart")}
                onClick={openRestart}
              >
                <IconRefresh size={16} />
              </ActionIcon>
            </Tooltip>
            <Modal
              opened={restartOpened}
              onClose={closeRestart}
              title={t("compliance-restart-confirm-title")}
              centered
            >
              <Stack gap="md">
                <Text size="sm">{t("compliance-restart-confirm-description")}</Text>
                <Group justify="flex-end">
                  <Button variant="default" onClick={closeRestart} disabled={restarting}>
                    {t("cancel")}
                  </Button>
                  <Button onClick={handleRestartCompliance} loading={restarting}>
                    {t("compliance-restart")}
                  </Button>
                </Group>
              </Stack>
            </Modal>
          </Group>
        )}
    </AppHeader>
  );
};

type TAgentComponentProps = {
  agent: TAgent;
};

const AgentComponent = ({ agent }: TAgentComponentProps) => {
  const {
    toggleAgentSelected,
    setChatSelectedAgentSlugs,
    updateSingleAgent,
    chatState,
    removeAgent,
    user,
    agents,
  } = useStore((state) => ({
    toggleAgentSelected: state.toggleAgentSelected,
    setChatSelectedAgentSlugs: state.setChatSelectedAgentSlugs,
    updateSingleAgent: state.updateSingleAgent,
    chatState: state.chatState,
    removeAgent: state.removeAgent,
    user: state.user,
    agents: state.agents,
  }));

  const { t } = useTranslation();
  const [configOpened, { open: openConfig, close: closeConfig }] = useDisclosure(false);
  const canManageAgents = useIsFeatureEnabled("edit-organization-agent");
  const isMultiAgentEnabled = useIsFeatureEnabled("multi-agent-chat");

  const onSave = async (updatedAgent: TAgent) => {
    try {
      const saved = await updateAgent(updatedAgent.slug, updatedAgent);
      closeConfig();
      toast.success(t("agent-updated"));
      updateSingleAgent(saved as TAgent);
    } catch (e) {
      console.log(e, "error while updating agent");
      toast.error(t("an-error-occurred"));
    }
  };

  const [confirmDelete, setConfirmDelete] = useState(false);

  const handleDelete = () => {
    if (!confirmDelete) {
      setConfirmDelete(true);
      return;
    }
    removeAgent(agent.slug);
    setConfirmDelete(false);
  };

  const isSelected = chatState.selectedAgents.indexOf(agent.slug) !== -1;
  const selectionIndex = chatState.selectedAgents.indexOf(agent.slug);

  const isLockedAgent = isLockedMasscerAgent(agent);
  const hasLockedSelected = chatState.selectedAgents.some((slug) => {
    const a = agents.find((x) => x.slug === slug);
    return a != null && isLockedMasscerAgent(a);
  });
  const isPersonalAgent = agent.organization === null || agent.organization === undefined;
  const isOwnAgent = user && agent.user === user.id;
  const canEditDelete =
    !isLockedAgent &&
    ((isPersonalAgent && isOwnAgent) || (canManageAgents && !isPersonalAgent));

  const handleAgentSelect = () => {
    if (isLockedAgent) {
      setChatSelectedAgentSlugs([agent.slug]);
      return;
    }
    if (isMultiAgentEnabled) {
      const hasLocked = chatState.selectedAgents.some((slug) => {
        const a = useStore.getState().agents.find((x) => x.slug === slug);
        return a != null && isLockedMasscerAgent(a);
      });
      if (hasLocked) {
        setChatSelectedAgentSlugs([agent.slug]);
      } else {
        toggleAgentSelected(agent.slug);
      }
    } else if (!isSelected) {
      setChatSelectedAgentSlugs([agent.slug]);
    }
  };

  return (
    <>
      <Card
        shadow="sm"
        padding="sm"
        radius="md"
        withBorder
        w={300}
        style={{
          backgroundColor: isSelected ? "var(--mantine-color-violet-light)" : undefined,
          borderColor: isSelected ? "var(--mantine-color-violet-6)" : undefined,
          cursor: "pointer",
        }}
      >
        <Group gap="sm" onClick={handleAgentSelect} wrap="nowrap">
          {isMultiAgentEnabled && !isLockedAgent && !hasLockedSelected && (
            <div style={{ position: "relative" }}>
              <Checkbox
                checked={isSelected}
                onChange={() => {}}
                color="violet"
                size="md"
                styles={{
                  input: { cursor: "pointer" },
                }}
              />
              {isSelected && (
                <Badge
                  size="xs"
                  circle
                  color="violet"
                  style={{
                    position: "absolute",
                    top: -6,
                    right: -6,
                    zIndex: 1,
                    pointerEvents: "none",
                  }}
                >
                  {selectionIndex + 1}
                </Badge>
              )}
            </div>
          )}
          <Group gap="xs" wrap="nowrap" style={{ flex: 1, minWidth: 0 }}>
            <AgentIcon name={agent.icon} size={18} style={{ flexShrink: 0 }} />
            <Text fw={500} truncate>
              {agent.name}
            </Text>
          </Group>
          {isPlatformAssistant(agent) && (
            <Badge size="sm" color="violet" variant="light">
              {t("platform-assistant-badge")}
            </Badge>
          )}
          {isComplianceAssistant(agent) && (
            <Badge size="sm" color="violet" variant="light">
              {t("compliance-assistant-badge")}
            </Badge>
          )}
        </Group>

        {canEditDelete && (
          <Group gap="xs" mt="sm">
            <Tooltip label={t("settings") || "Settings"}>
              <ActionIcon variant="light" onClick={openConfig}>
                <IconSettings size={18} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label={confirmDelete ? t("sure?") : t("delete")}>
              <ActionIcon
                variant="light"
                color={confirmDelete ? "red" : "gray"}
                onClick={handleDelete}
                onMouseLeave={() => setConfirmDelete(false)}
              >
                {confirmDelete ? <IconX size={18} /> : <IconTrash size={18} />}
              </ActionIcon>
            </Tooltip>
          </Group>
        )}
      </Card>

      <Modal
        opened={configOpened}
        onClose={closeConfig}
        title={
          <Group gap="xs">
            <AgentIcon name={agent.icon} size={20} />
            <Title order={4}>{agent.name}</Title>
          </Group>
        }
        size="lg"
        centered
        overlayProps={{ backgroundOpacity: 0.55, blur: 3 }}
      >
        <AgentConfigForm agent={agent} onSave={onSave} onDelete={closeConfig} />
      </Modal>
    </>
  );
};

type TAgentConfigProps = {
  agent: TAgent;
  onSave: (agent: TAgent) => void;
  onDelete: () => void;
};

const AgentConfigForm = ({ agent, onSave, onDelete }: TAgentConfigProps) => {
  const { models, removeAgent, user, fetchAgents, updateSingleAgent } = useStore((state) => ({
    models: state.models,
    removeAgent: state.removeAgent,
    user: state.user,
    fetchAgents: state.fetchAgents,
    updateSingleAgent: state.updateSingleAgent,
  }));

  const { t } = useTranslation();
  const canManageAgents = useIsFeatureEnabled("edit-organization-agent");
  const canAddLlm = useIsFeatureEnabled("manage-llm");
  const canSetOwnership = useIsFeatureEnabled("set-agent-ownership");
  const isLiveVoiceEnabled = useIsFeatureEnabled("live-voice-chat");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [regeneratingDescription, setRegeneratingDescription] = useState(false);
  const [addLlmOpened, { open: openAddLlm, close: closeAddLlm }] = useDisclosure(false);
  const [deleteLlmOpened, { open: openDeleteLlm, close: closeDeleteLlm }] = useDisclosure(false);
  const [userOrgs, setUserOrgs] = useState<{ id: string; name: string; is_owner?: boolean }[]>([]);
  const [ownership, setOwnership] = useState<string>(
    agent.organization ? agent.organization : "personal"
  );

  const [accessMode, setAccessMode] = useState<"org_all" | "org_roles">(
    agent.access_mode === "org_roles" ? "org_roles" : "org_all"
  );
  const [orgRoles, setOrgRoles] = useState<{ value: string; label: string }[]>([]);
  const [allowedRoleIds, setAllowedRoleIds] = useState<string[]>(
    (agent.allowed_roles || []).map((r) => r.id)
  );

  useEffect(() => {
    if (!canSetOwnership) return;
    getUserOrganizations()
      .then((orgs) => setUserOrgs(orgs))
      .catch(() => setUserOrgs([]));
  }, [canSetOwnership]);

  useEffect(() => {
    const orgId = ownership !== "personal" ? ownership : agent.organization || null;
    if (!orgId || orgId === "personal") {
      setOrgRoles([]);
      setAllowedRoleIds([]);
      setAccessMode("org_all");
      return;
    }
    getOrganizationRoles(orgId)
      .then((roles) => {
        const opts = (roles || [])
          .filter((r) => r.enabled)
          .map((r) => ({ value: r.id, label: r.name }));
        setOrgRoles(opts);
        setAllowedRoleIds((prev) => prev.filter((id) => opts.some((o) => o.value === id)));
      })
      .catch(() => {
        setOrgRoles([]);
      });
  }, [ownership, agent.organization]);

  const [formState, setFormState] = useState({
    name: agent.name || "",
    icon: agent.icon || DEFAULT_AGENT_ICON,
    default_voice_id: agent.default_voice_id ?? null,
    default: agent.default || false,
    max_tokens: agent.max_tokens || 1000,
    act_as: agent.act_as || "",
    description: agent.description || "",
    system_prompt: agent.system_prompt || "",
    conversation_title_prompt: agent.conversation_title_prompt || "",
    pre_approved_tools: agent.pre_approved_tools || [],
    reasoning_level: agent.reasoning_level || "",
    live_model: agent.live_model || "",
    live_voice: agent.live_voice || "",
    llm: agent.llm || {
      name: "",
      provider: "",
      slug: "",
    },
  } as TAgent);

  const localizedToolName = useLocalizedToolName();
  const [toolsOpened, { open: openTools, close: closeTools }] =
    useDisclosure(false);

  const handleInputChange = (
    e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>
  ) => {
    const { name, value } = e.target;

    const integerNames = ["max_tokens"];
    let newValue: string | number = value;
    if (integerNames.includes(name)) {
      newValue = parseInt(value);
    }
    setFormState((prev) => ({ ...prev, [name]: newValue }));
  };

  const handleLLMChange = (value: string) => {
    const llm = models.find((m) => m.slug === value);
    if (llm) {
      setFormState((prev) => {
        const levels = (llm.reasoning_levels || []).map((level) => level.toLowerCase());
        const current = (prev.reasoning_level || "").toLowerCase();
        return {
          ...prev,
          llm: {
            name: llm.name || "",
            provider: llm.provider || "",
            slug: llm.slug || "",
          },
          reasoning_level: levels.includes(current) ? current : "",
        };
      });
    }
  };

  const [newLlmForm, setNewLlmForm] = useState({
    provider: "",
    name: "",
    slug: "",
  });
  const [isSlugTouched, setIsSlugTouched] = useState(false);

  const toSlug = (value: string) =>
    value
      .toLowerCase()
      .trim()
      .replace(/[^a-z0-9.\s:_-]/g, "")
      .replace(/\s+/g, "-")
      .replace(/-+/g, "-");

  const providerOptions = Array.from(new Set(models.map((m) => m.provider).filter(Boolean))).map(
    (provider) => ({
      value: provider,
      label: provider,
    })
  );

  const handleOpenAddLlm = () => {
    const defaultProvider = providerOptions[0]?.value || "openai";
    setNewLlmForm((prev) => ({
      provider: prev.provider || defaultProvider,
      name: prev.name,
      slug: prev.slug,
    }));
    setIsSlugTouched(false);
    openAddLlm();
  };

  const handleCreateLlm = async () => {
    try {
      const provider = newLlmForm.provider.trim();
      const name = newLlmForm.name.trim();
      const slug = (newLlmForm.slug.trim() || toSlug(name)).trim();

      if (!provider || !name || !slug) {
        toast.error("Provider, name and slug are required");
        return;
      }

      const created = await createLLM({ provider, name, slug });
      await fetchAgents();
      handleLLMChange(created.slug);
      closeAddLlm();
      setNewLlmForm({ provider, name: "", slug: "" });
      setIsSlugTouched(false);
      toast.success(`LLM "${created.name}" created`);
    } catch (error: any) {
      const errMessage = error?.response?.data?.error || "Failed to create LLM";
      toast.error(errMessage);
    }
  };

  const handleDeleteLlm = async () => {
    const slug = formState.llm?.slug;
    if (!slug) return;
    try {
      const deletion = await deleteLLM(slug);
      await fetchAgents();
      closeDeleteLlm();
      if (deletion.migrated_to) {
        handleLLMChange(deletion.migrated_to);
        toast.success(`"${deletion.deleted}" deleted. ${deletion.migrated_agents} agent(s) migrated to "${deletion.migrated_to}".`);
      } else {
        toast.success(`"${deletion.deleted}" deleted.`);
      }
    } catch (error: any) {
      const errMessage = error?.response?.data?.error || "Failed to delete LLM";
      toast.error(errMessage);
    }
  };

  const save = () => {
    const updatedAgent: TAgent & { ownership?: string; allowed_role_ids?: string[] } = {
      ...agent,
      ...formState,
      conversation_title_prompt: formState.conversation_title_prompt?.trim() || undefined,
    };
    if (canSetOwnership) {
      updatedAgent.ownership = ownership;
    }
    if (ownership !== "personal" && accessMode === "org_roles") {
      updatedAgent.access_mode = "org_roles";
      updatedAgent.allowed_role_ids = allowedRoleIds;
    } else if (ownership !== "personal") {
      updatedAgent.access_mode = "org_all";
      updatedAgent.allowed_role_ids = [];
    } else {
      updatedAgent.access_mode = "personal";
      updatedAgent.allowed_role_ids = [];
    }
    onSave(updatedAgent);
  };

  const handleDelete = () => {
    if (!confirmDelete) {
      setConfirmDelete(true);
      return;
    }
    removeAgent(agent.slug);
    onDelete();
    setConfirmDelete(false);
  };

  const [voices, setVoices] = useState<TVoiceCatalogEntry[]>([]);
  const [voicePreviewLoading, setVoicePreviewLoading] = useState(false);
  const [voicePreviewPlaying, setVoicePreviewPlaying] = useState(false);
  const voicePreviewAudioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    return () => {
      voicePreviewAudioRef.current?.pause();
      voicePreviewAudioRef.current = null;
    };
  }, []);

  useEffect(() => {
    getVoices()
      .then((list) => setVoices(list || []))
      .catch(() => setVoices([]));
  }, []);

  const [liveOptions, setLiveOptions] = useState<TLiveVoiceOptions | null>(null);

  useEffect(() => {
    if (!isLiveVoiceEnabled) return;
    getLiveVoiceOptions()
      .then((options) => setLiveOptions(options ?? null))
      .catch(() => setLiveOptions(null));
  }, [isLiveVoiceEnabled]);

  const liveModelOptions = (liveOptions?.models || []).map((model) => ({
    value: model.id === liveOptions?.default_model ? "" : model.id,
    label: model.name,
  }));
  const liveVoiceOptions = (liveOptions?.voices || []).map((voice) => ({
    value: voice.id === liveOptions?.default_voice ? "" : voice.id,
    label:
      voice.accent && voice.gender
        ? `${voice.name} · ${t(`live-voice-accent-${voice.accent}`)}, ${t(`live-voice-gender-${voice.gender}`)}`
        : voice.name,
  }));

  const stopVoicePreview = () => {
    const el = voicePreviewAudioRef.current;
    if (el) {
      el.pause();
      el.currentTime = 0;
    }
    setVoicePreviewPlaying(false);
  };

  const handlePlayVoicePreview = async () => {
    const voiceId = formState.default_voice_id;
    if (!voiceId) {
      toast.error(t("select-voice-to-preview"));
      return;
    }
    if (voicePreviewPlaying) {
      stopVoicePreview();
      return;
    }
    setVoicePreviewLoading(true);
    try {
      const { url } = await previewVoice(voiceId);
      stopVoicePreview();
      const audio = new Audio(url);
      voicePreviewAudioRef.current = audio;
      audio.onended = () => setVoicePreviewPlaying(false);
      audio.onerror = () => {
        setVoicePreviewPlaying(false);
        toast.error(t("voice-preview-failed"));
      };
      await audio.play();
      setVoicePreviewPlaying(true);
    } catch (error: any) {
      toast.error(error?.response?.data?.error || t("voice-preview-failed"));
      setVoicePreviewPlaying(false);
    } finally {
      setVoicePreviewLoading(false);
    }
  };

  const voiceOptions = voices.map((v) => ({
    value: v.id,
    label: `${v.name} (${v.provider})`,
  }));

  const modelOptions = models.map((m) => ({
    value: m.slug,
    label: m.name,
  }));

  const selectedModel = models.find((m) => m.slug === formState.llm.slug);
  const reasoningOptions = [
    { value: "", label: t("reasoning-default") },
    ...(selectedModel?.reasoning_levels || []).map((level) => ({
      value: level,
      label: level,
    })),
  ];

  const isLockedAgent = isLockedMasscerAgent(agent);
  const isPersonalAgent = agent.organization === null || agent.organization === undefined;
  const isOwnAgent = user && agent.user === user.id;
  const canEditDelete =
    !isLockedAgent &&
    ((isPersonalAgent && isOwnAgent) || (canManageAgents && !isPersonalAgent));

  return (
    <Stack gap="md">
      <TextInput
        label={t("name")}
        name="name"
        value={formState.name}
        onChange={handleInputChange}
      />

      <Select
        label={t("icon")}
        data={AGENT_ICON_NAMES.map((name) => ({
          value: name,
          label: t(`agent-icon-${name}`),
        }))}
        value={formState.icon || DEFAULT_AGENT_ICON}
        allowDeselect={false}
        searchable
        leftSection={<AgentIcon name={formState.icon} size={16} />}
        leftSectionWidth={28}
        renderOption={({ option }) => (
          <Group gap={8} wrap="nowrap">
            <AgentIcon name={option.value} size={16} />
            <span>{option.label}</span>
          </Group>
        )}
        onChange={(value) => {
          if (!value) return;
          setFormState((prev) => ({ ...prev, icon: value }));
        }}
      />

      {canSetOwnership && userOrgs.length > 0 && (
        <NativeSelect
          label={t("ownership")}
          data={[
            { value: "personal", label: t("personal") },
            ...userOrgs.map((org) => ({
              value: org.id,
              label: `${t("organization-agent")}: ${org.name}`,
            })),
          ]}
          value={ownership}
          onChange={(e) => {
            const val = e.currentTarget.value;
            setOwnership(val);
          }}
        />
      )}

      {ownership !== "personal" && (
        <>
          <NativeSelect
            label={t("agent-access") || "Access"}
            data={[
              { value: "org_all", label: t("agent-access-org-all") || "All organization members" },
              { value: "org_roles", label: t("agent-access-org-roles") || "Only specific roles" },
            ]}
            value={accessMode}
            onChange={(e) => {
              const val = e.currentTarget.value as "org_all" | "org_roles";
              setAccessMode(val);
              if (val === "org_all") setAllowedRoleIds([]);
            }}
          />

          {accessMode === "org_roles" && (
            <MultiSelect
              label={t("agent-access-roles") || "Roles with access"}
              data={orgRoles}
              value={allowedRoleIds}
              onChange={setAllowedRoleIds}
              searchable
              nothingFoundMessage={t("no-roles") || "No roles"}
            />
          )}
        </>
      )}

      <Group align="flex-end" gap="xs" wrap="nowrap">
        <NativeSelect
          label={t("model")}
          data={modelOptions}
          value={formState.llm.slug}
          onChange={(e) => {
            const val = e.currentTarget.value;
            handleLLMChange(val);
          }}
          style={{ flex: 1 }}
        />
        {canAddLlm === true && (
          <>
            <Button
              variant="default"
              leftSection={<IconPlus size={16} />}
              onClick={handleOpenAddLlm}
            >
              Add
            </Button>
            <Tooltip label={`Delete "${formState.llm?.name || formState.llm?.slug}"`}>
              <ActionIcon
                variant="subtle"
                color="red"
                size="lg"
                onClick={openDeleteLlm}
              >
                <IconTrash size={18} />
              </ActionIcon>
            </Tooltip>
          </>
        )}
      </Group>

      {(selectedModel?.reasoning_levels || []).length > 0 && (
        <NativeSelect
          label={t("reasoning-level")}
          data={reasoningOptions}
          value={formState.reasoning_level || ""}
          onChange={(e) => {
            const val = e.currentTarget.value;
            setFormState((prev) => ({ ...prev, reasoning_level: val }));
          }}
        />
      )}

      <Group align="flex-end" gap="xs">
        <NativeSelect
          label={t("voice")}
          data={voiceOptions}
          value={formState.default_voice_id ?? ""}
          onChange={(e) => {
            const val = e.currentTarget.value;
            stopVoicePreview();
            setFormState((prev) => ({
              ...prev,
              default_voice_id: val || null,
            }));
          }}
          disabled={voiceOptions.length === 0}
          style={{ flex: 1 }}
        />
        <Tooltip
          label={
            voicePreviewPlaying
              ? t("stop-voice-preview")
              : t("play-voice-preview")
          }
        >
          <ActionIcon
            variant="light"
            size="lg"
            loading={voicePreviewLoading}
            disabled={!formState.default_voice_id || voiceOptions.length === 0}
            onClick={handlePlayVoicePreview}
            aria-label={
              voicePreviewPlaying
                ? t("stop-voice-preview")
                : t("play-voice-preview")
            }
          >
            {voicePreviewPlaying ? (
              <IconPlayerStopFilled size={18} />
            ) : (
              <IconVolume size={18} />
            )}
          </ActionIcon>
        </Tooltip>
      </Group>

      {liveOptions && !isLockedMasscerAgent(agent) && (
        <Group grow align="flex-start">
          <NativeSelect
            label={t("live-voice-model")}
            description={t("live-voice-model-description")}
            data={liveModelOptions}
            value={formState.live_model || ""}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setFormState((prev) => ({ ...prev, live_model: val }));
            }}
          />
          <NativeSelect
            label={t("live-voice-voice")}
            description={t("live-voice-voice-description")}
            data={liveVoiceOptions}
            value={formState.live_voice || ""}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setFormState((prev) => ({ ...prev, live_voice: val }));
            }}
          />
        </Group>
      )}

      <div>
        <Text size="sm" fw={500} mb={4}>
          {t("max-tokens")}: {formState.max_tokens}
        </Text>
        <Slider
          min={10}
          max={8000}
          step={10}
          value={formState.max_tokens ?? 4000}
          onChange={(val) => setFormState((prev) => ({ ...prev, max_tokens: val }))}
          marks={[
            { value: 10, label: "10" },
            { value: 4000, label: "4K" },
            { value: 8000, label: "8K" },
          ]}
        />
      </div>

      <Textarea
        label={t("explain-its-role-to-the-ai")}
        placeholder={t("explain-its-role-to-the-ai")}
        value={formState.act_as}
        onChange={(e) => {
          const val = e.currentTarget.value;
          setFormState((prev) => ({ ...prev, act_as: val }));
        }}
        autosize
        minRows={2}
        maxRows={8}
      />

      <Stack gap={6}>
        <Group justify="space-between" align="flex-start" wrap="nowrap" gap="sm">
          <Stack gap={2} style={{ minWidth: 0, flex: 1 }}>
            <Text size="sm" fw={500}>
              {t("agent-description-for-handoff")}
            </Text>
            <Text size="xs" c="dimmed">
              {t("agent-description-for-handoff-help")}
            </Text>
          </Stack>
          <Tooltip label={t("agent-description-regenerate")}>
            <Button
              variant="default"
              size="compact-xs"
              leftSection={<IconRefresh size={14} />}
              loading={regeneratingDescription}
              onClick={async () => {
                setRegeneratingDescription(true);
                try {
                  const res = await regenerateAgentDescription(agent.slug, {
                    name: formState.name,
                    act_as: formState.act_as,
                    system_prompt: formState.system_prompt,
                  });
                  const next = res.description || "";
                  setFormState((prev) => ({ ...prev, description: next }));
                  if (res.agent) {
                    updateSingleAgent(res.agent as TAgent);
                  }
                  toast.success(t("agent-description-regenerated"));
                } catch (e) {
                  console.error(e);
                  toast.error(t("agent-description-regenerate-error"));
                } finally {
                  setRegeneratingDescription(false);
                }
              }}
            >
              {t("agent-description-regenerate")}
            </Button>
          </Tooltip>
        </Group>
        <Textarea
          placeholder={t("agent-description-for-handoff-placeholder")}
          value={formState.description || ""}
          onChange={(e) => {
            const val = e.currentTarget.value;
            setFormState((prev) => ({ ...prev, description: val }));
          }}
          autosize
          minRows={2}
          maxRows={5}
        />
      </Stack>

      <Textarea
        label={t("structure-the-ai-system-prompt")}
        value={formState.system_prompt}
        onChange={(e) => {
          const val = e.currentTarget.value;
          setFormState((prev) => ({ ...prev, system_prompt: val }));
        }}
        autosize
        minRows={3}
        maxRows={10}
      />

      <Textarea
        label={t("conversation-title-prompt")}
        placeholder={t("conversation-title-prompt-placeholder")}
        value={formState.conversation_title_prompt || ""}
        onChange={(e) => {
          const val = e.currentTarget.value;
          setFormState((prev) => ({
            ...prev,
            conversation_title_prompt: val,
          }));
        }}
        autosize
        minRows={2}
        maxRows={6}
      />

      <Stack gap={6}>
        <Text size="sm" fw={500}>
          {t("pre-approved-tools")}
        </Text>
        <Text size="xs" c="dimmed">
          {t("pre-approved-tools-desc")}
        </Text>
        <Group gap="sm" align="center">
          <Button
            variant="default"
            size="sm"
            leftSection={<IconAdjustments size={16} />}
            onClick={openTools}
          >
            {t("select-tools")}
          </Button>
          <Text size="sm" c="dimmed">
            {(formState.pre_approved_tools || []).length > 0
              ? t("pre-approved-tools-count", {
                  count: (formState.pre_approved_tools || []).length,
                })
              : t("pre-approved-tools-placeholder")}
          </Text>
        </Group>
        {(formState.pre_approved_tools || []).length > 0 ? (
          <Text size="xs" c="dimmed" lineClamp={2}>
            {(formState.pre_approved_tools || [])
              .map((name) => localizedToolName(name))
              .join(", ")}
          </Text>
        ) : null}
      </Stack>

      <ToolsSelectorModal
        opened={toolsOpened}
        onClose={closeTools}
        title={t("pre-approved-tools")}
        description={t("pre-approved-tools-desc")}
        agents={[{ slug: agent.slug, name: formState.name || agent.name }]}
        valueByAgent={{
          [agent.slug]: formState.pre_approved_tools || [],
        }}
        onChange={(_slug, names) =>
          setFormState((prev) => ({ ...prev, pre_approved_tools: names }))
        }
      />

      <Group>
        <Button
          leftSection={<IconDeviceFloppy size={18} />}
          onClick={save}
          variant="light"
        >
          {t("save")}
        </Button>
        {canEditDelete && (
          <Button
            color="red"
            variant={confirmDelete ? "filled" : "light"}
            leftSection={confirmDelete ? <IconX size={18} /> : <IconTrash size={18} />}
            onClick={handleDelete}
            onMouseLeave={() => setConfirmDelete(false)}
          >
            {confirmDelete ? t("sure?") : t("delete")}
          </Button>
        )}
      </Group>

      <Modal
        opened={addLlmOpened}
        onClose={closeAddLlm}
        title="Add LLM"
        centered
      >
        <Stack gap="sm">
          <NativeSelect
            label="Provider"
            data={providerOptions}
            value={newLlmForm.provider}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setNewLlmForm((prev) => ({ ...prev, provider: val }));
            }}
          />
          <TextInput
            label="Name"
            value={newLlmForm.name}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setNewLlmForm((prev) => ({
                ...prev,
                name: val,
                slug: isSlugTouched ? prev.slug : toSlug(val),
              }));
            }}
          />
          <TextInput
            label="Slug"
            value={newLlmForm.slug}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setIsSlugTouched(true);
              setNewLlmForm((prev) => ({ ...prev, slug: toSlug(val) }));
            }}
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={closeAddLlm}>
              Cancel
            </Button>
            <Button onClick={handleCreateLlm}>Create</Button>
          </Group>
        </Stack>
      </Modal>

      <Modal
        opened={deleteLlmOpened}
        onClose={closeDeleteLlm}
        title="Delete LLM"
        centered
        size="sm"
      >
        <Stack gap="sm">
          <Text size="sm">
            Are you sure you want to delete <strong>{formState.llm?.name || formState.llm?.slug}</strong>?
          </Text>
          <Text size="xs" c="dimmed">
            Any agents using this model will be automatically migrated to another model from the same provider.
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={closeDeleteLlm}>
              Cancel
            </Button>
            <Button color="red" onClick={handleDeleteLlm}>
              Delete
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
};

function agentInitials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return `${words[0][0]}${words[words.length - 1][0]}`.toUpperCase();
}

const AgentsModal = ({
  opened: openedProp,
  onOpen: onOpenProp,
  onClose: onCloseProp,
}: {
  opened?: boolean;
  onOpen?: () => void;
  onClose?: () => void;
}) => {
  const { agents, addAgent, selectedSlugs } = useStore((state) => ({
    agents: state.agents,
    addAgent: state.addAgent,
    selectedSlugs: state.chatState.selectedAgents,
  }));

  const { t } = useTranslation();
  const selected = agentsInChatSelectionOrder(agents, selectedSlugs).filter(
    (agent) => !isComplianceAssistant(agent)
  );
  const selectedLabel =
    selected.length === 0
      ? t("agents")
      : selected.map((agent) => agent.name).join(", ");
  const [internalOpened, internalHandlers] = useDisclosure(false);
  const isControlled =
    openedProp !== undefined &&
    onOpenProp !== undefined &&
    onCloseProp !== undefined;
  const opened = isControlled ? openedProp : internalOpened;
  const open = isControlled ? onOpenProp! : internalHandlers.open;
  const close = isControlled ? onCloseProp! : internalHandlers.close;
  const canCreateAgents = useIsFeatureEnabled("can-create-agents") === true;

  return (
    <>
      <Button
        variant="light"
        leftSection={
          selected.length === 0 ? <IconSparkles size={18} /> : undefined
        }
        onClick={open}
        aria-label={selectedLabel}
        data-onboarding-target="agents-modal-trigger"
        px="sm"
      >
        {selected.length === 0 ? (
          t("agents")
        ) : (
          <Group gap="sm" wrap="nowrap">
            {selected.map((agent) => (
              <Group key={agent.slug} gap={6} wrap="nowrap">
                <AgentIcon name={agent.icon} size={16} />
                <Text size="sm" fw={600} lh={1}>
                  {agentInitials(agent.name)}
                </Text>
              </Group>
            ))}
          </Group>
        )}
      </Button>

      <Modal
        opened={opened}
        onClose={close}
        title={
          <Group gap="sm">
            <Title order={4}>{t("agents")}</Title>
            {canCreateAgents && (
              <Tooltip label={t("add-an-agent")}>
                <ActionIcon variant="light" onClick={addAgent}>
                  <IconPlus size={18} />
                </ActionIcon>
              </Tooltip>
            )}
          </Group>
        }
        size="xl"
        centered
        overlayProps={{ backgroundOpacity: 0.55, blur: 3 }}
      >
        <Group gap="md" justify="center" align="stretch">
          {agents.filter((agent) => !isComplianceAssistant(agent)).map((agent) => (
            <AgentComponent key={agent.slug} agent={agent} />
          ))}
        </Group>
      </Modal>
    </>
  );
};

export default AgentConfigForm;
