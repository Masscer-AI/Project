import React, { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import {
  Button,
  Divider,
  Group,
  Modal,
  NativeSelect,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { IconDownload, IconLink, IconUser, IconUsers } from "@tabler/icons-react";
import { DocumentFileIcon, getDocumentFileMeta } from "../../modules/documentFileMeta";
import { MobileFriendlyMultiSelect } from "../MobileFriendlyMultiSelect/MobileFriendlyMultiSelect";
import {
  getGalleryItem,
  getOrganizationRoles,
  getTags,
  getUserOrganizations,
  TAttachmentVisibility,
  TGalleryItem,
  updateGalleryItemVisibility,
} from "../../modules/apiCalls";
import { TOrganizationRole, TTag } from "../../types";
import { SaveToKnowledgeBaseButton, knowledgeBaseDocumentIdFromMetadata } from "./SaveToKnowledgeBase";
import {
  ORG_LIST_METADATA_KEY,
  ORG_LIST_ORG_METADATA_KEY,
  SaveAsListButton,
} from "./SaveAsList";

const MAX_ITEM_TAGS = 3;

export function visibilityLabelKey(
  visibility?: TAttachmentVisibility
): string {
  if (visibility === "organization") return "gallery-visibility-organization";
  if (visibility === "roles") return "gallery-visibility-roles";
  if (visibility === "link") return "gallery-visibility-link";
  return "gallery-visibility-personal";
}

export function VisibilityGlyph({
  visibility,
  size = 16,
}: {
  visibility?: TAttachmentVisibility;
  size?: number;
}) {
  if (visibility === "organization" || visibility === "roles") {
    return <IconUsers size={size} />;
  }
  if (visibility === "link") {
    return <IconLink size={size} />;
  }
  return <IconUser size={size} />;
}

function formatCreatedAt(iso: string | null | undefined, locale: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(d);
}

function useAttachmentVisibilityEditor(
  opened: boolean,
  attachmentId: string | undefined,
  initialItem: TGalleryItem | null | undefined
) {
  const { t } = useTranslation();
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(false);
  const [item, setItem] = useState<TGalleryItem | null>(initialItem ?? null);
  const [editName, setEditName] = useState(initialItem?.name || "");
  const [editVisibility, setEditVisibility] = useState<TAttachmentVisibility>(
    initialItem?.visibility || "personal"
  );
  const [editRoleIds, setEditRoleIds] = useState<string[]>(
    (initialItem?.belongs_to?.roles || []).map((r) => r.id)
  );
  const [editTagIds, setEditTagIds] = useState<string[]>(
    (initialItem?.tag_ids || []).map(String)
  );
  const [orgRoles, setOrgRoles] = useState<TOrganizationRole[]>([]);
  const [orgTags, setOrgTags] = useState<TTag[]>([]);
  const [hasOrg, setHasOrg] = useState(false);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    if (!opened || !attachmentId) return;
    let cancelled = false;
    const load = async () => {
      setLoading(true);
      setLoadError(false);
      try {
        const [detail, orgs] = await Promise.all([
          getGalleryItem(attachmentId),
          getUserOrganizations(),
        ]);
        if (cancelled) return;
        const next = detail.item;
        setItem(next);
        setEditName(next.name || "");
        setEditVisibility(next.visibility || "personal");
        setEditRoleIds((next.belongs_to?.roles || []).map((r) => r.id));
        setEditTagIds((next.tag_ids || []).map(String));
        const org = orgs[0];
        setHasOrg(Boolean(org));
        if (!org) {
          setOrgRoles([]);
          setOrgTags([]);
          return;
        }
        const [roles, tags] = await Promise.all([
          getOrganizationRoles(org.id),
          getTags(),
        ]);
        if (cancelled) return;
        setOrgRoles(roles.filter((r) => r.enabled));
        setOrgTags(tags);
      } catch {
        if (!cancelled) setLoadError(true);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [opened, attachmentId]);

  const visibilityOptions = [
    { value: "personal", label: t("gallery-visibility-personal") },
    ...(hasOrg
      ? [
          {
            value: "organization",
            label: t("gallery-visibility-organization"),
          },
          { value: "roles", label: t("gallery-visibility-roles") },
        ]
      : []),
    ...(editVisibility === "link"
      ? [{ value: "link", label: t("gallery-visibility-link") }]
      : []),
  ];

  const canManage = Boolean(item && item.can_manage !== false && !loadError);

  const save = async (onSaved?: (item: TGalleryItem) => void) => {
    if (!attachmentId) return;
    if (!editName.trim()) {
      toast.error(t("gallery-name-required"));
      return false;
    }
    if (editVisibility === "roles" && editRoleIds.length === 0) {
      toast.error(t("document-visibility-roles-required"));
      return false;
    }
    if (!canManage) {
      toast.error(t("gallery-visibility-forbidden"));
      return false;
    }
    setSaving(true);
    try {
      const res = await updateGalleryItemVisibility(attachmentId, {
        name: editName.trim(),
        visibility: editVisibility,
        role_ids: editVisibility === "roles" ? editRoleIds : [],
        tag_ids: editTagIds.slice(0, MAX_ITEM_TAGS).map((id) => parseInt(id, 10)),
      });
      toast.success(t("gallery-settings-updated"));
      setItem(res.item);
      onSaved?.(res.item);
      return true;
    } catch {
      toast.error(t("gallery-settings-update-error"));
      return false;
    } finally {
      setSaving(false);
    }
  };

  return {
    saving,
    loading,
    item,
    editName,
    setEditName,
    editVisibility,
    setEditVisibility,
    editRoleIds,
    setEditRoleIds,
    editTagIds,
    setEditTagIds,
    orgRoles,
    orgTags,
    hasOrg,
    visibilityOptions,
    canManage,
    loadError,
    save,
    setItem,
  };
}

function VisibilityFields({
  editor,
}: {
  editor: ReturnType<typeof useAttachmentVisibilityEditor>;
}) {
  const { t } = useTranslation();
  return (
    <Stack gap="sm">
      <TextInput
        size="sm"
        label={t("name")}
        value={editor.editName}
        disabled={editor.loading || !editor.canManage}
        onChange={(e) => editor.setEditName(e.currentTarget.value)}
      />
      <NativeSelect
        size="sm"
        label={t("gallery-visibility")}
        value={editor.editVisibility}
        disabled={editor.loading || !editor.canManage}
        onChange={(e) => {
          const val = e.currentTarget.value as TAttachmentVisibility;
          editor.setEditVisibility(val);
          if (val !== "roles") editor.setEditRoleIds([]);
        }}
        data={editor.visibilityOptions}
      />
      {editor.editVisibility === "roles" && (
        <MobileFriendlyMultiSelect
          label={t("document-visibility-select-roles")}
          placeholder={t("document-visibility-select-roles")}
          data={editor.orgRoles.map((r) => ({ value: r.id, label: r.name }))}
          value={editor.editRoleIds}
          onChange={editor.setEditRoleIds}
          disabled={editor.loading || !editor.canManage}
        />
      )}
      {editor.hasOrg && (
        <MobileFriendlyMultiSelect
          label={t("item-tags-label")}
          description={t("item-tags-help")}
          pickerTitle={t("item-tags-label")}
          data={editor.orgTags
            .filter((tag) => tag.enabled)
            .map((tag) => ({
              value: tag.id.toString(),
              label: tag.title,
              color: tag.color,
            }))}
          value={editor.editTagIds}
          onChange={(vals) =>
            editor.setEditTagIds(vals.slice(0, MAX_ITEM_TAGS))
          }
          disabled={editor.loading || !editor.canManage}
        />
      )}
    </Stack>
  );
}

export function AttachmentVisibilityModal({
  opened,
  onClose,
  attachmentId,
  initialItem,
  onUpdated,
}: {
  opened: boolean;
  onClose: () => void;
  attachmentId: string;
  initialItem?: TGalleryItem | null;
  onUpdated?: (item: TGalleryItem) => void;
}) {
  const { t } = useTranslation();
  const editor = useAttachmentVisibilityEditor(opened, attachmentId, initialItem);

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={t("settings")}
      centered
    >
      <Stack gap="sm">
        <VisibilityFields editor={editor} />
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onClose} disabled={editor.saving}>
            {t("cancel")}
          </Button>
          <Button
            loading={editor.saving}
            disabled={editor.loading || !editor.canManage}
            onClick={() => {
              void editor.save((item) => {
                onUpdated?.(item);
                onClose();
              });
            }}
          >
            {t("save")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function attachmentMediaKind(
  item: TGalleryItem | null | undefined,
  name: string,
  contentType: string
): "image" | "video" | "audio" | "document" {
  const galleryType = item?.type;
  if (
    galleryType === "image" ||
    galleryType === "video" ||
    galleryType === "audio" ||
    galleryType === "document"
  ) {
    return galleryType;
  }
  const ct = (contentType || "").toLowerCase();
  const lowerName = (name || "").toLowerCase();
  if (ct.startsWith("image/") || /\.(png|jpe?g|gif|webp|bmp|svg)(\?|#|$)/i.test(lowerName)) {
    return "image";
  }
  if (
    ct.startsWith("video/") ||
    /\.(mp4|webm|mov|m4v|ogv)(\?|#|$)/i.test(lowerName)
  ) {
    return "video";
  }
  if (
    ct.startsWith("audio/") ||
    /\.(mp3|wav|ogg|m4a|aac|flac)(\?|#|$)/i.test(lowerName)
  ) {
    return "audio";
  }
  return "document";
}

export function AttachmentDetailsModal({
  opened,
  onClose,
  attachmentId,
  fallbackName,
  fallbackUrl,
  initialItem,
  onUpdated,
}: {
  opened: boolean;
  onClose: () => void;
  attachmentId?: string;
  fallbackName: string;
  fallbackUrl?: string;
  initialItem?: TGalleryItem | null;
  onUpdated?: (item: TGalleryItem) => void;
}) {
  const { t, i18n } = useTranslation();
  const editor = useAttachmentVisibilityEditor(
    opened,
    attachmentId,
    initialItem
  );
  const name = editor.item?.name || fallbackName;
  const url = editor.item?.url || fallbackUrl || "";
  const contentType =
    editor.item?.content_type || initialItem?.content_type || "";
  const created = formatCreatedAt(editor.item?.created_at, i18n.language);
  const mediaKind = attachmentMediaKind(
    editor.item || initialItem,
    name,
    contentType
  );
  const typeLabel =
    mediaKind === "image"
      ? t("attachment-type-image")
      : mediaKind === "video"
        ? t("attachment-type-video")
        : mediaKind === "audio"
          ? t("attachment-type-audio")
          : getDocumentFileMeta(name, contentType).label;
  const currentVisibility = editor.item?.visibility || initialItem?.visibility;
  const showAccess = Boolean(attachmentId);
  const isMedia =
    mediaKind === "image" || mediaKind === "video" || mediaKind === "audio";

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={t("attachment-details")}
      size={isMedia ? "lg" : "md"}
      centered
    >
      <Stack gap="md">
        <Group gap="sm" wrap="nowrap" align="flex-start">
          {mediaKind === "document" ? (
            <DocumentFileIcon
              name={name}
              contentType={contentType}
              size={28}
            />
          ) : null}
          <Stack gap={2} style={{ minWidth: 0, flex: 1 }}>
            <Text size="sm" fw={600} lineClamp={3}>
              {name}
            </Text>
            <Text size="xs" c="dimmed">
              {t("attachment-type")}: {typeLabel}
              {created ? ` · ${created}` : ""}
              {currentVisibility
                ? ` · ${t(visibilityLabelKey(currentVisibility))}`
                : ""}
              {knowledgeBaseDocumentIdFromMetadata(
                editor.item?.metadata || initialItem?.metadata
              )
                ? ` · ${t("in-knowledge-base")}`
                : ""}
            </Text>
          </Stack>
        </Group>
        {url && mediaKind === "image" ? (
          <img
            src={url}
            alt={name}
            style={{
              maxWidth: "100%",
              maxHeight: "min(50vh, 420px)",
              objectFit: "contain",
              borderRadius: 8,
              alignSelf: "center",
            }}
          />
        ) : null}
        {url && mediaKind === "video" ? (
          <video
            src={url}
            controls
            playsInline
            style={{
              width: "100%",
              maxHeight: "min(50vh, 420px)",
              borderRadius: 8,
              background: "rgba(0,0,0,0.35)",
            }}
          />
        ) : null}
        {url && mediaKind === "audio" ? (
          <audio src={url} controls playsInline style={{ width: "100%" }} />
        ) : null}
        {url ? (
          <Button
            component="a"
            href={url}
            download={
              name.toLowerCase().endsWith(".pdf") ||
              contentType.toLowerCase().includes("pdf")
                ? undefined
                : name
            }
            target="_blank"
            rel="noopener noreferrer"
            variant="default"
            leftSection={<IconDownload size={16} />}
          >
            {name.toLowerCase().endsWith(".pdf") ||
            contentType.toLowerCase().includes("pdf")
              ? t("open-file")
              : t("download")}
          </Button>
        ) : null}
        <SaveAsListButton
          attachmentId={attachmentId}
          fileName={name}
          contentType={contentType}
          metadata={editor.item?.metadata || initialItem?.metadata}
          preferredOrganizationId={
            editor.item?.belongs_to?.organization_id ||
            initialItem?.belongs_to?.organization_id
          }
          onSaved={(listId, organizationId) => {
            const current = editor.item || initialItem;
            if (!current) return;
            const next = {
              ...current,
              metadata: {
                ...(current.metadata || {}),
                [ORG_LIST_METADATA_KEY]: listId,
                [ORG_LIST_ORG_METADATA_KEY]: organizationId,
              },
            };
            editor.setItem(next);
            onUpdated?.(next);
          }}
        />
        <SaveToKnowledgeBaseButton
          attachmentId={attachmentId}
          type={mediaKind}
          contentType={contentType}
          metadata={editor.item?.metadata || initialItem?.metadata}
          onIndexed={(documentId) => {
            const current = editor.item || initialItem;
            if (!current) return;
            const next = {
              ...current,
              metadata: {
                ...(current.metadata || {}),
                knowledge_base_document_id: documentId,
              },
            };
            editor.setItem(next);
            onUpdated?.(next);
          }}
        />
        {showAccess && !editor.loadError ? (
          <>
            <Divider label={t("attachment-access")} labelPosition="left" />
            <VisibilityFields editor={editor} />
            <Group justify="flex-end" gap="sm">
              <Button variant="default" onClick={onClose} disabled={editor.saving}>
                {t("cancel")}
              </Button>
              <Button
                loading={editor.saving}
                disabled={editor.loading || !editor.canManage}
                onClick={() => {
                  void editor.save((item) => {
                    onUpdated?.(item);
                    onClose();
                  });
                }}
              >
                {t("save")}
              </Button>
            </Group>
          </>
        ) : (
          <Stack gap="sm">
            {showAccess && editor.loadError ? (
              <Text size="sm" c="dimmed">
                {t("attachment-access-unavailable")}
              </Text>
            ) : null}
            <Group justify="flex-end">
              <Button variant="default" onClick={onClose}>
                {t("cancel")}
              </Button>
            </Group>
          </Stack>
        )}
      </Stack>
    </Modal>
  );
}
