/* eslint-disable @typescript-eslint/no-explicit-any */
import axios, { AxiosRequestConfig, Method } from "axios";
import { API_URL, PUBLIC_TOKEN } from "./constants";
import {
  TAgentSession,
  TAgentSessionExecutionLogResponse,
  TCompletion,
  TConversation,
  TDocument,
  TOrganization,
  TOrganizationCredentials,
  TOrganizationMember,
  TOrganizationInvite,
  TOrganizationRole,
  TRoleAssignment,
  TConversationAlert,
  TAlertStats,
  TConversationAlertRule,
  TTag,
  TWebPage,
  TChatWidget,
  TWidgetCapability,
  TDocumentTemplate,
  TDocumentTemplateVariable,
  TOrganizationList,
  TOrganizationListRecord,
  TAgentTemplateAssignment,
  TNotificationRule,
  TNotificationRuleBuildResponse,
  TUserNotification,
  TDataExportJob,
  TOrganizationDataPolicy,
  TDataExportManifest,
  TOrganizationTenant,
} from "../types";
import { TReactionTemplate, TUserData, TUserProfile } from "../types/chatTypes";
import { TAgent, TModel } from "../types/agents";
import { TUserPreferences } from "./storeTypes";
import type { TTenantBranding } from "./storeTypes";
import type { WhatsappTemplate } from "../routes/whatsapp/shared";

const logAndRethrow = (message: string, error: unknown): never => {
  console.error(message, error);
  throw error;
};

const getToken = (isPublic: boolean) => {
  if (isPublic) {
    return { token: PUBLIC_TOKEN, tokenType: "PublishToken" };
  } else {
    const token = localStorage.getItem("token");
    if (!token) throw new Error("No token found, impossible to make request");
    return { token, tokenType: "Token" };
  }
};

export const initConversation = async ({ isPublic = false }) => {
  const endpoint = API_URL + "/v1/messaging/conversations";

  try {
    const { token, tokenType } = isPublic
      ? { token: PUBLIC_TOKEN, tokenType: "PublishToken" }
      : { token: localStorage.getItem("token"), tokenType: "Token" };

    if (!token) throw Error("No token found, impossible to init conversation");

    const response = await axios.post(
      endpoint,
      {},
      {
        headers: {
          Authorization: `${tokenType} ${token}`,
        },
      }
    );
    return response.data;
  } catch (error) {
    logAndRethrow("Error initiating conversation:", error);
  }
};

const getWidgetAuthHeaders = (sessionToken: string) => ({
  Authorization: `WidgetSession ${sessionToken}`,
});

export const initWidgetConversation = async (
  widgetToken: string,
  sessionToken: string
) => {
  const endpoint = `${API_URL}/v1/messaging/widgets/${widgetToken}/conversation/`;
  const response = await axios.post(
    endpoint,
    {},
    {
      headers: getWidgetAuthHeaders(sessionToken),
    }
  );
  return response.data;
};

export const triggerWidgetAgentTask = async (
  widgetToken: string,
  sessionToken: string,
  payload: {
    conversation_id: string;
    user_inputs: Array<
      | { type: "input_text"; text: string }
      | { type: "input_attachment"; attachment_id: string }
    >;
    client_datetime?: ClientDatetimePayload;
  }
) => {
  const endpoint = `${API_URL}/v1/messaging/widgets/${widgetToken}/agent-task/`;
  const response = await axios.post(endpoint, payload, {
    headers: getWidgetAuthHeaders(sessionToken),
  });
  return response.data;
};

export const uploadWidgetAttachments = async (
  widgetToken: string,
  sessionToken: string,
  payload: {
    conversation_id: string;
    attachments: { content: string; name?: string }[];
  }
): Promise<{ attachments: { id: string; url: string }[] }> => {
  const endpoint = `${API_URL}/v1/messaging/widgets/${widgetToken}/attachments/upload/`;
  const response = await axios.post(endpoint, payload, {
    headers: getWidgetAuthHeaders(sessionToken),
  });
  return response.data;
};

export const getWidgetConversation = async (
  widgetToken: string,
  sessionToken: string,
  conversationId: string
): Promise<TConversation> => {
  const endpoint = `${API_URL}/v1/messaging/widgets/${widgetToken}/conversations/${conversationId}/`;
  const response = await axios.get(endpoint, {
    headers: getWidgetAuthHeaders(sessionToken),
  });
  return response.data;
};

export const listWidgetConversations = async (
  widgetToken: string,
  sessionToken: string
): Promise<TConversation[]> => {
  const endpoint = `${API_URL}/v1/messaging/widgets/${widgetToken}/conversations/`;
  const response = await axios.get(endpoint, {
    headers: getWidgetAuthHeaders(sessionToken),
  });
  return response.data.conversations;
};

export const getWidgetSocketRoute = async (
  widgetToken: string,
  sessionToken: string
): Promise<{ route_key: string; session_id: string }> => {
  const endpoint = `${API_URL}/v1/messaging/widgets/${widgetToken}/socket-auth/`;
  const response = await axios.get(endpoint, {
    headers: getWidgetAuthHeaders(sessionToken),
  });
  return response.data;
};

export const getConversation = async (conversationId: string) => {
  const endpoint = `${API_URL}/v1/messaging/conversations/${conversationId}/`;

  try {
    const token = localStorage.getItem("token");
    if (!token) throw "No token found, impossible to get conversation";

    const response = await axios.get(endpoint, {
      headers: {
        Authorization: `Token ${token}`,
      },
    });
    return response.data;
  } catch (error) {
    logAndRethrow("Error fetching conversation:", error);
  }
};

export const makeAuthenticatedRequest = async <T>(
  method: Method,
  endpoint: string,
  data: any = {},
  isPublic: boolean = false
) => {
  const { token, tokenType } = getToken(isPublic);

  if (endpoint.startsWith("/")) {
    endpoint = endpoint.slice(1);
  }

  const config: AxiosRequestConfig = {
    method,
    url: `${API_URL}/${endpoint}`,
    headers: {
      Authorization: `${tokenType} ${token}`,
    },
    data,
  };

  try {
    const response = await axios(config);

    return response.data as T;
  } catch (error) {
    logAndRethrow(`Error making ${method} request to ${endpoint}:`, error);
  }
};

interface AgentsResponseData {
  agents: any[];
  models: any[];
}
export const getAgents = async (isPublic: boolean = false) => {
  try {
    const res = await makeAuthenticatedRequest<AgentsResponseData>(
      "GET",
      "/v1/ai_layers/agents/",
      {},
      isPublic
    );
    return res;
  } catch (error) {
    logAndRethrow("Error fetching agents:", error);
  }
};

export const uploadDocument = async (documentData: FormData) => {
  try {
    const response = await makeAuthenticatedRequest<any>(
      "POST",
      "/v1/rag/documents/",
      documentData,
      false
    );
    return response;
  } catch (error) {
    logAndRethrow("Error uploading document:", error);
  }
};

export const addAttachmentToKnowledgeBase = async (attachmentId: string) => {
  try {
    return await makeAuthenticatedRequest<{
      id: number;
      name?: string;
      text?: string;
      already_indexed?: boolean;
    }>("POST", "/v1/rag/documents/from-attachment/", {
      attachment_id: attachmentId,
    });
  } catch (error) {
    logAndRethrow("Error adding attachment to knowledge base:", error);
  }
};
export const getDocuments = async (opts?: { hasFileOnly?: boolean }) => {
  try {
    const params = new URLSearchParams();
    if (opts?.hasFileOnly) params.set("has_file", "true");
    const endpoint = params.toString()
      ? `/v1/rag/documents/?${params.toString()}`
      : "/v1/rag/documents/";
    const response = await makeAuthenticatedRequest<any>(
      "GET",
      endpoint,
      null,
      false
    );
    return response;
  } catch (error) {
    logAndRethrow("Error uploading document:", error);
  }
};

export const getDocumentTemplates = async (organizationId: string) => {
  return makeAuthenticatedRequest<{ templates: TDocumentTemplate[] }>(
    "GET",
    `/v1/document-templates/organizations/${organizationId}/templates/`
  );
};

export const uploadDocumentTemplate = async (
  organizationId: string,
  formData: FormData
) => {
  return makeAuthenticatedRequest<{ template: TDocumentTemplate }>(
    "POST",
    `/v1/document-templates/organizations/${organizationId}/templates/`,
    formData
  );
};

export const patchDocumentTemplateVariables = async (
  organizationId: string,
  templateId: string,
  variables: Record<string, Partial<TDocumentTemplateVariable>>
) => {
  return makeAuthenticatedRequest<{ template: TDocumentTemplate }>(
    "PATCH",
    `/v1/document-templates/organizations/${organizationId}/templates/${templateId}/variables/`,
    { variables }
  );
};

export const deleteDocumentTemplate = async (
  organizationId: string,
  templateId: string
) => {
  return makeAuthenticatedRequest<{ ok: boolean }>(
    "DELETE",
    `/v1/document-templates/organizations/${organizationId}/templates/${templateId}/`
  );
};

export const getOrganizationLists = async (organizationId: string) => {
  return makeAuthenticatedRequest<{ lists: TOrganizationList[] }>(
    "GET",
    `/v1/org-lists/organizations/${organizationId}/lists/`
  );
};

export const uploadOrganizationList = async (
  organizationId: string,
  formData: FormData
) => {
  return makeAuthenticatedRequest<{ list: TOrganizationList }>(
    "POST",
    `/v1/org-lists/organizations/${organizationId}/lists/`,
    formData
  );
};

export const saveAttachmentAsOrganizationList = async (
  organizationId: string,
  attachmentId: string,
  name: string
) => {
  return makeAuthenticatedRequest<{
    list: TOrganizationList;
    already_saved: boolean;
  }>(
    "POST",
    `/v1/org-lists/organizations/${organizationId}/lists/from-attachment/`,
    { attachment_id: attachmentId, name }
  );
};

export const getOrganizationList = async (
  organizationId: string,
  listId: string
) => {
  return makeAuthenticatedRequest<{ list: TOrganizationList }>(
    "GET",
    `/v1/org-lists/organizations/${organizationId}/lists/${listId}/`
  );
};

export const patchOrganizationList = async (
  organizationId: string,
  listId: string,
  body: {
    name?: string;
    description?: string;
    is_for_pld?: boolean;
    pld_columns?: { name: string[]; rfc: string[] };
  }
) => {
  return makeAuthenticatedRequest<{ list: TOrganizationList }>(
    "PATCH",
    `/v1/org-lists/organizations/${organizationId}/lists/${listId}/`,
    body
  );
};

export const replaceOrganizationListFile = async (
  organizationId: string,
  listId: string,
  formData: FormData
) => {
  return makeAuthenticatedRequest<{ list: TOrganizationList }>(
    "POST",
    `/v1/org-lists/organizations/${organizationId}/lists/${listId}/file/`,
    formData
  );
};

export const suggestOrganizationListPldColumns = async (
  organizationId: string,
  listId: string
) => {
  return makeAuthenticatedRequest<{
    pld_columns: { name: string[]; rfc: string[] };
  }>(
    "POST",
    `/v1/org-lists/organizations/${organizationId}/lists/${listId}/pld-suggestion/`
  );
};

export const deleteOrganizationList = async (
  organizationId: string,
  listId: string
) => {
  return makeAuthenticatedRequest<{ ok: boolean }>(
    "DELETE",
    `/v1/org-lists/organizations/${organizationId}/lists/${listId}/`
  );
};

export const getOrganizationListRecords = async (
  organizationId: string,
  listId: string,
  page = 1,
  pageSize = 50,
  query?: string
) => {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  const q = (query || "").trim();
  if (q) params.set("q", q);
  return makeAuthenticatedRequest<{
    page: number;
    page_size: number;
    total: number;
    records: TOrganizationListRecord[];
  }>(
    "GET",
    `/v1/org-lists/organizations/${organizationId}/lists/${listId}/records/?${params.toString()}`
  );
};

export const getAgentTemplateAssignments = async (agentSlug: string) => {
  return makeAuthenticatedRequest<{ assignments: TAgentTemplateAssignment[] }>(
    "GET",
    `/v1/document-templates/agents/${agentSlug}/template-assignments/`
  );
};

export const createAgentTemplateAssignment = async (
  agentSlug: string,
  body: {
    template_id: string;
    usage_instructions?: string;
    is_enabled?: boolean;
  }
) => {
  return makeAuthenticatedRequest<{ assignment: TAgentTemplateAssignment }>(
    "POST",
    `/v1/document-templates/agents/${agentSlug}/template-assignments/`,
    body
  );
};

export const deleteAgentTemplateAssignment = async (
  agentSlug: string,
  assignmentId: string
) => {
  return makeAuthenticatedRequest<{ ok: boolean }>(
    "DELETE",
    `/v1/document-templates/agents/${agentSlug}/template-assignments/${assignmentId}/`
  );
};

export const requestVideoGeneration = async (about, duration, orientation) => {
  try {
    const data = { about, duration, orientation };
    const response = await makeAuthenticatedRequest(
      "POST",
      "/v1/tools/videos/",
      data,
      false
    );
    return response;
  } catch (error) {
    logAndRethrow("Error requesting video generation:", error);
  }
};

export const updateAgent = async (agentSlug: string, updatedData: any) => {
  try {
    const endpoint = `/v1/ai_layers/agents/${agentSlug}/`;

    const response = await makeAuthenticatedRequest<any>(
      "PUT",
      endpoint,
      updatedData,
      false
    );

    return response;
  } catch (error) {
    logAndRethrow("Error updating agent:", error);
  }
};

