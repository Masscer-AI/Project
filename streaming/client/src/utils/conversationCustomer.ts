import { TConversation } from "../types";

export function formatPhoneNumber(raw: string | null | undefined): string {
  const digits = (raw || "").trim();
  if (!digits) return "";
  return digits.startsWith("+") ? digits : `+${digits}`;
}

export function isCustomerConversation(conversation: TConversation): boolean {
  return (
    Boolean(conversation.whatsapp_user_number) ||
    conversation.ws_number != null ||
    conversation.chat_widget_id != null ||
    conversation.is_anonymous_widget === true
  );
}

export function conversationCustomerLabel(
  conversation: TConversation,
  unknownLabel: string
): string | null {
  if (!isCustomerConversation(conversation)) return null;

  const name = (conversation.contact_display_name || "").trim();
  const phone = formatPhoneNumber(conversation.whatsapp_user_number);
  const isWhatsapp =
    Boolean(conversation.whatsapp_user_number) || conversation.ws_number != null;

  if (isWhatsapp) {
    if (name && phone) return `${name} · ${phone}`;
    if (name) return name;
    if (phone) return `${unknownLabel} · ${phone}`;
    return unknownLabel;
  }

  return (conversation.visitor_alias || "").trim() || unknownLabel;
}
