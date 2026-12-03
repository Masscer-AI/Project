import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import {
  Button,
  Group,
  Loader,
  Modal,
  NativeSelect,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { IconTable } from "@tabler/icons-react";
import {
  getUserOrganizations,
  saveAttachmentAsOrganizationList,
} from "../../modules/apiCalls";
import { useIsFeatureEnabled } from "../../hooks/useFeatureFlag";
import type { TOrganization } from "../../types";

export const ORG_LIST_METADATA_KEY = "organization_list_id";
export const ORG_LIST_ORG_METADATA_KEY = "organization_list_organization_id";

function metadataString(
  metadata: Record<string, unknown> | null | undefined,
  key: string
): string | null {
  const raw = metadata?.[key];
  if (typeof raw === "string" && raw.trim()) return raw.trim();
  return null;
}

export function isTabularListFile(name?: string, contentType?: string): boolean {
  const lower = (name || "").toLowerCase().split("?")[0];
  if (/\.(csv|xlsx|xls)$/.test(lower)) return true;
  const ct = (contentType || "").toLowerCase();
  if (ct.includes("text/csv") || ct.includes("application/csv")) return true;
  if (ct.includes("spreadsheetml")) return true;
  return false;
}

function listNameFromFile(name: string): string {
  const base = name.split(/[/\\]/).pop() || name;
  const stripped = base.replace(/\.[^.]+$/, "").trim();
  return stripped || base;
}

function listHref(listId: string, organizationId: string | null): string {
  const params = new URLSearchParams();
  if (organizationId) params.set("organization", organizationId);
  const query = params.toString();
  return `/knowledge-base/lists/${encodeURIComponent(listId)}${query ? `?${query}` : ""}`;
}

function errorMessage(error: unknown, fallback: string): string {
  if (
    typeof error === "object" &&
    error !== null &&
    "response" in error &&
    typeof (error as { response?: { data?: { error?: string } } }).response
      ?.data?.error === "string"
  ) {
    return (error as { response: { data: { error: string } } }).response.data
      .error;
  }
  return fallback;
}

export function SaveAsListButton({
  attachmentId,
  fileName,
  contentType,
  metadata,
  preferredOrganizationId,
  onSaved,
}: {
  attachmentId?: string;
  fileName: string;
  contentType?: string;
  metadata?: Record<string, unknown> | null;
  preferredOrganizationId?: string | null;
  onSaved?: (listId: string, organizationId: string) => void;
}) {
  const { t } = useTranslation();
  const canTrain = useIsFeatureEnabled("train-agents");
  const [opened, { open, close }] = useDisclosure(false);
  const [saving, setSaving] = useState(false);
  const [loadingOrgs, setLoadingOrgs] = useState(false);
  const [orgs, setOrgs] = useState<TOrganization[]>([]);
  const [orgId, setOrgId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [linkedListId, setLinkedListId] = useState<string | null>(() =>
    metadataString(metadata, ORG_LIST_METADATA_KEY)
  );
  const [linkedOrgId, setLinkedOrgId] = useState<string | null>(() =>
    metadataString(metadata, ORG_LIST_ORG_METADATA_KEY)
  );

  useEffect(() => {
    setLinkedListId(metadataString(metadata, ORG_LIST_METADATA_KEY));
    setLinkedOrgId(metadataString(metadata, ORG_LIST_ORG_METADATA_KEY));
  }, [metadata]);

  useEffect(() => {
    if (!opened) return;
    let cancelled = false;
    (async () => {
      setLoadingOrgs(true);
      try {
        const list = (await getUserOrganizations()) ?? [];
        if (cancelled) return;
        setOrgs(list);
        setOrgId((current) => {
          if (current && list.some((org) => String(org.id) === current)) {
            return current;
          }
          const preferred =
            preferredOrganizationId &&
            list.some((org) => String(org.id) === String(preferredOrganizationId))
              ? String(preferredOrganizationId)
              : null;
          return preferred || (list[0] ? String(list[0].id) : null);
        });
      } catch {
        if (!cancelled) toast.error(t("save-as-list-error"));
      } finally {
        if (!cancelled) setLoadingOrgs(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [opened, preferredOrganizationId, t]);

  if (canTrain !== true || !isTabularListFile(fileName, contentType)) {
    return null;
  }

  if (linkedListId) {
    return (
      <Button
        component={Link}
        to={listHref(linkedListId, linkedOrgId)}
        variant="light"
        color="teal"
        leftSection={<IconTable size={16} />}
      >
        {t("org-list-preview")}
      </Button>
    );
  }

  const handleSave = async () => {
    if (!attachmentId) return;
    const trimmed = name.trim();
    if (!trimmed) {
      toast.error(t("org-list-name-required"));
      return;
    }
    if (!orgId) {
      toast.error(t("save-as-list-no-org"));
      return;
    }
    setSaving(true);
    try {
      const result = await saveAttachmentAsOrganizationList(
        orgId,
        attachmentId,
        trimmed
      );
      const listId = result?.list?.id;
      const savedOrgId = result?.list?.organization_id || orgId;
      if (listId) {
        setLinkedListId(listId);
        setLinkedOrgId(savedOrgId);
        onSaved?.(listId, savedOrgId);
      }
      toast.success(
        result?.already_saved
          ? t("save-as-list-already")
          : t("save-as-list-success")
      );
      close();
    } catch (error) {
      toast.error(errorMessage(error, t("save-as-list-error")));
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <Button
        variant="default"
        leftSection={<IconTable size={16} />}
        onClick={() => {
          setName(listNameFromFile(fileName));
          open();
        }}
        disabled={!attachmentId}
      >
        {t("save-as-list")}
      </Button>
      <Modal
        opened={opened}
        onClose={close}
        title={t("save-as-list-confirm-title")}
        centered
      >
        <Stack gap="md">
          <Text size="sm">{t("save-as-list-confirm")}</Text>
          {loadingOrgs ? (
            <Loader size="sm" />
          ) : orgs.length === 0 ? (
            <Text size="sm">{t("save-as-list-no-org")}</Text>
          ) : (
            <>
              {orgs.length > 1 ? (
                <NativeSelect
                  label={t("save-as-list-organization")}
                  data={orgs.map((org) => ({
                    value: String(org.id),
                    label: org.name,
                  }))}
                  value={orgId ?? ""}
                  onChange={(e) => {
                    const value = e.currentTarget.value;
                    setOrgId(value || null);
                  }}
                />
              ) : null}
              <TextInput
                label={t("org-list-name")}
                value={name}
                onChange={(e) => {
                  const value = e.currentTarget.value;
                  setName(value);
                }}
              />
            </>
          )}
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={close} disabled={saving}>
              {t("cancel")}
            </Button>
            <Button
              loading={saving}
              disabled={loadingOrgs || !name.trim() || !orgId}
              onClick={() => void handleSave()}
            >
              {t("save-as-list")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}