export const regenerateAgentDescription = async (
  agentSlug: string,
  draft?: {
    name?: string;
    act_as?: string;
    system_prompt?: string;
    salute?: string;
  }
) => {
  return makeAuthenticatedRequest<{
    description: string;
    agent: TAgent;
  }>(
    "POST",
    `/v1/ai_layers/agents/${agentSlug}/regenerate-description/`,
    draft || {},
    false
  );
};

export type TAgentPhrase = {
  id: number;
  moment: "start" | "finish" | "fail";
  language: "es" | "en";
  text: string;
  is_custom: boolean;
  audio_url: string | null;
};

export type TAgentPhrases = {
  has_voice: boolean;
  generating: boolean;
  phrases: TAgentPhrase[];
};

export const getAgentPhrases = (agentSlug: string) =>
  makeAuthenticatedRequest<TAgentPhrases>(
    "GET",
    `/v1/ai_layers/agents/${agentSlug}/phrases/`
  ) as Promise<TAgentPhrases>;

export const regenerateAgentPhrases = (agentSlug: string) =>
  makeAuthenticatedRequest<TAgentPhrases>(
    "POST",
    `/v1/ai_layers/agents/${agentSlug}/phrases/`
  ) as Promise<TAgentPhrases>;

export const editAgentPhrase = (
  agentSlug: string,
  phraseId: number,
  text: string
) =>
  makeAuthenticatedRequest<TAgentPhrase>(
    "PUT",
    `/v1/ai_layers/agents/${agentSlug}/phrases/${phraseId}/`,
    { text }
  ) as Promise<TAgentPhrase>;

type TCreateLlmPayload = {
  provider: string;
  slug: string;
  name: string;
  pricing?: Record<string, any>;
};

export const createLLM = async (data: TCreateLlmPayload) => {
  return makeAuthenticatedRequest<TModel>("POST", "/v1/ai_layers/models/", data, false);
};

type TDeleteLlmResponse = {
  status: string;
  deleted: string;
  migrated_agents: number;
  migrated_to: string | null;
};

export const deleteLLM = async (slug: string) => {
  return makeAuthenticatedRequest<TDeleteLlmResponse>("DELETE", `/v1/ai_layers/models/${slug}/`);
};

export const getUser = async () => {
  return makeAuthenticatedRequest<TUserData>("GET", "v1/auth/user/me");
};

export const requestPasswordReset = async (email: string) => {
  const response = await axios.post(`${API_URL}/v1/auth/password-reset/request`, {
    email,
  });
  return response.data;
};

export const confirmPasswordReset = async (data: {
  uid: string;
  token: string;
  new_password: string;
  confirm_password: string;
}) => {
  const response = await axios.post(`${API_URL}/v1/auth/password-reset/confirm`, data);
  return response.data;
};

export const createAgent = async (agent: any) => {
  try {
    const endpoint = `/v1/ai_layers/agents/`;

    const response = await makeAuthenticatedRequest<any>(
      "POST",
      endpoint,
      agent,
      false
    );

    return response;
  } catch (error) {
    logAndRethrow("Error updating agent:", error);
  }
};

export const getVideos = async () => {
  try {
    const response = await makeAuthenticatedRequest<any>(
      "GET",
      "/v1/tools/videos/",
      null,
      false
    );
    return response;
  } catch (error) {
    logAndRethrow("Error fetching videos:", error);
  }
};

export const getMedia = async (
  query: string,
  perPage: number = 15,
  page: number = 1,
  orientation: string = "landscape",
  isPublic: boolean = false
) => {
  try {
    const endpoint = `/v1/tools/media/?query=${encodeURIComponent(query)}&per_page=${perPage}&page=${page}&orientation=${encodeURIComponent(orientation)}`;
    const response = await makeAuthenticatedRequest<any>(
      "GET",
      endpoint,
      null,
      isPublic
    );
    return response;
  } catch (error) {
    logAndRethrow("Error fetching media:", error);
  }
};

export const getWhatsappNumbers = async () => {
  return makeAuthenticatedRequest("GET", "/v1/whatsapp/numbers");
};

export const getWhatsappTemplates = async () => {
  return makeAuthenticatedRequest<{ templates: WhatsappTemplate[] }>(
    "GET",
    "/v1/whatsapp/templates"
  );
};

export type TWhatsappContact = {
  id: number;
  ws_number: number;
  number: string;
  display_name: string;
  user_id: number | null;
  user_email: string | null;
  user_display_name: string | null;
  last_activity_at: string | null;
  created_at: string;
  updated_at: string;
};

export const getWhatsappContacts = async (wsNumberId: number) => {
  return makeAuthenticatedRequest<TWhatsappContact[]>(
    "GET",
    `/v1/whatsapp/numbers/${wsNumberId}/contacts`
  );
};

export const updateWhatsappContact = async (
  contactId: number,
  data: { user_id: number | null }
) => {
  return makeAuthenticatedRequest<TWhatsappContact>(
    "PATCH",
    `/v1/whatsapp/contacts/${contactId}`,
    data
  );
};

export const getWhatsappConversations = async () => {
  return makeAuthenticatedRequest("GET", "/v1/whatsapp/conversations");
};

export const getWhatsappConversationMessages = async (
  conversationId: string
) => {
  return makeAuthenticatedRequest(
    "GET",
    `/v1/whatsapp/conversations/${conversationId}`
  );
};

export const sendMessageToConversation = async (
  conversationId: string,
  message: string
) => {
  return makeAuthenticatedRequest(
    "POST",
    `/v1/whatsapp/conversations/${conversationId}`,
    { message }
  );
};

export const startConversationTakeover = async (conversationId: string) => {
  return makeAuthenticatedRequest(
    "POST",
    `/v1/messaging/conversations/${conversationId}/takeover/`
  );
};

export const releaseConversationTakeover = async (conversationId: string) => {
  return makeAuthenticatedRequest(
    "DELETE",
    `/v1/messaging/conversations/${conversationId}/takeover/`
  );
};

export const sendHumanMessageToConversation = async (
  conversationId: string,
  message: string,
  attachmentIds: string[] = []
) => {
  return makeAuthenticatedRequest(
    "POST",
    `/v1/messaging/conversations/${conversationId}/human-message/`,
    { message, attachment_ids: attachmentIds }
  );
};

export const updateWhatsappNumber = async (numberId: string, data: any) => {
  return makeAuthenticatedRequest(
    "PUT",
    `/v1/whatsapp/numbers/${numberId}`,
    data
  );
};

export const deleteAgent = async (slug: string) => {
  return makeAuthenticatedRequest("DELETE", `/v1/ai_layers/agents/${slug}/`);
};

export const deleteConversation = async (conversationId: string) => {
  return makeAuthenticatedRequest(
    "DELETE",
    `/v1/messaging/conversations/${conversationId}/`
  );
};

export type TConversationFilters = {
  scope?: "personal" | "org";
  search?: string;
  userId?: string;
  sortBy?: "newest" | "oldest";
  orderBy?: "last_interaction" | "created_at" | "messages";
  orderDir?: "asc" | "desc";
  dateFrom?: Date | null;
  dateTo?: Date | null;
  minMessages?: number;
  maxMessages?: number;
  selectedTags?: number[];
  selectedAgents?: number[];
  selectedAlertRules?: string[];
  chatWidgetId?: string;
  wsNumberId?: string;
  channel?: "all" | "app" | "widget" | "whatsapp";
  status?: "active_inactive" | "all" | "active" | "inactive" | "archived" | "deleted";
  messagesSort?: "none" | "asc" | "desc";
};

export type TConversationsResponse = {
  results: TConversation[];
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
  filter_options: {
    users: { id: number; label: string }[];
    whatsapp_lines?: { id: number; label: string }[];
  };
};

export const getConversations = async (
  filters: TConversationFilters = {},
  page: number = 0,
  limit: number = 50
) => {
  const params = new URLSearchParams();
  params.set("scope", filters.scope ?? "org");
  params.set("limit", String(limit));
  params.set("offset", String(page * limit));

  if (filters.status) params.set("status", filters.status);
  if (filters.chatWidgetId) params.set("chat_widget_id", filters.chatWidgetId);
  if (filters.wsNumberId) params.set("ws_number_id", filters.wsNumberId);
  if (filters.channel && filters.channel !== "all") {
    params.set("channel", filters.channel);
  }
  if (filters.search) params.set("search", filters.search);
  if (filters.userId) params.set("user_id", filters.userId);
  if (filters.orderBy) {
    params.set("order_by", filters.orderBy);
    params.set("order_dir", filters.orderDir ?? "desc");
  } else {
    if (filters.sortBy) params.set("sort_by", filters.sortBy);
    if (filters.messagesSort && filters.messagesSort !== "none") {
      params.set("messages_sort", filters.messagesSort);
    }
  }
  if (filters.dateFrom) {
    const d = filters.dateFrom instanceof Date ? filters.dateFrom : new Date(filters.dateFrom);
    params.set("date_from", `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`);
  }
  if (filters.dateTo) {
    const d = filters.dateTo instanceof Date ? filters.dateTo : new Date(filters.dateTo);
    params.set("date_to", `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`);
  }
  if (filters.minMessages != null) {
    params.set("min_messages", String(filters.minMessages));
  }
  if (filters.maxMessages != null) {
    params.set("max_messages", String(filters.maxMessages));
  }
  if (filters.selectedTags?.length) {
    params.set("tags", filters.selectedTags.join(","));
  }
  if (filters.selectedAgents?.length) {
    params.set("agents", filters.selectedAgents.join(","));
  }
  if (filters.selectedAlertRules?.length) {
    params.set("alert_rules", filters.selectedAlertRules.join(","));
  }

  return makeAuthenticatedRequest<TConversationsResponse>(
    "GET",
    `/v1/messaging/conversations?${params.toString()}`
  );
};

export type TConversationStats = {
  total_conversations: number;
  total_messages: number;
  last_7_days: number;
  last_7_days_breakdown: { date: string; count: number }[];
  top_users: { user_id: number; label: string; conversations: number; messages: number }[];
};

export const getConversationStats = async (
  filters: TConversationFilters = {}
): Promise<TConversationStats> => {
  const params = new URLSearchParams();
  params.set("scope", filters.scope ?? "org");
  if (filters.status) params.set("status", filters.status);
  if (filters.chatWidgetId) params.set("chat_widget_id", filters.chatWidgetId);
  if (filters.wsNumberId) params.set("ws_number_id", filters.wsNumberId);
  if (filters.channel && filters.channel !== "all") {
    params.set("channel", filters.channel);
  }
  if (filters.search) params.set("search", filters.search);
  if (filters.userId) params.set("user_id", filters.userId);
  if (filters.dateFrom) {
    const d = filters.dateFrom instanceof Date ? filters.dateFrom : new Date(filters.dateFrom);
    params.set("date_from", `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`);
  }
  if (filters.dateTo) {
    const d = filters.dateTo instanceof Date ? filters.dateTo : new Date(filters.dateTo);
    params.set("date_to", `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`);
  }
  if (filters.minMessages != null) {
    params.set("min_messages", String(filters.minMessages));
  }
  if (filters.maxMessages != null) {
    params.set("max_messages", String(filters.maxMessages));
  }
  if (filters.selectedTags?.length) {
    params.set("tags", filters.selectedTags.join(","));
  }
  if (filters.selectedAgents?.length) {
    params.set("agents", filters.selectedAgents.join(","));
  }
  if (filters.selectedAlertRules?.length) {
    params.set("alert_rules", filters.selectedAlertRules.join(","));
  }
  return makeAuthenticatedRequest<TConversationStats>(
    "GET",
    `/v1/messaging/conversations/stats/?${params.toString()}`
  );
};

export const getAllConversations = async (
  scope: "personal" | "org" = "org",
  options?: {
    chatWidgetId?: number | "none";
    status?: "active_inactive" | "all" | "active" | "inactive" | "archived" | "deleted";
  }
): Promise<TConversation[]> => {
  const filters: TConversationFilters = {
    scope,
    status: options?.status ?? "all",
    chatWidgetId: options?.chatWidgetId ? String(options.chatWidgetId) : undefined,
  };
  const res = await getConversations(filters, 0, 100);
  return res.results;
};

export const bulkConversationAction = async (
  action: "archive" | "unarchive" | "delete",
  conversationIds: string[]
) => {
  return makeAuthenticatedRequest<{
    status: string;
    action: string;
    updated: number;
    skipped: number;
  }>("POST", "/v1/messaging/conversations/bulk/", {
    action,
    conversation_ids: conversationIds,
  });
};

export type TScheduledConversationTask = {
  id: string;
  title?: string | null;
  status: string;
  schedule_type: string;
  timezone: string;
  next_run_at_utc?: string | null;
  next_run_at_local?: string | null;
  schedule_summary?: string | null;
  instruction?: string;
  recurrence?: string | null;
  time_of_day?: string | null;
  weekdays?: number[];
  day_of_month?: number | null;
  cron?: string | null;
  capabilities?: string[];
  agent_slugs?: string[];
  multiagentic_modality?: string | null;
  conversation_id?: string | null;
  conversation_title?: string | null;
};

export type TScheduledTasksListResponse = {
  success: boolean;
  timezone: string;
  tasks: TScheduledConversationTask[];
  count: number;
};

export const listScheduledTasks = async (
  conversationId: string,
  options?: { includeFinished?: boolean; limit?: number }
) => {
  const params = new URLSearchParams();
  if (options?.includeFinished) params.set("include_finished", "true");
  if (options?.limit != null) params.set("limit", String(options.limit));
  const query = params.toString();
  const endpoint = `/v1/messaging/conversations/${conversationId}/scheduled-tasks/${
    query ? `?${query}` : ""
  }`;
  return makeAuthenticatedRequest<TScheduledTasksListResponse>("GET", endpoint);
};

