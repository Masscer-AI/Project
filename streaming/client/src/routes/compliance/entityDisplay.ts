import { TPldEntity } from "../../modules/apiCalls";

export const CLOSED = new Set(["signed", "delivered"]);

export function entityDisplayName(entity: TPldEntity): string {
  const meta = entity.metadata || {};
  const name = meta.legal_name || meta.name;
  if (typeof name === "string" && name.trim()) return name.trim();
  return entity.display_name || entity.email || entity.id;
}

export function riskBadgeColor(semaphore?: string) {
  if (semaphore === "green") return "teal";
  if (semaphore === "yellow") return "yellow";
  if (semaphore === "orange") return "orange";
  if (semaphore === "red") return "red";
  return "gray";
}

export function stepBadgeColor(state: string) {
  if (state === "done") return "teal";
  if (state === "current") return "violet";
  return "gray";
}
