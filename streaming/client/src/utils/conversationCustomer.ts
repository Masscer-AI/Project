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

function memberIdentity(
  member: TConversation["contact_member"]
): string {
  if (!member) return "";
  const name = (member.name || "").trim();
  const email = (member.email || "").trim();
  const username = (member.username || "").trim();
  const account = email || (username ? `@${username}` : "");
  if (name && account) return `${name} · ${account}`;
  return name || account;
}

export function conversationCustomerLabel(
  conversation: TConversation,
  unknownLabel: string
): string | null {
  if (!isCustomerConversation(conversation)) return null;

  const name = (conversation.contact_display_name || "").trim();
  const phone = formatPhoneNumber(conversation.whatsapp_user_number);
  const who = memberIdentity(conversation.contact_member);
  const isWhatsapp =
    Boolean(conversation.whatsapp_user_number) || conversation.ws_number != null;

  if (isWhatsapp) {
    if (who && phone) return `${who} · ${phone}`;
    if (who) return who;
    if (name && phone) return `${name} · ${phone}`;
    if (name) return name;
    if (phone) return `${unknownLabel} · ${phone}`;
    return unknownLabel;
  }

  return (conversation.visitor_alias || "").trim() || unknownLabel;
}