export const listMyScheduledTasks = async (options?: {
  includeFinished?: boolean;
  limit?: number;
}) => {
  const params = new URLSearchParams();
  if (options?.includeFinished) params.set("include_finished", "true");
  if (options?.limit != null) params.set("limit", String(options.limit));
  const query = params.toString();
  const endpoint = `/v1/messaging/scheduled-tasks/${query ? `?${query}` : ""}`;
  return makeAuthenticatedRequest<TScheduledTasksListResponse>("GET", endpoint);
};

export type TGalleryType = "image" | "video" | "audio" | "document";

export type TAttachmentVisibility =
  | "personal"
  | "organization"
  | "roles"
  | "link";

export type TGalleryItem = {
  id: string;
  url: string;
  content_type: string;
  type: TGalleryType;
  name: string;
  prompt: string | null;
  metadata: Record<string, unknown>;
  conversation_id: string;
  conversation_title: string;
  message_id: number | null;
  created_at: string | null;
  visibility?: TAttachmentVisibility;
  belongs_to?: {
    type: string;
    organization?: string | null;
    organization_id?: string | null;
    roles?: { id: string; name: string }[];
  };
  can_manage?: boolean;
  tag_ids?: number[];
};

export type TGalleryListResponse = {
  results: TGalleryItem[];
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
  type: TGalleryType;
  counts?: Record<TGalleryType, number>;
};

export const getGalleryItems = async (options: {
  type: TGalleryType;
  limit?: number;
  offset?: number;
  tag_id?: number | null;
  query?: string;
}) => {
  const params = new URLSearchParams();
  params.set("type", options.type);
  if (options.limit != null) params.set("limit", String(options.limit));
  if (options.offset != null) params.set("offset", String(options.offset));
  if (options.tag_id != null) params.set("tag_id", String(options.tag_id));
  const query = (options.query || "").trim();
  if (query) params.set("q", query);
  return makeAuthenticatedRequest<TGalleryListResponse>(
    "GET",
    `/v1/messaging/gallery/?${params.toString()}`
  );
};

export const getGalleryItem = async (attachmentId: string) => {
  return makeAuthenticatedRequest<{ status: string; item: TGalleryItem }>(
    "GET",
    `/v1/messaging/gallery/${attachmentId}/`
  );
};

export const deleteGalleryItem = async (attachmentId: string) => {
  return makeAuthenticatedRequest<{ status: string; id: string }>(
    "DELETE",
    `/v1/messaging/gallery/${attachmentId}/`
  );
};

export const updateGalleryItemVisibility = async (
  attachmentId: string,
  payload: {
    visibility: TAttachmentVisibility;
    role_ids?: string[];
    tag_ids?: number[];
    name?: string;
  }
) => {
  return makeAuthenticatedRequest<{ status: string; item: TGalleryItem }>(
    "PATCH",
    `/v1/messaging/gallery/${attachmentId}/`,
    payload
  );
};

export const updateGalleryItemTags = async (
  attachmentId: string,
  tag_ids: number[]
) => {
  return makeAuthenticatedRequest<{ status: string; item: TGalleryItem }>(
    "PATCH",
    `/v1/messaging/gallery/${attachmentId}/`,
    { tag_ids }
  );
};

export const cancelScheduledTask = async (taskId: string) => {
  return makeAuthenticatedRequest<{
    success: boolean;
    message: string;
    task_id?: string;
    status?: string;
  }>("DELETE", `/v1/messaging/scheduled-tasks/${taskId}/`);
};

export const getAlerts = async (status?: "all" | "pending" | "resolved" | "dismissed") => {
  const endpoint = status && status !== "all" 
    ? `/v1/messaging/alerts?status=${status}`
    : "/v1/messaging/alerts";
  return makeAuthenticatedRequest<TConversationAlert[]>(
    "GET",
    endpoint
  );
};

export const getAlertStats = async () => {
  return makeAuthenticatedRequest<TAlertStats>(
    "GET",
    "/v1/messaging/alerts/stats/"
  );
};

export const updateAlertStatus = async (
  alertId: string,
  status: "PENDING" | "NOTIFIED" | "RESOLVED" | "DISMISSED"
) => {
  return makeAuthenticatedRequest<TConversationAlert>(
    "PUT",
    `/v1/messaging/alerts/${alertId}/`,
    { status }
  );
};

export const getAlertRules = async () => {
  return makeAuthenticatedRequest<TConversationAlertRule[]>(
    "GET",
    "/v1/messaging/alert-rules/"
  );
};

export const getAlertRule = async (ruleId: string) => {
  return makeAuthenticatedRequest<TConversationAlertRule>(
    "GET",
    `/v1/messaging/alert-rules/${ruleId}/`
  );
};

export const createAlertRule = async (data: {
  name: string;
  trigger: string;
  extractions?: Record<string, any>;
  scope?: "all_conversations" | "selected_agents";
  enabled?: boolean;
  agent_ids?: number[];
}) => {
  return makeAuthenticatedRequest<TConversationAlertRule>(
    "POST",
    "/v1/messaging/alert-rules/",
    data
  );
};

export const updateAlertRule = async (
  ruleId: string,
  data: Partial<{
    name: string;
    trigger: string;
    extractions: Record<string, any>;
    scope: "all_conversations" | "selected_agents";
    enabled: boolean;
    agent_ids: number[];
  }>
) => {
  return makeAuthenticatedRequest<TConversationAlertRule>(
    "PUT",
    `/v1/messaging/alert-rules/${ruleId}/`,
    data
  );
};

export const deleteAlertRule = async (ruleId: string) => {
  return makeAuthenticatedRequest<{ message: string; status: number }>(
    "DELETE",
    `/v1/messaging/alert-rules/${ruleId}/`
  );
};

export const getTags = async () => {
  return makeAuthenticatedRequest<TTag[]>(
    "GET",
    "/v1/messaging/tags/"
  );
};

export const getTag = async (tagId: number) => {
  return makeAuthenticatedRequest<TTag>(
    "GET",
    `/v1/messaging/tags/${tagId}/`
  );
};

export type TTagContentConversation = {
  conversation_id: string;
  title: string;
  summary: string;
  n_messages: number;
  date: string;
};

export type TTagContentDocument = {
  id: number;
  name: string;
  brief: string;
};

export type TTagContentGalleryItem = {
  attachment_id: string;
  kind: string;
  name: string | null;
};

export type TTagContent = {
  conversations: TTagContentConversation[];
  documents: TTagContentDocument[];
  gallery: TTagContentGalleryItem[];
};

export const getTagContent = async (tagId: number) => {
  return makeAuthenticatedRequest<TTagContent>(
    "GET",
    `/v1/messaging/tags/${tagId}/?content=1`
  );
};

export const createTag = async (data: {
  title: string;
  description?: string;
  enabled?: boolean;
}) => {
  return makeAuthenticatedRequest<TTag>(
    "POST",
    "/v1/messaging/tags/",
    data
  );
};

export const updateTag = async (
  tagId: number,
  data: Partial<{
    title: string;
    description: string;
    enabled: boolean;
  }>
) => {
  return makeAuthenticatedRequest<TTag>(
    "PUT",
    `/v1/messaging/tags/${tagId}/`,
    data
  );
};

export const deleteTag = async (tagId: number) => {
  return makeAuthenticatedRequest<{ message: string; status: number }>(
    "DELETE",
    `/v1/messaging/tags/${tagId}/`
  );
};

export const getNotificationRules = async () => {
  return makeAuthenticatedRequest<TNotificationRule[]>(
    "GET",
    "/v1/notify/notification-rules/"
  );
};

export const buildNotificationRuleDraft = async (data: {
  prompt: string;
  alert_rule_id: string;
}) => {
  return makeAuthenticatedRequest<TNotificationRuleBuildResponse>(
    "POST",
    "/v1/notify/notification-rules/build/",
    data
  );
};

export const createNotificationRule = async (
  data: Omit<TNotificationRule, "id" | "organization" | "alert_rule_name" | "notify_to_user_username" | "notify_to_role_name" | "notify_to_org_name" | "created_by" | "created_at" | "updated_at">
) => {
  return makeAuthenticatedRequest<TNotificationRule>(
    "POST",
    "/v1/notify/notification-rules/",
    data
  );
};

export const updateNotificationRule = async (
  ruleId: string,
  data: Partial<TNotificationRule>
) => {
  return makeAuthenticatedRequest<TNotificationRule>(
    "PUT",
    `/v1/notify/notification-rules/${ruleId}/`,
    data
  );
};

export const deleteNotificationRule = async (ruleId: string) => {
  return makeAuthenticatedRequest<{ message: string }>(
    "DELETE",
    `/v1/notify/notification-rules/${ruleId}/`
  );
};

export const getMyNotifications = async (opts?: { unread?: boolean }) => {
  const qs = opts?.unread ? "?unread=true" : "";
  return makeAuthenticatedRequest<TUserNotification[]>(
    "GET",
    `/v1/notify/my-notifications/${qs || ""}`
  );
};

export const markNotificationRead = async (notificationId: string) => {
  return makeAuthenticatedRequest<TUserNotification>(
    "PATCH",
    `/v1/notify/my-notifications/${notificationId}/`,
    {}
  );
};

interface GenerateTrainingDataRequest {
  model_id: string;
  db_model: "conversation" | "document";
  agents: string[];
  completions_target_number?: number;
  only_prompt?: boolean;
}
export const generateTrainingCompletions = async ({
  model_id,
  db_model,
  agents,
  completions_target_number = 30,
  only_prompt = false,
}: GenerateTrainingDataRequest) => {
  return makeAuthenticatedRequest("POST", "/v1/finetuning/generate/", {
    model_id,
    db_model,
    agents,
    completions_target_number,
    only_prompt,
  });
};

export const getUserCompletions = async () => {
  return makeAuthenticatedRequest<TCompletion[]>(
    "GET",
    "/v1/finetuning/completions/"
  );
};

export const getCompletion = async (completionId: string | number) => {
  return makeAuthenticatedRequest<TCompletion>(
    "GET",
    `/v1/finetuning/completions/${completionId}/`
  );
};

export const createCompletion = async (data: {
  prompt: string;
  answer: string;
  agents?: number[];
  context_rules?: import("../types").TCompletionContextRules;
  approved?: boolean;
}) => {
  return makeAuthenticatedRequest<TCompletion>(
    "POST",
    "/v1/finetuning/completions/",
    data
  );
};

export const updateCompletion = async (
  completionId: string,
  data: Partial<{
    prompt: string;
    answer: string;
    approved: boolean;
    agents: number[];
    context_rules: import("../types").TCompletionContextRules;
  }>
) => {
  return makeAuthenticatedRequest<TCompletion>(
    "PUT",
    `/v1/finetuning/completions/${completionId}/`,
    data
  );
};

export const deleteCompletion = async (completionId: string) => {
  return makeAuthenticatedRequest(
    "DELETE",
    `/v1/finetuning/completions/${completionId}/`
  );
};

export const updateConversation = async (conversationId: string, data: any) => {
  return makeAuthenticatedRequest(
    "PUT",
    `/v1/messaging/conversations/${conversationId}/`,
    data
  );
};

type TSuggestionResponse = {
  suggestion: string;
};

export const getSuggestion = async (input: string) => {
  return makeAuthenticatedRequest<TSuggestionResponse>(
    "POST",
    "/v1/messaging/get-suggestion/",
    {
      input,
    }
  );
};

export const updateMessage = async (messageId: number, data: any) => {
  return makeAuthenticatedRequest(
    "PUT",
    `/v1/messaging/messages/${messageId}/`,
    data
  );
};

export const getReactionTemplates = async () => {
  return makeAuthenticatedRequest<TReactionTemplate[]>(
    "GET",
    "/v1/feedback/reaction-templates/"
  );
};

type TCreateReactionData = {
  conversation?: string;
  template: string;
  message?: string;
};
export const createReaction = async (data: TCreateReactionData) => {
  return makeAuthenticatedRequest("POST", "/v1/feedback/reactions/", data);
};

type TGenerateImageResponse = {
  image_url: string;
  image_content_b64: string;
  image_name: string;
};
export const generateImage = async (
  prompt: string,
  message_id: number,
  size: string = "1024x1024",
  model: string = "dall-e-3"
): Promise<TGenerateImageResponse> => {
  return makeAuthenticatedRequest("POST", "/v1/tools/generate_image/", {
    prompt,
    message_id,
    size,
    model,
  });
};

type TPromptNodeData = {
  system_prompt: string;
  model: string;
  user_message: string;
  response_format: "text" | "json";
};

type TPromptNodeResponse = {
  response: string;
};
export const promptNodeAction = async (
  data: TPromptNodeData
): Promise<TPromptNodeResponse> => {
  return makeAuthenticatedRequest("POST", "/v1/tools/prompt_node/", data);
};

export const deleteDocument = async (documentId: number) => {
  return makeAuthenticatedRequest("DELETE", `/v1/rag/documents/${documentId}/`);
};

type TShareConversationResponse = {
  id: string;
};

export const shareConversation = async (
  conversationId: string,
  validUntil: Date | null
) => {
  return makeAuthenticatedRequest<TShareConversationResponse>(
    "POST",
    `/v1/messaging/shared-conversations/`,
    { conversation: conversationId, valid_until: validUntil }
  );
};

