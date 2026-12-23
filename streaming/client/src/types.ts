/* eslint-disable @typescript-eslint/no-explicit-any */
import { TMessage } from "./types/chatTypes";

export interface ChatItem {
  text: string;
  audioSrc?: string;
  isUser: boolean;
  type: "user" | "assistant";
}

export type TSomething = {
  ifYouAreBored: true;
  andYouJustWanna: "Add a type to avoid adding any";
};

export type AttatchmentMode = "all_possible_text" | "similar_chunks";

export type TAttachment = {
  text?: string;
  id?: number | string;
  attachment_id?: string;
  completion_id?: number;
  approved?: boolean;
  file?: File | null;
  type: string;
  content: string;
  name: string;
  visibility?: "personal" | "organization" | "roles" | "link";
  mode?: AttatchmentMode;
  // signature_request (Mifiel) fields
  status?: string;
  signatory_name?: string;
};

export interface TTag {
  id: number;
  title: string;
  description: string;
  color?: string;
  enabled: boolean;
  organization: string;
  created_at: string;
  updated_at: string;
}

export type TConversationActiveTakeover = {
  id: string;
  operator_user_id: number;
  operator_username: string;
  operator_display_name: string;
  status: "ACTIVE" | "INACTIVE";
  started_at: string | null;
};

export interface TConversation {
  id: string;
  user_id?: number | null;
  user_username?: string | null;
  chat_widget_id?: number | null;
  ws_number?: number | null;
  whatsapp_user_number?: string | null;
  contact_display_name?: string | null;
  contact_member?: {
    user_id: number;
    name: string;
    username: string;
    email: string;
  } | null;
  active_takeover?: TConversationActiveTakeover | null;
  is_anonymous_widget?: boolean;
  visitor_alias?: string | null;
  status?: "active" | "inactive" | "archived" | "deleted";
  last_message_at?: string | null;
  archived_at?: string | null;
  deleted_at?: string | null;
  number_of_messages: number;
  tags?: number[];
  title: undefined | string;
  created_at: string;
  messages?: TMessage[];
  summary?: string;
  metadata?: {
    related_agents?: { id: number }[];
    surface?: "compliance";
  };
  alerts_count?: number;
  alert_rule_ids?: string[];
  has_pending_alerts?: boolean;
}

export type TCompletionContextRules = {
  include_always: boolean;
  include_for_tags: number[];
};

export type TCompletion = {
  id: number;
  prompt: string;
  answer: string;
  approved: boolean;
  agent?: number;
  agent_ids: number[];
  context_rules: TCompletionContextRules;
};

type TWebSearchResult = {
  url: string;
  content: string;
};

export type TSource = {
  model_id: number;
  model_name: string;
  content: string;
  extra: string;
};

type TUsage = {
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  model_slug?: string;
};

export type TAgentSession = {
  id: string;
  task_type: string;
  iterations: number;
  tool_calls_count: number;
  total_duration: number | null;
  agent_index: number;
  agent_slug: string | null;
  model_slug: string | null;
  started_at: string;
  ended_at: string | null;
};

export type TAgentSessionToolCall = {
  order: number;
  iteration: number | null;
  call_id: string;
  tool_name: string;
  arguments: unknown;
  result: unknown;
  result_preview: string;
  error: string | null;
};

export type TAgentTaskEvent = {
  type: string;
  tool_name?: string | null;
  iteration?: number | null;
  duration?: number | null;
  error?: string | null;
  ts?: string | null;
};

export type TAnonymizationReplacement = {
  kind: string;
  value: string;
  token: string;
};

export type TAnonymizationLog = {
  enabled: boolean;
  skipped_files: number;
  replacements: TAnonymizationReplacement[];
};

export type TAgentSessionExecutionLog = {
  session_id: string;
  agent_index: number;
  agent_slug: string | null;
  agent_name?: string | null;
  model_slug: string | null;
  iterations: number;
  tool_calls_count: number;
  total_duration: number | null;
  started_at: string;
  ended_at: string | null;
  status: string;
  tool_calls: TAgentSessionToolCall[];
  event_log: TAgentTaskEvent[];
  anonymization?: TAnonymizationLog | null;
};

export type TAgentSessionExecutionLogResponse = {
  sessions: TAgentSessionExecutionLog[];
};

export type TVersion = {
  text: string;
  type: string;
  agent_slug: string;
  agent_name: string;
  web_search_results?: TWebSearchResult[];
  sources?: TSource[];
  usage?: TUsage;
};

export type TOrganizationCredentials = {
  openai_api_key: string;
  anthropic_api_key: string;
  pexels_api_key: string;
  elevenlabs_api_key: string;
  heygen_api_key: string;
};

export type TOrganization = {
  id: string;
  name: string;
  description: string;
  timezone?: string;
  owner?: number;
  credentials: TOrganizationCredentials;
  can_manage?: boolean;
  is_owner?: boolean;
  has_compliance_assistant?: boolean;
  has_active_role?: boolean;
  pld_access_enabled?: boolean;
  logo_url?: string | null;
  watermark_enabled?: boolean;
  watermark_text?: string;
  watermark_settings?: TWatermarkSettings;
};

