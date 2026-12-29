import { TAttachment, TConversation, TAgentTaskEvent, TOrganization } from "../types";
import { Message, TModel, TAgent } from "../types/agents";
import { TUserData, TReactionTemplate } from "../types/chatTypes";

type SetOpenedProps = {
  action: "add" | "remove";
  name: "documents" | "tags" | "completions" | "settings" | "audio";
};

type TTheme = "light" | "dark" | "system";

import type { TNotificationSettings } from "../utils/notificationSound";

export type TTenantBranding = {
  app_name?: string;
  logo_url?: string | null;
  favicon_url?: string | null;
  subdomain?: string;
  theme?: { primary_color?: string };
  hide_powered_by?: boolean;
};

export type TOrganizationTenant = {
  subdomain: string | null;
  app_name: string;
  theme: { primary_color?: string };
  hide_powered_by: boolean;
  favicon_url?: string | null;
  logo_url?: string | null;
};

export type TUserPreferences = {
  theme: TTheme;
  max_memory_messages: number;
  autoscroll: boolean;
  background_image_source: string;
  multiagentic_modality: "isolated" | "grupal";
  background_image_opacity: number;
  notification_settings: TNotificationSettings;
  live_model?: string;
  live_voice?: string;
};

export type TMermaidTheme = "dark" | "forest" | "neutral" | "base" | "light";

export type TSpecifiedUrl = {
  url: string;
  content?: string;
};

export type Store = {
  socket: any;
  messages: Message[];
  theme: TTheme;
  theming: {
    mermaid: TMermaidTheme;
  };
  models: TModel[];
  agents: TAgent[];
  user?: TUserData;
  tenantBranding: TTenantBranding | null;
  pageBranding: TTenantBranding | null;
  modelsAndAgents: TAgent[];
  chatState: {
    isSidebarOpened: boolean;
    sidebarCollapsed: boolean;
    attachments: TAttachment[];
    writtingMode: boolean;
    toolsByAgent: Record<string, string[]>;
    selectedAgents: string[];
    specifiedUrls: TSpecifiedUrl[];
  };
  conversation: TConversation | undefined;
  openedModals: string[];
  reactionTemplates: TReactionTemplate[];
  agentTaskStatus: string | null;
  agentTaskConversationId: string | null;
  agentTaskEvents: TAgentTaskEvent[];
  userPreferences: TUserPreferences;
  organizations: TOrganization[];
  organizationsLoaded: boolean;
  ensureOrganizations: (opts?: { force?: boolean }) => Promise<void>;
  setTheming: (theming: Partial<Store["theming"]>) => void;
  setPreferences: (prefs: Partial<TUserPreferences>) => void;
  setTheme: (theme: TTheme) => void;
  startup: () => void;
  removeAgent: (slug: string) => void;
  updateSingleAgent: (agent: TAgent) => void;
  setOpenedModals: (opts: SetOpenedProps) => void;
  setMessages: (messages: Message[]) => void;
  setConversation: (conversationId: string | null | undefined) => void;
  hydrateConversation: (conversation: TConversation) => void;
  addAttachment: (newAttachment: TAttachment, saved?: boolean) => void;
  updateAttachment: (
    index: number,
    newAttachment: Partial<TAttachment>
  ) => void;
  setModels: (models: TModel[]) => void;
  fetchAgents: () => void;
  applyAgentSelectionFromConversation: () => void;
  toggleSidebar: () => void;
  toggleSidebarCollapsed: () => void;
  cleanAttachments: () => void;
  deleteAttachment: (index: number) => void;
  toggleWrittingMode: () => void;
  logout: () => void;
  setAgentToolNames: (slug: string, names: string[]) => void;
  toggleAgentSelected: (slug: string) => void;
  setChatSelectedAgentSlugs: (slugs: string[]) => void;
  setUser: (user: TUserData) => void;
  setTenantBranding: (branding: TTenantBranding | null) => void;
  setPageBranding: (branding: TTenantBranding | null) => void;
  addAgent: () => void;
  updateChatState: (state: Partial<Store["chatState"]>) => void;
  setSpecifiedUrls: (urls: TSpecifiedUrl[]) => void;
  setAgentTaskStatus: (
    status: string | null,
    conversationId?: string | null
  ) => void;
  pushAgentTaskEvent: (event: TAgentTaskEvent) => void;
  clearAgentTaskEvents: () => void;
  test: () => void;
  featureFlags: Record<string, boolean> | null;
  featureFlagsCheckedAt: number | null;
  featureFlagsLoading: boolean;
  featureFlagsError: Error | null;
  ensureFeatureFlags: (opts?: { force?: boolean }) => Promise<void>;
  invalidateFeatureFlags: () => void;
};