export const getSharedConversation = async (id: string) => {
  return makeAuthenticatedRequest(
    "GET",
    `/v1/messaging/shared-conversations/${id}/`,
    null,
    true
  );
};

export type TPublicSignatureRequest = {
  id: string;
  status: "pending" | "signed" | "rejected" | "expired" | "deleted" | "error";
  title: string;
  signatory_name: string;
  organization_name: string;
  widget_id: string | null;
  widget_ready: boolean;
  signer_completed?: boolean;
  waiting_on_others?: boolean;
  mifiel_environment: "production" | "sandbox";
};

export const getPublicSignatureRequest = async (id: string) => {
  return makeAuthenticatedRequest<TPublicSignatureRequest>(
    "GET",
    `/v1/esign/sign/${id}/`,
    null,
    true
  );
};

export type TFileShareFile = {
  id: string;
  name: string;
  content_type: string;
};

export type TFileShare = {
  id: string;
  status: "active" | "expired" | "limit_reached";
  organization_name: string;
  expires_at: string;
  max_downloads: number | null;
  download_count: number;
  files: TFileShareFile[];
  branding: TTenantBranding;
};

export const getFileShare = async (id: string) => {
  return makeAuthenticatedRequest<TFileShare>(
    "GET",
    `/v1/messaging/file-shares/${id}/`,
    null,
    true
  );
};

export const fileShareDownloadURL = (shareId: string, fileId: string) =>
  `${API_URL}/v1/messaging/file-shares/${shareId}/files/${fileId}/`;

export const getUserOrganizations = async () => {
  return makeAuthenticatedRequest<TOrganization[]>(
    "GET",
    "/v1/auth/organizations/"
  );
};

type TGenerateDocumentInput = {
  source_text: string;
  from_type: string;
  to_type: string;
};

export const generateDocument = async (data: TGenerateDocumentInput) => {
  return makeAuthenticatedRequest("POST", "/v1/tools/generate_document/", data);
};
export const downloadFile = async (file_path: string) => {
  const { token } = getToken(false);

  const url = `${API_URL}/v1/tools/download/${file_path}/`;

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: {
        Authorization: `Token ${token}`,
      },
    });

    if (!response.ok) {
      throw new Error(`HTTP error! status: ${response.status}`);
    }

    const blob = await response.blob();
    const link = document.createElement("a");
    link.href = window.URL.createObjectURL(blob);
    // @ts-ignore
    link.download = file_path.split("/").pop();
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);

    return true;
  } catch (error) {
    console.error("Document download failed: ", error);
    return false;
  }
};

export const getBigDocument = async (documentId: string) => {
  return makeAuthenticatedRequest<TDocument>(
    "GET",
    `/v1/rag/documents/${documentId}/chunks/`
  );
};

export const createRandomAgent = async () => {
  return makeAuthenticatedRequest<TAgent>(
    "POST",
    "/v1/ai_layers/agents/create/random/"
  );
};

export const bulkUpdateCompletions = async (data: TCompletion[]) => {
  return makeAuthenticatedRequest(
    "PUT",
    "/v1/finetuning/bulk/completions/",
    data
  );
};

export const bulkDeleteCompletions = async (ids: number[]) => {
  return makeAuthenticatedRequest(
    "DELETE",
    "/v1/finetuning/bulk/completions/",
    { completions_ids: ids }
  );
};

export const deleteMessage = async (messageId: number) => {
  return makeAuthenticatedRequest(
    "DELETE",
    `/v1/messaging/messages/${messageId}/`
  );
};

export const getUserPreferences = async () => {
  return makeAuthenticatedRequest<TUserPreferences>("GET", "/v1/preferences/");
};

export const updateUserPreferences = async (data: any) => {
  return makeAuthenticatedRequest("PUT", "/v1/preferences/", data);
};

type TEditImageData = {
  image: string;
  prompt: string;
  mask?: string;
  steps?: number;
  prompt_upsampling?: boolean;
  guidance?: number;
  output_format?: string;
  safety_tolerance?: number;
};

export const editImage = async (data: TEditImageData) => {
  return makeAuthenticatedRequest("POST", "/v1/tools/image_editor/", data);
};

type TUpdateUserData = {
  username: string;
  email: string;
  profile?: TUserProfile;
  current_password?: string;
  new_password?: string;
};

export const updateUser = async (data: TUpdateUserData) => {
  return makeAuthenticatedRequest<{ message: string; user?: TUserData }>(
    "PUT",
    "/v1/auth/user/me",
    data
  );
};

type TFetchUrlContentResponse = {
  content: string;
};

export const fetchUrlContent = async (url: string) => {
  return makeAuthenticatedRequest<TFetchUrlContentResponse>(
    "POST",
    "/v1/tools/website_fetcher/",
    {
      url,
    }
  );
};

export const generateDocumentBrief = async (documentId: string) => {
  return makeAuthenticatedRequest("PUT", `/v1/rag/documents/${documentId}/`, {
    action: "generate_brief",
  });
};

export const updateDocumentOwnership = async (
  documentId: number | string,
  payload: {
    visibility: "personal" | "organization" | "roles";
    role_ids?: string[];
  }
) => {
  return makeAuthenticatedRequest<TDocument>(
    "PUT",
    `/v1/rag/documents/${documentId}/`,
    {
      action: "update_ownership",
      visibility: payload.visibility,
      role_ids: payload.role_ids ?? [],
    }
  );
};

export const updateDocumentTags = async (
  documentId: number | string,
  tag_ids: number[]
) => {
  return makeAuthenticatedRequest<TDocument>(
    "PUT",
    `/v1/rag/documents/${documentId}/`,
    { tag_ids }
  );
};

type TCreateWebPagePayload = {
  url: string;
  title?: string;
  is_pinned?: boolean;
};

type TUpdateWebPagePayload = Partial<TCreateWebPagePayload>;

export const getWebPages = async (pinned?: boolean) => {
  const params = pinned ? "?pinned=true" : "";
  return makeAuthenticatedRequest<TWebPage[]>(
    "GET",
    `/v1/preferences/webpages/${params}`
  );
};

export const createWebPage = async (data: TCreateWebPagePayload) => {
  return makeAuthenticatedRequest<TWebPage>(
    "POST",
    "/v1/preferences/webpages/",
    data
  );
};

export const updateWebPage = async (id: number, data: TUpdateWebPagePayload) => {
  return makeAuthenticatedRequest<TWebPage>(
    "PATCH",
    `/v1/preferences/webpages/${id}/`,
    data
  );
};

export const deleteWebPage = async (id: number) => {
  return makeAuthenticatedRequest<{ deleted: boolean }>(
    "DELETE",
    `/v1/preferences/webpages/${id}/`
  );
};

type TGenerateVideoData = {
  prompt: string;
  image_b64: string;
  message_id: number;
  ratio: string;
};
export const generateVideo = async (data: TGenerateVideoData) => {
  return makeAuthenticatedRequest(
    "POST",
    "/v1/tools/video_generator/image_to_video/",
    data
  );
};

export type TOrganizationData = {
  name: string;
  description: string;
  timezone?: string;
  watermark_enabled?: boolean;
  watermark_text?: string;
  watermark_settings?: import("../types").TWatermarkSettings;
};

export type TUpdateOrganizationOptions = {
  logoFile?: File;
  deleteLogo?: boolean;
};

export const createOrganization = async (data: TOrganizationData) => {
  return makeAuthenticatedRequest("POST", "/v1/auth/organizations/", data);
};

export const getOrganizationBilling = async (organizationId: string) => {
  return makeAuthenticatedRequest<import("../types").TOrganizationBilling>(
    "GET",
    `/v1/payments/organizations/${organizationId}/billing/`
  );
};

export const buyCredits = async (
  organizationId: string,
  amountUsd: number
): Promise<{ checkout_url: string }> => {
  return makeAuthenticatedRequest(
    "POST",
    `/v1/payments/organizations/${organizationId}/buy-credits/`,
    { amount_usd: amountUsd }
  );
};

export const createCheckoutSession = async (
  organizationId: string,
  planSlug: "organization"
): Promise<{ checkout_url: string }> => {
  return makeAuthenticatedRequest(
    "POST",
    `/v1/payments/organizations/${organizationId}/checkout/`,
    { plan_slug: planSlug }
  );
};

export const createBillingPortalSession = async (
  organizationId: string
): Promise<{ portal_url: string }> => {
  return makeAuthenticatedRequest(
    "POST",
    `/v1/payments/organizations/${organizationId}/billing-portal/`,
    {}
  );
};

export const reactivateOrganizationSubscription = async (
  organizationId: string
): Promise<{ ok: boolean }> => {
  return makeAuthenticatedRequest(
    "POST",
    `/v1/payments/organizations/${organizationId}/subscriptions/reactivate/`,
    {}
  );
};

export const getTenantConfig = async (): Promise<TTenantBranding> => {
  const token =
    typeof window !== "undefined" ? localStorage.getItem("token") : null;
  const { data } = await axios.get<TTenantBranding>(
    `${API_URL}/v1/auth/public/tenant-config`,
    token ? { headers: { Authorization: `Token ${token}` } } : undefined
  );
  return data ?? {};
};

export const getOrganizationTenant = async (
  organizationId: string
): Promise<TOrganizationTenant> => {
  return makeAuthenticatedRequest<TOrganizationTenant>(
    "GET",
    `/v1/auth/organizations/${organizationId}/tenant/`
  );
};

export const updateOrganizationTenant = async (
  organizationId: string,
  data: {
    app_name?: string;
    hide_powered_by?: boolean;
    theme?: { primary_color?: string };
  }
): Promise<TOrganizationTenant> => {
  return makeAuthenticatedRequest<TOrganizationTenant>(
    "PUT",
    `/v1/auth/organizations/${organizationId}/tenant/`,
    data
  );
};

export const claimTenantSubdomain = async (
  organizationId: string,
  subdomain: string
): Promise<TOrganizationTenant> => {
  return makeAuthenticatedRequest<TOrganizationTenant>(
    "POST",
    `/v1/auth/organizations/${organizationId}/tenant/subdomain/`,
    { subdomain }
  );
};

export const releaseTenantSubdomain = async (
  organizationId: string
): Promise<TOrganizationTenant> => {
  return makeAuthenticatedRequest<TOrganizationTenant>(
    "DELETE",
    `/v1/auth/organizations/${organizationId}/tenant/subdomain/`
  );
};

export const deleteOrganization = async (organizationId: string) => {
  return makeAuthenticatedRequest(
    "DELETE",
    `/v1/auth/organizations/${organizationId}/`
  );
};

export const getOrganizationCredentials = async (organizationId: string) => {
  return makeAuthenticatedRequest<TOrganizationCredentials>(
    "GET",
    `/v1/auth/organizations/${organizationId}/credentials/`
  );
};

export const getOrganizationMembers = async (organizationId: string) => {
  return makeAuthenticatedRequest<TOrganizationMember[]>(
    "GET",
    `/v1/auth/organizations/${organizationId}/members/`
  );
};

export const getOrganizationRoles = async (organizationId: string) => {
  return makeAuthenticatedRequest<TOrganizationRole[]>(
    "GET",
    `/v1/auth/organizations/${organizationId}/roles/`
  );
};

export const createOrganizationRole = async (
  organizationId: string,
  data: { name: string; description?: string; enabled?: boolean; capabilities?: string[] }
) => {
  return makeAuthenticatedRequest<TOrganizationRole>(
    "POST",
    `/v1/auth/organizations/${organizationId}/roles/`,
    data
  );
};

export const updateOrganizationRole = async (
  organizationId: string,
  roleId: string,
  data: Partial<{ name: string; description: string; enabled: boolean; capabilities: string[] }>
) => {
  return makeAuthenticatedRequest<TOrganizationRole>(
    "PUT",
    `/v1/auth/organizations/${organizationId}/roles/${roleId}/`,
    data
  );
};

export const deleteOrganizationRole = async (organizationId: string, roleId: string) => {
  return makeAuthenticatedRequest<{ message: string }>(
    "DELETE",
    `/v1/auth/organizations/${organizationId}/roles/${roleId}/`
  );
};

export const getOrganizationRoleAssignments = async (organizationId: string) => {
  return makeAuthenticatedRequest<(TRoleAssignment & { user_id?: number })[]>(
    "GET",
    `/v1/auth/organizations/${organizationId}/roles/assignments/`
  );
};

export const assignRoleToMember = async (
  organizationId: string,
  data: { user_id: number; role_id: string }
) => {
  return makeAuthenticatedRequest<TRoleAssignment>(
    "POST",
    `/v1/auth/organizations/${organizationId}/roles/assignments/`,
    data
  );
};

export const removeRoleAssignment = async (
  organizationId: string,
  opts: { userId: number; assignmentId?: string | null }
) => {
  const params = new URLSearchParams();
  params.set("user_id", String(opts.userId));
  if (opts.assignmentId) {
    params.set("assignment_id", opts.assignmentId);
  }
  return makeAuthenticatedRequest<{ message: string }>(
    "DELETE",
    `/v1/auth/organizations/${organizationId}/roles/assignments/?${params.toString()}`
  );
};

export const deactivateOrganizationMember = async (
  organizationId: string,
  userId: number,
  isActive: boolean
) => {
  return makeAuthenticatedRequest<{ message: string; is_active: boolean }>(
    "PATCH",
    `/v1/auth/organizations/${organizationId}/members/${userId}/`,
    { is_active: isActive }
  );
};

export const removeOrganizationMember = async (
  organizationId: string,
  userId: number
) => {
  return makeAuthenticatedRequest<{ message: string }>(
    "DELETE",
    `/v1/auth/organizations/${organizationId}/members/${userId}/`
  );
};