export type TWatermarkMode = "off" | "metadata" | "visible";
export type TWatermarkPosition = "top_left" | "top_right" | "bottom_left" | "bottom_right";
export type TWatermarkFileType = "image" | "pdf" | "docx" | "pptx" | "xlsx";

export type TWatermarkSettings = {
  content: "logo_and_text" | "logo" | "text";
  image: { mode: TWatermarkMode; position: TWatermarkPosition; opacity: number };
  pdf: { mode: TWatermarkMode; position: TWatermarkPosition; opacity: number };
  docx: { mode: TWatermarkMode; position: TWatermarkPosition; opacity: number };
  pptx: { mode: TWatermarkMode; position: TWatermarkPosition; opacity: number };
  xlsx: { mode: TWatermarkMode };
};

export type TOrganizationTenant = {
  subdomain: string | null;
  app_name: string;
  theme: { primary_color?: string };
  hide_powered_by: boolean;
  favicon_url?: string | null;
  logo_url?: string | null;
};

export type TDocumentTemplateVariable = {
  description: string;
  required: boolean;
  example: string;
};

export type TDocumentTemplate = {
  id: string;
  organization_id: string;
  name: string;
  description: string;
  is_active: boolean;
  original_filename: string;
  file_size: number;
  content_type: string;
  metadata: {
    placeholders?: string[];
    variables?: Record<string, TDocumentTemplateVariable>;
  };
  file_url: string;
  created_at: string | null;
  updated_at: string | null;
};

export type TOrganizationListImportStatus =
  | "pending"
  | "processing"
  | "succeeded"
  | "failed";

export type TOrganizationListColumnConfig = {
  name: string;
  examples: string[];
  can_be_empty: boolean;
};

export type TOrganizationListPldColumns = {
  name: string[];
  rfc: string[];
};

export type TOrganizationList = {
  id: string;
  organization_id: string;
  name: string;
  description: string;
  import_status: TOrganizationListImportStatus;
  import_error: string;
  record_count: number;
  original_filename: string;
  content_type: string;
  file_size: number;
  is_for_pld?: boolean;
  config?: {
    columns?: TOrganizationListColumnConfig[];
    sheet_name?: string | null;
    is_for_pld?: boolean;
    pld_columns?: TOrganizationListPldColumns;
  };
  created_at: string | null;
  updated_at: string | null;
};

export type TOrganizationListRecord = {
  id: string;
  position: number;
  data: Record<string, string>;
};

export type TAgentTemplateAssignment = {
  id: string;
  agent_id: number;
  agent_slug: string;
  template_id: string;
  template_name: string;
  usage_instructions: string;
  is_enabled: boolean;
  created_at: string | null;
  updated_at: string | null;
};

export type TSubscriptionPlan = {
  slug: string;
  display_name: string;
  monthly_price_usd: string;
  credits_limit_usd: string | null;
  duration_days: number | null;
};

export type TOrganizationSubscription = {
  id: string;
  status: "trial" | "active" | "expired" | "cancelled" | "pending_payment";
  payment_method: "stripe" | "manual";
  is_active: boolean;
  start_date: string | null;
  end_date: string | null;
  display_monthly_price_usd?: string;
  contract_price_usd?: string | null;
  billing_interval?: "monthly" | "quarterly" | "yearly" | "one_time" | "custom";
  cancel_at_period_end?: boolean;
  cancel_at?: string | null;
  stripe_status?: string | null;
  plan: TSubscriptionPlan;
};

export type TOrganizationWallet = {
  subscription_balance: string;
  purchased_balance: string;
  balance: string;
  unit_name: string;
  one_usd_is: number;
  subscription_balance_usd: string;
  purchased_balance_usd: string;
  balance_usd: string;
};

export type TOrganizationBilling = {
  subscription: TOrganizationSubscription | null;
  wallet: TOrganizationWallet | null;
};

export type TOrganizationMember = {
  id: number;
  email: string;
  username: string;
  profile_name: string;
  bio: string;
  is_owner: boolean;
  is_active: boolean;
  expires_at: string | null;
  current_role?: { id: string; name: string; assignment_id?: string } | null;
  phone_numbers?: { country_code: string; number: string }[];
};

export type TInviteIntake = Record<string, string | number | boolean>;

export type TOrganizationInvite = {
  id: string;
  email: string;
  name: string;
  bio: string;
  intake?: TInviteIntake;
  role_id?: string | null;
  role_name?: string | null;
  expires_at: string | null;
  status: string;
  invite_expires_at: string;
  created_at: string;
  accepted_at: string | null;
  send_welcome_message?: boolean;
  welcome_phones?: string[];
  welcome_line_ids?: number[];
  welcome_help_text?: string;
  welcome_language?: string;
};