export const createOrganizationMember = async (
  organizationId: string,
  data: {
    username: string;
    email: string;
    password: string;
    name?: string;
    bio?: string;
    expires_at?: string | null;
  }
) => {
  return makeAuthenticatedRequest<TOrganizationMember>(
    "POST",
    `/v1/auth/organizations/${organizationId}/members/`,
    data
  );
};

export const createOrganizationInvite = async (
  organizationId: string,
  data: {
    email: string;
    name?: string;
    bio?: string;
    expires_at?: string | null;
    role_id?: string | null;
    send_welcome_message?: boolean;
    welcome_phones?: string[];
    welcome_line_ids?: number[];
    welcome_help_text?: string;
    welcome_language?: string;
  }
) => {
  return makeAuthenticatedRequest<{ message: string; invite: TOrganizationInvite }>(
    "POST",
    `/v1/auth/organizations/${organizationId}/invites/`,
    data
  );
};

export const getOrganizationInvites = async (organizationId: string) => {
  return makeAuthenticatedRequest<TOrganizationInvite[]>(
    "GET",
    `/v1/auth/organizations/${organizationId}/invites/`
  );
};

export const revokeOrganizationInvite = async (
  organizationId: string,
  inviteId: string
) => {
  return makeAuthenticatedRequest<{ message: string }>(
    "DELETE",
    `/v1/auth/organizations/${organizationId}/invites/${inviteId}/`
  );
};

export const acceptOrganizationInvite = async (
  organizationId: string,
  inviteId: string
) => {
  return makeAuthenticatedRequest<{
    message: string;
    invite: TOrganizationInvite;
    welcome_queued: boolean;
  }>(
    "POST",
    `/v1/auth/organizations/${organizationId}/invites/${inviteId}/accept/`
  );
};

export const updateOrganizationMemberProfile = async (
  organizationId: string,
  userId: number,
  data: {
    is_active?: boolean;
    expires_at?: string | null;
    name?: string;
    bio?: string;
    phone_numbers?: string[];
  }
) => {
  return makeAuthenticatedRequest<{
    message: string;
    is_active: boolean;
    expires_at: string | null;
    name: string;
    bio: string;
    phone_numbers: { country_code: string; number: string }[];
  }>(
    "PATCH",
    `/v1/auth/organizations/${organizationId}/members/${userId}/`,
    data
  );
};

export type TFeatureFlagInfo = {
  name: string;
  organization_only: boolean;
};

export const getFeatureFlagNames = async () => {
  return makeAuthenticatedRequest<TFeatureFlagInfo[]>("GET", "/v1/auth/feature-flags/names/");
};

export const updateOrganizationCredentials = async (
  organizationId: string,
  data: TOrganizationCredentials
) => {
  return makeAuthenticatedRequest(
    "PUT",
    `/v1/auth/organizations/${organizationId}/credentials/`,
    data
  );
};

export const updateOrganization = async (
  organizationId: string,
  data: TOrganizationData,
  options?: TUpdateOrganizationOptions
): Promise<TOrganization> => {
  const hasLogoFile = options?.logoFile instanceof File;
  const shouldDeleteLogo = options?.deleteLogo === true;
  const needsFormData = hasLogoFile || shouldDeleteLogo;
  
  console.log("🔄 updateOrganization:", {
    organizationId,
    name: data.name,
    hasLogoFile,
    shouldDeleteLogo,
    needsFormData,
    logoFileName: options?.logoFile?.name,
  });
  
  if (needsFormData) {
    const formData = new FormData();
    formData.append("name", data.name ?? "");
    formData.append("description", data.description ?? "");
    if (data.timezone) {
      formData.append("timezone", data.timezone);
    }
    if (data.watermark_enabled !== undefined) {
      formData.append("watermark_enabled", data.watermark_enabled ? "true" : "false");
    }
    if (data.watermark_text !== undefined) {
      formData.append("watermark_text", data.watermark_text);
    }
    if (data.watermark_settings !== undefined) {
      formData.append("watermark_settings", JSON.stringify(data.watermark_settings));
    }
    formData.append("delete_logo", shouldDeleteLogo ? "true" : "false");
    
    if (hasLogoFile && options.logoFile) {
      formData.append("logo", options.logoFile);
      console.log("📎 Added logo to FormData:", options.logoFile.name, options.logoFile.size, "bytes");
    }
    
    console.log("📦 FormData contents:");
    for (const [key, value] of formData.entries()) {
      if (value instanceof File) {
        console.log(`  ${key}: File("${value.name}", ${value.size} bytes, ${value.type})`);
      } else {
        console.log(`  ${key}: "${value}"`);
      }
    }
    
    return makeAuthenticatedRequest<TOrganization>(
      "PUT",
      `/v1/auth/organizations/${organizationId}/`,
      formData
    );
  }
  
  return makeAuthenticatedRequest<TOrganization>(
    "PUT",
    `/v1/auth/organizations/${organizationId}/`,
    data
  );
};

export const deleteTranscriptionJob = async (jobId: number) => {
  return makeAuthenticatedRequest(
    "DELETE",
    `/v1/tools/transcriptions/${jobId}/`
  );
};

export type TVoice = {
  id: string;
  name: string;
  provider: string;
};

export type TVoiceCatalogEntry = {
  id: string;
  name: string;
  slug: string;
  provider: string;
  scope: string;
};

type TGenerateAudioData = {
  text: string;
  voice: TVoice;
  message_id: string;
};

export const generateAudio = async (data: TGenerateAudioData) => {
  return makeAuthenticatedRequest("POST", "/v1/tools/audio_generator/", data);
};

export type TLiveVoiceOptions = {
  default_model: string;
  default_voice: string;
  models: { id: string; name: string; video: boolean }[];
  voices: {
    id: string;
    name: string;
    accent: string | null;
    gender: string | null;
  }[];
};

export const getLiveVoiceOptions = async () => {
  return makeAuthenticatedRequest<TLiveVoiceOptions>(
    "GET",
    "/v1/ai_layers/live/options/"
  );
};

export const getVoices = async () => {
  return makeAuthenticatedRequest<TVoiceCatalogEntry[]>("GET", "/v1/voices/");
};

export type TVoicePreviewResponse = {
  voice_id: string;
  url: string;
};

export const previewVoice = async (voiceId: string) => {
  return makeAuthenticatedRequest<TVoicePreviewResponse>("POST", "/v1/voices/preview/", {
    voice_id: voiceId,
  });
};

export const getUserVoices = async () => {
  return makeAuthenticatedRequest<TVoice[]>("GET", "/v1/preferences/voices/");
};

export const updateUserVoices = async (data: TVoice[]) => {
  return makeAuthenticatedRequest("PUT", "/v1/preferences/voices/", data);
};

export type FeatureFlagStatusResponse = {
  enabled: boolean;
  feature_flag_name: string;
  reason: string;
};

export type TeamFeatureFlagsResponse = {
  feature_flags: Record<string, boolean>;
};

export const checkFeatureFlag = async (
  featureFlagName: string
): Promise<FeatureFlagStatusResponse> => {
  return makeAuthenticatedRequest<FeatureFlagStatusResponse>(
    "GET",
    `/v1/auth/feature-flags/${featureFlagName}/check`
  );
};

export const getTeamFeatureFlags = async (): Promise<TeamFeatureFlagsResponse> => {
  return makeAuthenticatedRequest<TeamFeatureFlagsResponse>(
    "GET",
    "/v1/auth/feature-flags/"
  );
};

export const getChatWidgets = async () => {
  return makeAuthenticatedRequest<TChatWidget[]>(
    "GET",
    "/v1/messaging/widgets/"
  );
};

export const getChatWidget = async (widgetId: number) => {
  return makeAuthenticatedRequest<TChatWidget>(
    "GET",
    `/v1/messaging/widgets/${widgetId}/`
  );
};

export const createChatWidget = async (data: {
  name: string;
  agent_id?: number | null;
  enabled?: boolean;
  avatar_image?: string;
  first_message?: string;
  capabilities?: TWidgetCapability[];
  style?: {
    primary_color?: string;
    theme?: "default" | "light" | "dark";
    show_history?: boolean;
    allow_visitor_attachments?: boolean;
  };
}) => {
  return makeAuthenticatedRequest<TChatWidget>(
    "POST",
    "/v1/messaging/widgets/",
    data
  );
};

export const updateChatWidget = async (
  widgetId: number,
  data: Partial<{
    name: string;
    agent_id: number | null;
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
  }>
) => {
  return makeAuthenticatedRequest<TChatWidget>(
    "PUT",
    `/v1/messaging/widgets/${widgetId}/`,
    data
  );
};

export const deleteChatWidget = async (widgetId: number) => {
  return makeAuthenticatedRequest<{ message: string; status: number }>(
    "DELETE",
    `/v1/messaging/widgets/${widgetId}/`
  );
};

export const uploadChatWidgetAvatar = async (widgetId: number, file: File) => {
  const formData = new FormData();
  formData.append("avatar", file);
  return makeAuthenticatedRequest<TChatWidget>(
    "POST",
    `/v1/messaging/widgets/${widgetId}/avatar/`,
    formData
  );
};

export const deleteChatWidgetAvatar = async (widgetId: number) => {
  return makeAuthenticatedRequest<TChatWidget>(
    "DELETE",
    `/v1/messaging/widgets/${widgetId}/avatar/`
  );
};

export type TAgentTaskInput =
  | { type: "input_text"; text: string }
  | { type: "input_attachment"; attachment_id: string };

export type ClientDatetimePayload = {
  utc_iso: string;
  timezone: string;
  locale: string;
  local_datetime_long: string;
};

export function buildClientDatetimePayload(): ClientDatetimePayload {
  const now = new Date();
  return {
    utc_iso: now.toISOString(),
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    locale: typeof navigator !== "undefined" ? navigator.language : "en",
    local_datetime_long: now.toLocaleString(undefined, {
      weekday: "long",
      year: "numeric",
      month: "long",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
      second: "2-digit",
      timeZoneName: "short",
    }),
  };
}

export type TriggerAgentTaskPayload = {
  conversation_id: string;
  agent_slugs: string[];
  user_inputs: TAgentTaskInput[];
  tool_names?: string[];
  tool_names_by_agent?: Record<string, string[]>;
  multiagentic_modality?: "isolated" | "grupal";
  regenerate_message_id?: number;
  client_datetime?: ClientDatetimePayload;
};

export type TriggerAgentTaskResponse = {
  task_id?: string;
  status: string;
  takeover?: boolean;
  agent_skipped?: boolean;
};

export const uploadMessageAttachments = async (
  conversationId: string,
  attachments: { content: string; name?: string }[]
): Promise<{ attachments: { id: string; url: string }[] }> => {
  return makeAuthenticatedRequest(
    "POST",
    "/v1/messaging/attachments/upload/",
    { conversation_id: conversationId, attachments },
    false
  );
};

export const linkMessageAttachment = async (
  conversationId: string,
  data:
    | { kind: "rag_document"; rag_document_id: number }
    | { kind: "website"; url: string }
    | { kind: "file"; attachment_id: string }
): Promise<{ attachment: { id: string; url?: string } }> => {
  return makeAuthenticatedRequest(
    "POST",
    "/v1/messaging/attachments/link/",
    { conversation_id: conversationId, ...data },
    false
  );
};

export const getAgentSessionsForMessage = async (
  assistantMessageId: number
): Promise<TAgentSession[]> => {
  return makeAuthenticatedRequest<TAgentSession[]>(
    "GET",
    `/v1/ai_layers/agent-sessions/?assistant_message_id=${assistantMessageId}`,
    {},
    false
  );
};

export const getAgentSessionExecutionLogForMessage = async (
  assistantMessageId: number
): Promise<TAgentSessionExecutionLogResponse> => {
  return makeAuthenticatedRequest<TAgentSessionExecutionLogResponse>(
    "GET",
    `/v1/ai_layers/agent-sessions/execution-log/?assistant_message_id=${assistantMessageId}`,
    {},
    false
  );
};

export type ComposerContextSegments = {
  instructions: number;
  tools: number;
  conversation: number;
};

export type ComposerContextAgent = {
  agent_slug: string;
  agent_name: string;
  model_slug: string;
  model_name: string;
  provider: string;
  input_tokens: number;
  context_window: number | null;
  percent: number | null;
  segments?: ComposerContextSegments;
};

export type ComposerContextReport = {
  status: "ready" | "unavailable";
  input_tokens?: number;
  context_window?: number | null;
  percent?: number | null;
  model_name?: string;
  model_slug?: string;
  agent_name?: string;
  agent_slug?: string;
  segments?: ComposerContextSegments;
  agents: ComposerContextAgent[];
};

export const fetchComposerContext = async (payload: {
  conversation_id: string;
  agent_slugs: string[];
  draft_text: string;
  pending_attachments?: { name: string; type: string }[];
  multiagentic_modality?: "isolated" | "grupal";
  client_datetime?: ClientDatetimePayload;
}) => {
  return makeAuthenticatedRequest<ComposerContextReport>(
    "POST",
    "/v1/ai_layers/composer-context/",
    payload
  );
};

export const triggerAgentTask = async (payload: TriggerAgentTaskPayload) => {
  return makeAuthenticatedRequest<TriggerAgentTaskResponse>(
    "POST",
    "/v1/ai_layers/agent-task/conversation/",
    payload
  );
};

export type TriggerPlatformAssistantTaskPayload = {
  conversation_id: string;
  agent_slug: string;
  user_inputs: TAgentTaskInput[];
  regenerate_message_id?: number;
  client_datetime?: ClientDatetimePayload;
};

export const isPlatformAssistant = (agent: { agent_kind?: string }) =>
  agent.agent_kind === "platform_assistant";

export const isComplianceAssistant = (agent: { agent_kind?: string }) =>
  agent.agent_kind === "compliance_assistant";

export const isLockedMasscerAgent = (agent: { agent_kind?: string }) =>
  isPlatformAssistant(agent) || isComplianceAssistant(agent);

export const getOrCreateComplianceConversation = async () => {
  return makeAuthenticatedRequest<TConversation>(
    "GET",
    "/v1/ai_layers/compliance/conversation/"
  );
};

export const restartComplianceConversation = async () => {
  return makeAuthenticatedRequest<TConversation>(
    "POST",
    "/v1/ai_layers/compliance/conversation/"
  );
};

export const triggerPlatformAssistantTask = async (
  payload: TriggerPlatformAssistantTaskPayload
) => {
  return makeAuthenticatedRequest<TriggerAgentTaskResponse>(
    "POST",
    "/v1/ai_layers/agent-task/platform/",
    payload
  );
};

export type TPldInviteSummary = {
  status: string;
  invite_expires_at: string | null;
  accepted_at: string | null;
  email: string;
};

export type TPldEntity = {
  id: string;
  person_type: string;
  relationship: string | null;
  display_name?: string;
  email?: string;
  rfc?: string;
  ppe_screening_enabled?: boolean;
  operations_requested?: boolean;
  operations_skipped?: boolean;
  matrix_profile?: { id: string; name: string } | null;
  metadata: Record<string, string | number | boolean | null | undefined>;
  created_at: string | null;
  updated_at: string | null;
  invite?: TPldInviteSummary | null;
  expedient: {
    id: string;
    status: string;
    vulnerable_activity: string;
    semaphore?: string;
    diligence_level?: number | null;
    recommended_action?: string;
    reasons?: string[];
  } | null;
};

export type TPldNextStep = {
  code: string;
  actor: "reviewer" | "counterparty" | "system" | "done";
  params: {
    count?: number;
    semaphore?: string;
    sent_at?: string | null;
    completed_at?: string | null;
    signers?: {
      name: string;
      email: string;
      status: "pending" | "signed" | "rejected";
      signed_at: string | null;
    }[];
  };
};

export type TPldScreeningReview = {
  decision: "approved" | "info_requested";
  comment: string;
  reviewer: { id: number; name: string; email: string };
  at: string;
  request_id: string | null;
};

export type TPldScreeningRequest = {
  id: string;
  prompt: string;
  status: "open" | "answered";
  text_answer: string;
  document_filename: string;
  created_at: string;
  answered_at: string | null;
};

export type TPldScreeningSubject = {
  key: string;
  name: string;
  rfc: string;
  roles: string[];
  sources: string[];
};

export type TPldEntityProgress = {
  rfc: string;
  steps: { id: string; state: string }[];
  documents: { filled: number; required: number };
  screening_hit_count: number;
  ppe_hit_count: number;
  ppe_status: string;
  matrix: { total: number; color: string } | null;
  reasons: string[];
  signature: { status: string; signer_count: number };
  recommended_action: string;
  semaphore: string;
  screening_verdict: string;
  screening_notes: string;
  screened_at?: string | null;
  next_step?: TPldNextStep;
  screening_reviews?: TPldScreeningReview[];
  screening_requests?: TPldScreeningRequest[];
  screening_searches?: {
    terms: string[];
    subject?: TPldScreeningSubject | null;
    lists: string[];
    hit_count: number;
    checked_at?: string;
    results?: { list_slug: string; list_name: string; hit_count: number }[];
  }[];
  files: {
    documents: {
      id: string;
      slot_key: string;
      document_kind: string;
      original_filename: string;
      file_size: number;
    }[];
    packet: "signed" | "draft" | "";
  };
};

export const getPldEntityProgress = async (entityId: string) => {
  return makeAuthenticatedRequest<TPldEntityProgress>(
    "GET",
    `/v1/compliance/entities/${entityId}/`
  );
};

export const approvePldScreening = async (entityId: string, comment = "") => {
  return makeAuthenticatedRequest<TPldEntityProgress>(
    "POST",
    `/v1/compliance/entities/${entityId}/screening-approval/`,
    { comment }
  );
};

export const requestPldScreeningInfo = async (entityId: string, message: string) => {
  return makeAuthenticatedRequest<TPldEntityProgress>(
    "POST",
    `/v1/compliance/entities/${entityId}/screening-info-request/`,
    { message }
  );
};

export const startPldPpeScreening = async (entityId: string) => {
  return makeAuthenticatedRequest<TPldEntityProgress>(
    "POST",
    `/v1/compliance/entities/${entityId}/ppe-screening/`
  );
};

export const listPldEntities = async () => {
  return makeAuthenticatedRequest<{ results: TPldEntity[] }>(
    "GET",
    "/v1/compliance/entities/"
  );
};

export type TWatchlistSummary = {
  list_slug: string;
  mode: string;
  status: string;
  error: string;
  source_url: string;
  record_count: number;
  date_generated: string;
  ingested_at: string | null;
};

export type TWatchlistHit = {
  list_slug: string;
  list_name?: string;
  organization_id?: string;
  primary_name: string;
  reference_number: string;
  situation: string;
  listed_on: string;
};

export const listComplianceWatchlists = async () => {
  return makeAuthenticatedRequest<{ results: TWatchlistSummary[] }>(
    "GET",
    "/v1/compliance/watchlists/"
  );
};

export const uploadComplianceWatchlist = async (listSlug: string, file: File) => {
  const body = new FormData();
  body.append("list", listSlug);
  body.append("file", file);
  return makeAuthenticatedRequest<{
    status: string;
    list_slug: string;
    record_count: number;
  }>("POST", "/v1/compliance/watchlists/upload/", body);
};

export type TWatchlistRecordPage = {
  list_slug: string;
  record_count: number;
  date_generated: string;
  columns: string[];
  column_kind: "source" | "fields";
  page: number;
  page_size: number;
  total: number;
  records: { id: string; data: Record<string, string> }[];
};

export const getComplianceWatchlistRecords = async (
  listSlug: string,
  page = 1,
  pageSize = 50,
  query?: string
) => {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  const q = (query || "").trim();
  if (q) params.set("q", q);
  return makeAuthenticatedRequest<TWatchlistRecordPage>(
    "GET",
    `/v1/compliance/watchlists/${encodeURIComponent(listSlug)}/records/?${params.toString()}`
  );
};

export const searchComplianceWatchlists = async (query: string, listSlug: string) => {
  const params = new URLSearchParams({ q: query });
  if (listSlug) params.set("list", listSlug);
  return makeAuthenticatedRequest<{
    truncated: boolean;
    results: TWatchlistHit[];
  }>("GET", `/v1/compliance/watchlists/search/?${params.toString()}`);
};

export type TPldRun = {
  id: string;
  version: number;
  status: string;
  created_at: string;
  completed_at: string | null;
  semaphore: string;
  recommended_action: string;
  matrix: { total: number; color: string } | null;
  files: TPldEntityProgress["files"];
};

export const listPldEntityRuns = async (entityId: string) => {
  return makeAuthenticatedRequest<{ results: TPldRun[] }>(
    "GET",
    `/v1/compliance/entities/${entityId}/expedients/`
  );
};

export const startPldEntityRun = async (entityId: string) => {
  return makeAuthenticatedRequest<TPldEntity>(
    "POST",
    `/v1/compliance/entities/${entityId}/expedients/`,
    {}
  );
};

export const downloadPldFile = async (path: string, filename: string) => {
  const { token, tokenType } = getToken(false);
  const response = await fetch(`${API_URL}/v1/compliance/${path}`, {
    headers: { Authorization: `${tokenType} ${token}` },
  });
  if (!response.ok) {
    throw new Error("pld-download-failed");
  }
  const blob = await response.blob();
  const link = document.createElement("a");
  link.href = window.URL.createObjectURL(blob);
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(link.href);
};

export const downloadPldEntityDocument = async (
  entityId: string,
  documentId: string,
  filename: string
) => downloadPldFile(`entities/${entityId}/documents/${documentId}/`, filename);

export const downloadPldEntityPacket = async (entityId: string, signed: boolean) =>
  downloadPldFile(
    `entities/${entityId}/packet/`,
    signed ? "expediente-identificacion-firmado.pdf" : "expediente-identificacion.pdf"
  );

export const downloadPldEntityBundle = async (entityId: string, filename: string) =>
  downloadPldFile(`entities/${entityId}/bundle/`, filename);

export const downloadPldRunPacket = async (
  entityId: string,
  run: TPldRun
) =>
  downloadPldFile(
    `entities/${entityId}/expedients/${run.id}/packet/`,
    run.files.packet === "signed"
      ? `expediente-identificacion-firmado-v${run.version}.pdf`
      : `expediente-identificacion-v${run.version}.pdf`
  );

export const downloadPldRunBundle = async (
  entityId: string,
  run: TPldRun,
  filename: string
) => downloadPldFile(`entities/${entityId}/expedients/${run.id}/bundle/`, filename);

export const downloadPldOrganizationBundle = async () =>
  downloadPldFile("bundle/", "expedientes-pld.zip");

export const startPldProcess = async () => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "POST",
    "/v1/compliance/start-process/",
    {}
  );
};

export const createPldEntity = async (payload: {
  person_type: string;
  relationship: string;
  email: string;
  ppe_screening_enabled?: boolean;
  matrix_profile_id?: string | null;
  metadata: Record<string, string>;
}) => {
  return makeAuthenticatedRequest<TPldEntity>(
    "POST",
    "/v1/compliance/entities/",
    payload
  );
};

export const setPldEntityMatrixProfile = async (
  entityId: string,
  matrixProfileId: string | null
) => {
  return makeAuthenticatedRequest<TPldEntity>(
    "PATCH",
    `/v1/compliance/entities/${entityId}/`,
    { matrix_profile_id: matrixProfileId }
  );
};

export type TPldMatrixRow = {
  slug: string;
  name: string;
  kind: "weight" | "adjustment" | "cutoff";
  points: number;
};

export type TPldMatrixProfile = {
  id: string;
  name: string;
  is_default: boolean;
  points: Record<string, number>;
  entity_count: number;
};

export type TPldMatrix = {
  rows: TPldMatrixRow[];
  profiles: TPldMatrixProfile[];
  can_edit: boolean;
};

export const getPldMatrix = async () => {
  return makeAuthenticatedRequest<TPldMatrix>("GET", "/v1/compliance/matrix/");
};

export const createPldMatrixProfile = async (payload: {
  name: string;
  is_default?: boolean;
  points?: Record<string, number>;
}) => {
  return makeAuthenticatedRequest<TPldMatrix>(
    "POST",
    "/v1/compliance/matrix/",
    payload
  );
};

export const updatePldMatrixProfile = async (
  profileId: string,
  payload: { name?: string; is_default?: boolean; points?: Record<string, number> }
) => {
  return makeAuthenticatedRequest<TPldMatrix>(
    "PATCH",
    `/v1/compliance/matrix/profiles/${profileId}/`,
    payload
  );
};

export const deletePldMatrixProfile = async (profileId: string) => {
  return makeAuthenticatedRequest<TPldMatrix>(
    "DELETE",
    `/v1/compliance/matrix/profiles/${profileId}/`
  );
};

export const deletePldEntity = async (entityId: string) => {
  return makeAuthenticatedRequest<{ ok: boolean }>(
    "DELETE",
    `/v1/compliance/entities/${entityId}/`
  );
};

export const sendPldEntityInvite = async (entityId: string) => {
  return makeAuthenticatedRequest<TPldEntity>(
    "POST",
    `/v1/compliance/entities/${entityId}/invite/`,
    {}
  );
};

export type TPldOperationsTotals = {
  currency: string;
  issued_gross: string;
  issued_adjustments: string;
  issued_net: string;
  received_gross: string;
  received_adjustments: string;
  received_net: string;
  collections: string;
  payments: string;
};

export type TPldOperations = {
  operations_requested: boolean;
  operations_skipped: boolean;
  organization_rfc: string;
  counterparty_rfc: string;
  coverage: string;
  batch: {
    id: string;
    status: string;
    source?: string;
    original_filename?: string;
    accepted_count: number;
    duplicate_count: number;
    conflict_count: number;
    rejected_count: number;
    out_of_scope_count: number;
    error?: string;
  } | null;
  totals: TPldOperationsTotals[];
};

export const getPldOperations = async (entityId: string) => {
  return makeAuthenticatedRequest<TPldOperations>(
    "GET",
    `/v1/compliance/entities/${entityId}/cfdi-operations/`
  );
};

export const updatePldOperations = async (
  entityId: string,
  payload: {
    operations_requested?: boolean;
    rfc?: string;
    organization_rfc?: string;
  }
) => {
  return makeAuthenticatedRequest<TPldEntity>(
    "PATCH",
    `/v1/compliance/entities/${entityId}/`,
    payload
  );
};

export type TPldRfcChangeCheck = {
  reason_required: boolean;
  vouchers: number;
  acts: number;
};

export const savePldRfc = async (
  entityId: string,
  payload: {
    rfc?: string;
    organization_rfc?: string;
    rfc_change_confirmed?: boolean;
    rfc_change_reason?: string;
  }
): Promise<TPldRfcChangeCheck | null> => {
  try {
    await makeAuthenticatedRequest<TPldEntity>(
      "PATCH",
      `/v1/compliance/entities/${entityId}/`,
      payload
    );
    return null;
  } catch (error) {
    if (
      axios.isAxiosError(error) &&
      error.response?.data?.error === "rfc-change-needs-confirm"
    ) {
      return error.response.data as TPldRfcChangeCheck;
    }
    throw error;
  }
};