export type TOrganizationRole = {
  id: string;
  name: string;
  description: string | null;
  enabled: boolean;
  capabilities: string[];
  created_at: string;
  updated_at: string;
};

export type TOrganizationDataPolicy = {
  deleted_conversation_retention_days: number | null;
  attachment_retention_days: number | null;
  anonymize_model_inputs: boolean;
  updated_at: string | null;
  updated_by_id: number | null;
};

export type TDataExportManifest = {
  date_from: string;
  date_to: string;
  categories: {
    conversations?: {
      enabled: boolean;
      include_attachments?: boolean;
      include_deleted?: boolean;
    };
    agents?: { enabled: boolean };
    completions?: { enabled: boolean };
    documents?: { enabled: boolean; include_files?: boolean };
    document_templates?: { enabled: boolean };
  };
};

export type TDataExportJob = {
  id: string;
  organization_id: string;
  requested_by_id: number | null;
  status:
    | "pending"
    | "processing"
    | "ready"
    | "failed"
    | "expired"
    | "downloaded";
  notify_via: "app" | "email" | "both";
  manifest: TDataExportManifest;
  file_size_bytes: number | null;
  download_count: number;
  downloaded_at: string | null;
  expires_at: string | null;
  error_message: string;
  created_at: string | null;
  completed_at: string | null;
};

export type TRoleAssignment = {
  id: string;
  user: number;
  user_id?: number;
  organization: string;
  role: string;
  role_name: string;
  from_date: string;
  to_date: string | null;
  created_at: string;
  updated_at: string;
};

export type TDocumentVisibility = "personal" | "organization" | "roles";

export type TDocument = {
  text: string;
  total_tokens: number;
  id: number;
  name: string;
  brief: string;
  content_type?: string;
  has_file?: boolean;
  file_url?: string | null;
  created_at?: string;
  chunk_count: number;
  drive_file_id?: string | null;
  drive_modified_time?: string | null;
  is_drive_linked?: boolean;
  visibility?: TDocumentVisibility;
  organization_id?: string | null;
  allowed_role_ids?: string[];
  created_by_id?: number | null;
  tag_ids?: number[];
};

export type TWebPage = {
  id: number;
  url: string;
  title?: string;
  is_pinned: boolean;
  created_at: string;
  updated_at: string;
};

export interface TConversationAlertRule {
  id: string;
  name: string;
  trigger: string;
  extractions: Record<string, any>;
  scope: "all_conversations" | "selected_agents";
  enabled: boolean;
  agent_ids?: number[];
  organization: string;
  created_by: number | null;
  created_at: string;
  updated_at: string;
}

export interface TConversationAlert {
  id: string;
  title: string;
  reasoning: string;
  extractions: Record<string, any>;
  status: "PENDING" | "NOTIFIED" | "RESOLVED" | "DISMISSED";
  conversation_title: string;
  conversation_id: string;
  alert_rule: TConversationAlertRule;
  resolved_by: number | null;
  resolved_by_username: string | null;
  dismissed_by: number | null;
  dismissed_by_username: string | null;
  created_at: string;
  updated_at: string;
}

export interface TNotificationCondition {
  subject: "n_alerts";
  condition: string;
  delivery_method: "app" | "email" | "all";
  message: string;
}

export type TNotifyToType = "user" | "role" | "organization";

export interface TUserNotification {
  id: string;
  organization: string;
  notification_rule: string;
  alert: string;
  message: string;
  delivery_method: "app" | "email" | "all";
  delivered_at: string | null;
  read_at: string | null;
  ignored_at: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface TNotificationRuleBuildResponse {
  alert_rule_id: string;
  alert_rule_name: string | null;
  conditions: TNotificationCondition[];
  assistant_summary: string;
}

export interface TNotificationRule {
  id: string;
  organization: string;
  alert_rule_id: string;
  alert_rule_name: string | null;
  notify_to_user_id: number | null;
  notify_to_user_username: string | null;
  notify_to_role_id: string | null;
  notify_to_role_name: string | null;
  notify_to_org_id: string | null;
  notify_to_org_name: string | null;
  conditions: TNotificationCondition[];
  enabled: boolean;
  created_by: number | null;
  created_at: string;
  updated_at: string;
}

export interface TAlertStats {
  total: number;
  pending: number;
  notified: number;
  resolved: number;
  dismissed: number;
}

export interface TChatWidget {
  id: number;
  token: string;
  name: string;
  enabled: boolean;
  avatar_image: string;
  first_message: string;
  capabilities: TWidgetCapability[];
  style: {
    primary_color?: string;
    theme?: "default" | "light" | "dark";
    show_history?: boolean;
    allow_visitor_attachments?: boolean;
  };
  agent_slug: string | null;
  agent_name: string | null;
  embed_code: string;
  created_at: string;
  updated_at: string;
}

export type TWidgetCapabilityType = "internal_tool";

export interface TWidgetCapability {
  name: string;
  type: TWidgetCapabilityType;
  enabled: boolean;
}