export const uploadPldCfdiBatch = async (entityId: string, file: File) => {
  const body = new FormData();
  body.append("file", file);
  return makeAuthenticatedRequest<{ batch: { id: string; status: string } }>(
    "POST",
    `/v1/compliance/entities/${entityId}/cfdi-batches/`,
    body
  );
};

export const uploadMyPldCfdiBatch = async (entityId: string, file: File) => {
  const body = new FormData();
  body.append("file", file);
  return makeAuthenticatedRequest<{ batch: { id: string; status: string } }>(
    "POST",
    `/v1/compliance/my-expedients/${entityId}/cfdi-batches/`,
    body
  );
};

export type TPldFinding = {
  code: string;
  state: string;
  amount: string | null;
  limit: string | null;
  uma: string | null;
  umas: number | null;
};

export type TPldCatalogLine = {
  operator: ">=" | ">" | "always" | "condition";
  umas: number | null;
  mxn: string | null;
};

export type TPldThresholds = {
  catalog: { version: string; status: string; cutoff: string; uma: string | null };
  activities: {
    code: string;
    label: string;
    identify: TPldCatalogLine;
    notice: TPldCatalogLine;
    art32: TPldCatalogLine | null;
    accumulate: boolean;
    note: string;
  }[];
  profile: { status: string; months: { month: string; total: string; over: boolean }[] };
  beneficial_owner: { status: string; names: string[] };
  acts: {
    id: string;
    activity: string;
    legal_date: string;
    base_mxn: string | null;
    vat_mxn: string | null;
    instrument: string;
    findings: TPldFinding[];
    evidence: { id: string; kind: string; filename: string }[];
  }[];
  movements: {
    id: string;
    booked_on: string;
    direction: string;
    amount: string;
    currency: string;
    reference: string;
    match_status: string;
    act_id: string | null;
  }[];
  reviews: {
    id: string;
    act_id: string | null;
    finding_code: string;
    note: string;
    catalog_version: string;
    reviewer: string;
  }[];
  vouchers: TPldVoucher[];
  suggested_activity: string | null;
};

export type TPldVoucher = {
  id: string;
  uuid: string;
  voucher_type: string;
  direction: "issued" | "received";
  total: string | null;
  concept_base: string | null;
  transferred_tax: string | null;
  forma_pago: string;
  metodo_pago: string;
  currency: string;
  issued_at: string | null;
  act_id: string | null;
};

export const getPldThresholds = async (entityId: string) => {
  return makeAuthenticatedRequest<TPldThresholds>(
    "GET",
    `/v1/compliance/entities/${entityId}/thresholds/`
  );
};

export const createPldAct = async (
  entityId: string,
  payload: {
    activity: string;
    legal_date: string;
    base_mxn?: string;
    vat_mxn?: string;
    instrument?: string;
    voucher_id?: string;
  }
) => {
  return makeAuthenticatedRequest<TPldThresholds>(
    "POST",
    `/v1/compliance/entities/${entityId}/acts/`,
    payload
  );
};

export const savePldMonthlyProfile = async (entityId: string, declaredMonthlyMxn: string) => {
  return makeAuthenticatedRequest<TPldThresholds>(
    "POST",
    `/v1/compliance/entities/${entityId}/threshold-profile/`,
    { declared_monthly_mxn: declaredMonthlyMxn }
  );
};

export const uploadPldBankCsv = async (entityId: string, file: File) => {
  const body = new FormData();
  body.append("file", file);
  return makeAuthenticatedRequest<TPldThresholds>(
    "POST",
    `/v1/compliance/entities/${entityId}/bank-movements/`,
    body
  );
};

export const confirmPldBankMovement = async (entityId: string, movementId: string) => {
  return makeAuthenticatedRequest<TPldThresholds>(
    "POST",
    `/v1/compliance/entities/${entityId}/bank-movements/${movementId}/confirm/`,
    {}
  );
};

export const uploadPldActEvidence = async (
  entityId: string,
  actId: string,
  kind: string,
  file: File
) => {
  const body = new FormData();
  body.append("kind", kind);
  body.append("file", file);
  return makeAuthenticatedRequest<TPldThresholds>(
    "POST",
    `/v1/compliance/entities/${entityId}/acts/${actId}/evidence/`,
    body
  );
};

export const savePldThresholdReview = async (
  entityId: string,
  payload: { act_id: string; finding_code: string; note: string }
) => {
  return makeAuthenticatedRequest<TPldThresholds>(
    "POST",
    `/v1/compliance/entities/${entityId}/threshold-reviews/`,
    payload
  );
};

export const downloadPldThresholdReport = async (entityId: string) =>
  downloadPldFile(`entities/${entityId}/thresholds/report/`, "reporte-pld.txt");

export const skipMyPldOperations = async (entityId: string) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "skip_operations" }
  );
};

export const acceptPldInvite = async (token: string) => {
  return makeAuthenticatedRequest<{ ok: boolean }>(
    "POST",
    "/v1/compliance/invites/accept/",
    { token }
  );
};

export type TPldExpedientDocument = {
  id: string;
  slot_key: string;
  document_kind: string;
  original_filename: string;
  content_type: string;
  file_size: number;
  file_sha256?: string;
  updated_at: string | null;
  extraction_status?: string;
  extracted_at?: string | null;
  extracted_payload?: Record<string, unknown>;
  extraction_error?: string;
  curp_check?: Record<string, unknown>;
  ine_check?: Record<string, unknown>;
  notice_check?: {
    state: "over" | "under" | "pending";
    base_mxn: string | null;
    limit_mxn: string;
    uma: string;
  } | null;
};

export type TPldDocumentSlot = {
  slot_key: string;
  document_kind: string;
  required: boolean;
  label_name?: string;
  document: TPldExpedientDocument | null;
};

export type TMyPldExpedient = {
  id: string;
  name: string;
  organization_name: string;
  person_type: string;
  relationship: string | null;
  email?: string;
  ppe_screening_enabled?: boolean;
  operations_requested?: boolean;
  operations_skipped?: boolean;
  operations?: TPldOperations | null;
  metadata?: Record<string, unknown>;
  expedient: {
    id: string;
    status: string;
    prequalification_status?: string;
    prequalified_at?: string | null;
    prequalification?: {
      verdict?: string;
      summary?: string;
      debug?: {
        findings?: {
          code?: string;
          severity?: string;
          target?: string;
          summary?: string;
          evidence?: string;
          source_ids?: string[];
        }[];
      };
    };
    screening_status?: string;
    screened_at?: string | null;
    screening?: {
      verdict?: string;
      summary?: string;
      review_pending?: boolean;
      checks?: { role: string; name: string; rfc: string; hit_count: number }[];
      searches?: {
        terms: string[];
        lists: string[];
        hit_count: number;
        checked_at?: string;
        results?: { list_slug: string; list_name: string; hit_count: number }[];
      }[];
    };
    ppe_status?: string;
    ppe?: {
      checks?: { role: string; name: string; hit_count: number; top_caption?: string }[];
    };
    matrix?: {
      total: number;
      inherent: number;
      adjustments_total: number;
      color: string;
      city_index?: number | null;
      vulnerable?: boolean;
      cfdi_over_notice?: boolean;
      lines?: { slug: string; rating: number; weight: number; points: number }[];
      adjustments?: { slug: string; points: number }[];
    } | null;
    signing?: {
      status?: string;
      url?: string;
      title?: string;
      signer_count?: number;
      you_signed?: boolean;
      email?: string;
    } | null;
    packet_ready?: boolean;
    packet_status?: "writing" | "ready" | "failed" | "";
  } | null;
  document_slots?: TPldDocumentSlot[];
  vulnerable_activity?: {
    fraction: string;
    activity: string;
    notice_uma: number | null;
    notice_mxn: number | null;
    notice_note?: string;
    keyword?: string;
  } | null;
  vulnerable_activity_guess?: {
    fraction: string;
    activity: string;
    keyword?: string;
    notice_uma?: number | null;
    notice_mxn?: number | null;
  } | null;
  vulnerable_activity_catalog?: {
    fraction: string;
    activity: string;
    notice_uma: number | null;
    notice_mxn: number | null;
    notice_note?: string;
  }[];
  clarification_requests?: TPldClarificationRequest[];
  runs?: TPldRun[];
};

export type TPldClarificationRequest = {
  id: string;
  stage: string;
  prompt: string;
  answer_type: "text" | "document" | "either" | string;
  target?: string;
  status: string;
  text_answer?: string;
  text_review?: string;
  slot_key: string;
  document?: TPldExpedientDocument | null;
  answered_at?: string | null;
};

export const listMyPldExpedients = async () => {
  return makeAuthenticatedRequest<{ results: TMyPldExpedient[] }>(
    "GET",
    "/v1/compliance/my-expedients/"
  );
};

export type TPostalLookup = {
  found: boolean;
  state?: string;
  municipality?: string;
  city?: string;
  neighborhoods?: string[];
};

export const lookupPostalCode = async (country: string, postalCode: string) => {
  const params = new URLSearchParams({
    country,
    postal_code: postalCode,
  });
  return makeAuthenticatedRequest<TPostalLookup>(
    "GET",
    `/v1/compliance/postal-lookup/?${params.toString()}`
  );
};

export const getMyPldExpedient = async (entityId: string) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "GET",
    `/v1/compliance/my-expedients/${entityId}/`
  );
};

export const updateMyPldExpedient = async (
  entityId: string,
  metadata: Record<string, unknown>
) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { metadata }
  );
};

export const confirmMyPldDocuments = async (entityId: string) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "confirm_documents", truthfulness_accepted: true }
  );
};

export const saveMyPldRiskDeclarations = async (
  entityId: string,
  body: {
    declares_pep?: boolean;
    partners_pep?: boolean | null;
    partners_pep_names?: string | null;
    third_party_payments?: boolean;
    foreign_operations?: boolean;
    foreign_countries?: string | null;
  }
) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "save_risk_declarations", ...body }
  );
};

export const finishMyPldNoticeInvoices = async (entityId: string) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "finish_notice_invoices" }
  );
};

export const resetMyPldExpedient = async (entityId: string) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "reset_expedient" }
  );
};

export const regenerateMyPldPacket = async (entityId: string) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "regenerate_packet" }
  );
};

export const rerunMyPldPpe = async (entityId: string) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "POST",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "rerun_ppe" }
  );
};

export const rerunMyPldPrequalification = async (entityId: string) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "rerun_prequalification" }
  );
};

export const fetchMyPldPacketPages = async (entityId: string) => {
  return makeAuthenticatedRequest<{ pages: string[] }>(
    "GET",
    `/v1/compliance/my-expedients/${entityId}/packet/?preview=pages`
  );
};

export const fetchMyPldPacketBlob = async (entityId: string) => {
  const { token, tokenType } = getToken(false);
  const response = await fetch(
    `${API_URL}/v1/compliance/my-expedients/${entityId}/packet/`,
    { headers: { Authorization: `${tokenType} ${token}` } }
  );
  if (!response.ok) {
    throw new Error("packet-download-failed");
  }
  const raw = await response.blob();
  return new Blob([raw], { type: "application/pdf" });
};

export const startMyPldRun = async (entityId: string) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "start_new_run" }
  );
};

export const downloadMyPldRunPacket = async (entityId: string, run: TPldRun) =>
  downloadPldFile(
    `my-expedients/${entityId}/expedients/${run.id}/packet/`,
    run.files.packet === "signed"
      ? `expediente-identificacion-firmado-v${run.version}.pdf`
      : `expediente-identificacion-v${run.version}.pdf`
  );

export const downloadMyPldPacket = async (entityId: string) => {
  const blob = await fetchMyPldPacketBlob(entityId);
  const link = document.createElement("a");
  link.href = window.URL.createObjectURL(blob);
  link.download = "expediente-identificacion.pdf";
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(link.href);
};

export const answerMyPldClarification = async (
  entityId: string,
  requestId: string,
  text: string
) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "PATCH",
    `/v1/compliance/my-expedients/${entityId}/`,
    { action: "answer_clarification", request_id: requestId, text }
  );
};

export const uploadMyPldExpedientDocument = async (
  entityId: string,
  slotKey: string,
  file: File,
  language = "en"
) => {
  const formData = new FormData();
  formData.append("slot_key", slotKey);
  formData.append("file", file);
  formData.append("language", language);
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "POST",
    `/v1/compliance/my-expedients/${entityId}/documents/`,
    formData
  );
};

export const deleteMyPldExpedientDocument = async (
  entityId: string,
  documentId: string
) => {
  return makeAuthenticatedRequest<TMyPldExpedient>(
    "DELETE",
    `/v1/compliance/my-expedients/${entityId}/documents/${documentId}/`
  );
};

export const triggerComplianceAssistantTask = async (
  payload: TriggerPlatformAssistantTaskPayload
) => {
  return makeAuthenticatedRequest<TriggerAgentTaskResponse>(
    "POST",
    "/v1/ai_layers/agent-task/compliance/",
    payload
  );
};

export const cancelAgentTask = async (conversationId: string) => {
  return makeAuthenticatedRequest<{ status: string; sessions_cancelled: number }>(
    "POST",
    "/v1/ai_layers/agent-task/cancel/",
    { conversation_id: conversationId }
  );
};

export const getAgentTaskStatus = async (conversationId: string) => {
  return makeAuthenticatedRequest<{
    conversation_id: string;
    active: boolean;
    compacting?: boolean;
  }>(
    "GET",
    `/v1/ai_layers/agent-task/status/?conversation_id=${encodeURIComponent(conversationId)}`,
  );
};

export type TMCPCredentialSummary = {
  id: string;
  name: string;
  created_at: string;
  last_used_at: string | null;
  allowed_agent_slugs: string[];
  allowed_tool_names: string[];
  key_prefix: string | null;
  auth_via_oauth?: boolean;
};

export type TMCPCredentialCreated = {
  id: string;
  name: string;
  key: string;
  mcp_url: string;
  allowed_agent_slugs: string[];
  allowed_tool_names: string[];
  mcp_config: {
    mcpServers: Record<
      string,
      { url: string; headers: { Authorization: string } }
    >;
  };
  claude_instructions: string;
};

export type TMCPToolPresetGroup = {
  group: string;
  items: string[];
};

export type TAgentToolGroupsResponse = {
  groups: TMCPToolPresetGroup[];
  user_required?: string[];
  widget_unavailable?: string[];
};

export type TMCPToolPresets = {
  presets: Record<string, string[]>;
  groups: TMCPToolPresetGroup[];
  all_tools: string[];
};

export const listMCPCredentials = async () => {
  return makeAuthenticatedRequest<{ credentials: TMCPCredentialSummary[] }>(
    "GET",
    "/v1/ai_layers/mcp/credentials/"
  );
};

export const createMCPCredential = async (payload: {
  name: string;
  allowed_agent_slugs?: string[];
  allowed_tool_names?: string[];
}) => {
  return makeAuthenticatedRequest<TMCPCredentialCreated>(
    "POST",
    "/v1/ai_layers/mcp/credentials/",
    payload
  );
};

export const updateMCPCredential = async (
  credentialId: string,
  payload: {
    name?: string;
    allowed_agent_slugs?: string[];
    allowed_tool_names?: string[];
  }
) => {
  return makeAuthenticatedRequest<TMCPCredentialSummary>(
    "PATCH",
    `/v1/ai_layers/mcp/credentials/${credentialId}/`,
    payload
  );
};

export const getMCPToolPresets = async () => {
  return makeAuthenticatedRequest<TMCPToolPresets>(
    "GET",
    "/v1/ai_layers/mcp/tool-presets/"
  );
};

export const getAgentToolGroups = async () => {
  return makeAuthenticatedRequest<TAgentToolGroupsResponse>(
    "GET",
    "/v1/ai_layers/agents/tool-groups/"
  );
};

export const revokeMCPCredential = async (credentialId: string) => {
  return makeAuthenticatedRequest<{ status: string; id: string }>(
    "DELETE",
    `/v1/ai_layers/mcp/credentials/${credentialId}/`
  );
};

export const getMCPConnectionConfig = async (credentialId: string) => {
  return makeAuthenticatedRequest<{
    mcp_url: string;
    key: string;
    name: string;
    mcp_config_json: string;
    claude_instructions: string;
  }>("GET", `/v1/ai_layers/mcp/connection-config/?credential_id=${credentialId}`);
};

export type TOAuthAuthorizeRequest = {
  id: string;
  client_name: string;
  client_id: string;
  scope: string;
  resource: string;
  redirect_uri: string;
  state: string;
  agents: Array<{ slug: string; name: string }>;
  tool_presets: Array<{ group: string; items: string[] }>;
};

export const getOAuthAuthorizeRequest = async (requestId: string) => {
  return makeAuthenticatedRequest<TOAuthAuthorizeRequest>(
    "GET",
    `/v1/mcp_oauth/authorize-request/${requestId}/`
  );
};

export const approveOAuthAuthorizeRequest = async (
  requestId: string,
  payload: {
    credential_name?: string;
    allowed_agent_slugs?: string[];
    allowed_tool_names?: string[];
  }
) => {
  return makeAuthenticatedRequest<{ redirect_url: string }>(
    "POST",
    `/v1/mcp_oauth/authorize-request/${requestId}/approve/`,
    payload
  );
};

export const denyOAuthAuthorizeRequest = async (requestId: string) => {
  return makeAuthenticatedRequest<{ redirect_url: string }>(
    "POST",
    `/v1/mcp_oauth/authorize-request/${requestId}/deny/`,
    {}
  );
};

export type TOAuthClientSummary = {
  id: string;
  client_id: string;
  client_name: string;
  redirect_uris: string[];
  token_endpoint_auth_method: string;
  created_at: string;
};

export type TOAuthClientCreated = TOAuthClientSummary & {
  client_secret?: string;
  mcp_url?: string;
};

export const listOAuthClients = async () => {
  return makeAuthenticatedRequest<{ mcp_url: string; clients: TOAuthClientSummary[] }>(
    "GET",
    "/v1/mcp_oauth/clients/"
  );
};

export const createOAuthClient = async (payload: {
  client_name: string;
  redirect_uris: string[];
  confidential?: boolean;
}) => {
  return makeAuthenticatedRequest<TOAuthClientCreated>(
    "POST",
    "/v1/mcp_oauth/clients/",
    payload
  );
};

export const revokeOAuthClient = async (clientId: string) => {
  return makeAuthenticatedRequest<{ status: string; id: string }>(
    "DELETE",
    `/v1/mcp_oauth/clients/${clientId}/`
  );
};

export const getAssignments = async (params?: {
  status?: string;
  key?: string;
}) => {
  const search = new URLSearchParams();
  if (params?.status) search.set("status", params.status);
  if (params?.key) search.set("key", params.key);
  const qs = search.toString();
  return makeAuthenticatedRequest<import("../types/assignments").TUserAssignmentsListResponse>(
    "GET",
    `v1/assignments${qs ? `?${qs}` : ""}`
  );
};

export const getAssignment = async (assignmentId: string) => {
  return makeAuthenticatedRequest<import("../types/assignments").TUserAssignment>(
    "GET",
    `v1/assignments/${assignmentId}/`
  );
};

export const updateAssignmentStep = async (
  assignmentId: string,
  stepId: string,
  status: "pending" | "in_progress" | "done"
) => {
  return makeAuthenticatedRequest<import("../types/assignments").TUserAssignment>(
    "PATCH",
    `v1/assignments/${assignmentId}/steps/${encodeURIComponent(stepId)}/`,
    { status }
  );
};

export const archiveAssignment = async (assignmentId: string) => {
  return makeAuthenticatedRequest<import("../types/assignments").TUserAssignment>(
    "POST",
    `v1/assignments/${assignmentId}/archive/`,
    {}
  );
};

export type IntegrationOwnerType = "user" | "organization";

export type TIntegration = {
  id: number;
  provider: string;
  owner_type: IntegrationOwnerType;
  owner_label: string;
  account_email: string;
  account_label: string;
  status: string;
  scopes: string;
  metadata: Record<string, unknown>;
  expires_at: string | null;
  is_expired: boolean;
  connected: boolean;
  created_at: string;
  updated_at: string;
};

export const getIntegrations = async () => {
  return makeAuthenticatedRequest<{ integrations: TIntegration[] }>(
    "GET",
    "v1/integrations/"
  );
};

export const connectIntegration = async (
  provider: string,
  owner: IntegrationOwnerType,
  returnTo?: string
) => {
  const params = new URLSearchParams({ owner });
  if (returnTo) {
    params.set("return_to", returnTo);
  }
  return makeAuthenticatedRequest<{
    authorization_url: string;
    owner_type: IntegrationOwnerType;
    provider: string;
  }>("GET", `v1/integrations/${provider}/connect/?${params.toString()}`);
};

export const disconnectIntegration = async (
  provider: string,
  owner: IntegrationOwnerType
) => {
  return makeAuthenticatedRequest<{ success: boolean; disconnected: boolean }>(
    "POST",
    `v1/integrations/${provider}/disconnect/`,
    { owner }
  );
};

export type TDriveFile = {
  id: string;
  name: string;
  mimeType: string;
  modifiedTime?: string;
};

export const listDriveFiles = async (
  owner: IntegrationOwnerType = "user",
  limit = 50
) => {
  const params = new URLSearchParams({ owner, limit: String(limit) });
  return makeAuthenticatedRequest<{ files: TDriveFile[]; owner_type: IntegrationOwnerType }>(
    "GET",
    `v1/integrations/google_drive/files/?${params.toString()}`
  );
};

export const importDriveFile = async (
  fileId: string,
  owner: IntegrationOwnerType = "user"
) => {
  return makeAuthenticatedRequest<{ document: TDocument; created: boolean }>(
    "POST",
    "v1/integrations/google_drive/import/",
    { file_id: fileId, owner }
  );
};

export const syncDriveDocument = async (documentId: number | string) => {
  return makeAuthenticatedRequest<TDocument>(
    "POST",
    `v1/rag/documents/${documentId}/sync-drive/`,
    {}
  );
};

export type TGoogleCalendarListItem = {
  id: string;
  summary?: string;
  description?: string;
  primary?: boolean;
  accessRole?: string;
};

export type TGoogleCalendarEventTime = {
  dateTime?: string;
  timeZone?: string;
  date?: string;
};

export type TGoogleCalendarEvent = {
  id?: string;
  summary?: string;
  description?: string;
  location?: string;
  htmlLink?: string;
  status?: string;
  start?: TGoogleCalendarEventTime;
  end?: TGoogleCalendarEventTime;
  attendees?: { email?: string }[];
};

export const listGoogleCalendars = async (owner: IntegrationOwnerType = "user") => {
  const params = new URLSearchParams({ owner });
  return makeAuthenticatedRequest<{
    calendars: TGoogleCalendarListItem[];
    owner_type: IntegrationOwnerType;
  }>("GET", `v1/integrations/google_calendar/calendars/?${params.toString()}`);
};

export const listGoogleCalendarEvents = async (
  owner: IntegrationOwnerType = "user",
  options?: {
    calendarId?: string;
    timeMin?: string;
    timeMax?: string;
    maxResults?: number;
  }
) => {
  const params = new URLSearchParams({ owner });
  if (options?.calendarId) params.set("calendar_id", options.calendarId);
  if (options?.timeMin) params.set("time_min", options.timeMin);
  if (options?.timeMax) params.set("time_max", options.timeMax);
  if (options?.maxResults != null) {
    params.set("max_results", String(options.maxResults));
  }
  return makeAuthenticatedRequest<{
    events: TGoogleCalendarEvent[];
    owner_type: IntegrationOwnerType;
    calendar_id: string;
  }>("GET", `v1/integrations/google_calendar/events/?${params.toString()}`);
};

export const createGoogleCalendarEvent = async (
  payload: TGoogleCalendarEvent & {
    owner: IntegrationOwnerType;
    calendar_id?: string;
  }
) => {
  return makeAuthenticatedRequest<{ event: TGoogleCalendarEvent }>(
    "POST",
    "v1/integrations/google_calendar/events/",
    payload
  );
};

export const updateGoogleCalendarEvent = async (
  eventId: string,
  payload: Partial<TGoogleCalendarEvent> & {
    owner: IntegrationOwnerType;
    calendar_id?: string;
  }
) => {
  return makeAuthenticatedRequest<{ event: TGoogleCalendarEvent }>(
    "PATCH",
    `v1/integrations/google_calendar/events/${encodeURIComponent(eventId)}/`,
    payload
  );
};

export const deleteGoogleCalendarEvent = async (
  eventId: string,
  owner: IntegrationOwnerType = "user",
  calendarId = "primary"
) => {
  const params = new URLSearchParams({ owner, calendar_id: calendarId });
  return makeAuthenticatedRequest<{ success: boolean; deleted: boolean }>(
    "DELETE",
    `v1/integrations/google_calendar/events/${encodeURIComponent(eventId)}/?${params.toString()}`
  );
};

export const getOrganizationDataPolicy = async (organizationId: string) => {
  return makeAuthenticatedRequest<TOrganizationDataPolicy>(
    "GET",
    `v1/data-governance/organizations/${organizationId}/policy/`
  );
};

export const updateOrganizationDataPolicy = async (
  organizationId: string,
  data: {
    deleted_conversation_retention_days?: number | null;
    attachment_retention_days?: number | null;
    anonymize_model_inputs?: boolean;
  }
) => {
  return makeAuthenticatedRequest<TOrganizationDataPolicy>(
    "PATCH",
    `v1/data-governance/organizations/${organizationId}/policy/`,
    data
  );
};

export const listDataExportJobs = async (organizationId: string) => {
  return makeAuthenticatedRequest<TDataExportJob[]>(
    "GET",
    `v1/data-governance/organizations/${organizationId}/exports/`
  );
};

export const createDataExportJob = async (
  organizationId: string,
  body: {
    notify_via: "app" | "email" | "both";
    manifest: TDataExportManifest;
  }
) => {
  return makeAuthenticatedRequest<TDataExportJob>(
    "POST",
    `v1/data-governance/organizations/${organizationId}/exports/`,
    body
  );
};

export const downloadDataExport = async (
  organizationId: string,
  jobId: string
) => {
  const token = localStorage.getItem("token");
  if (!token) throw new Error("No token found");
  const url = `${API_URL}/v1/data-governance/organizations/${organizationId}/exports/${jobId}/download/`;
  const response = await fetch(url, {
    headers: { Authorization: `Token ${token}` },
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error((err as { error?: string }).error || "Download failed");
  }
  const blob = await response.blob();
  const link = document.createElement("a");
  link.href = window.URL.createObjectURL(blob);
  link.download = `masscer-export-${jobId}.zip`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(link.href);
};
