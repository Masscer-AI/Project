import { useEffect, useState, type ReactElement } from "react";
import { ActionIcon, Anchor, Badge, Group, Loader, Stack, Text, Tooltip } from "@mantine/core";
import { IconCopy } from "@tabler/icons-react";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import MarkdownRenderer from "../MarkdownRenderer/MarkdownRenderer";
import { Thumbnail } from "../Thumbnail/Thumbnail";
import { API_URL } from "../../modules/constants";
import {
  getGalleryItem,
  getTags,
  type TGalleryItem,
} from "../../modules/apiCalls";
import type { TTag } from "../../types";

const formatExecutionLogValue = (value: unknown) => {
  if (value == null) return "";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch (error) {
    console.error("Error stringifying execution log value:", error);
    return String(value);
  }
};

export const hasExecutionLogPayload = (value: unknown): boolean => {
  if (value == null) return false;
  if (typeof value === "string") return value.trim().length > 0;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.keys(value as object).length > 0;
  return true;
};

const asRecord = (value: unknown): Record<string, unknown> | null => {
  let current = value;
  if (typeof current === "string") {
    const trimmed = current.trim();
    if (!trimmed.startsWith("{")) return null;
    try {
      current = JSON.parse(trimmed);
    } catch {
      return null;
    }
  }
  if (!current || typeof current !== "object" || Array.isArray(current)) return null;
  return current as Record<string, unknown>;
};

const attachmentSrc = (url: string) => {
  if (!url) return "";
  if (url.startsWith("data:") || url.startsWith("http://") || url.startsWith("https://")) {
    return url;
  }
  return `${API_URL}${url.startsWith("/") ? "" : "/"}${url}`;
};

const PayloadHeader = ({ label, value }: { label: string; value: unknown }) => {
  const { t } = useTranslation();
  const copy = () => {
    navigator.clipboard.writeText(formatExecutionLogValue(value)).then(
      () => {
        toast.success(t("copied"));
      },
      (error) => {
        console.error("Error copying execution log JSON:", error);
      },
    );
  };

  return (
    <Group justify="space-between" align="center" wrap="nowrap" gap="xs">
      <Text size="xs" fw={600}>
        {label}
      </Text>
      <Tooltip label={t("execution-log-copy-json")} withArrow>
        <ActionIcon
          variant="subtle"
          color="gray"
          size="sm"
          onClick={copy}
          aria-label={t("execution-log-copy-json")}
        >
          <IconCopy size={14} />
        </ActionIcon>
      </Tooltip>
    </Group>
  );
};

const JsonPayload = ({ label, value }: { label: string; value: unknown }) => (
  <Stack gap={4}>
    <PayloadHeader label={label} value={value} />
    <pre
      className="whitespace-pre-wrap rounded-lg p-3"
      style={{
        background: "var(--code-bg-color)",
        border: "1px solid var(--hovered-color)",
        fontSize: "0.85rem",
        lineHeight: 1.55,
        margin: 0,
        wordBreak: "break-word",
      }}
    >
      {formatExecutionLogValue(value)}
    </pre>
  </Stack>
);

const ReadAttachmentFile = ({ attachmentId }: { attachmentId: string }) => {
  const { t } = useTranslation();
  const [item, setItem] = useState<TGalleryItem | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setItem(null);
    setFailed(false);
    getGalleryItem(attachmentId)
      .then((response) => {
        if (!cancelled) setItem(response.item);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [attachmentId]);

  if (item) {
    const src = attachmentSrc(item.url);
    return (
      <Thumbnail
        attachment_id={item.id}
        visibility={item.visibility}
        src={src}
        type={item.content_type || item.type}
        content={item.url}
        name={item.name}
        index={0}
      />
    );
  }

  if (failed) {
    return (
      <Text size="sm" c="dimmed">
        {t("execution-log-attachment-unavailable")}
      </Text>
    );
  }

  return <Loader size="xs" color="violet" />;
};

const ReadAttachmentInput = ({
  label,
  value,
  attachmentId,
  question,
}: {
  label: string;
  value: unknown;
  attachmentId: string;
  question: string;
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <ReadAttachmentFile attachmentId={attachmentId} />
      <Text size="xs" fw={600}>
        {t("execution-log-question")}
      </Text>
      <Text size="sm" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
        {question}
      </Text>
    </Stack>
  );
};

const ReadAttachmentResult = ({
  label,
  value,
  message,
  answer,
}: {
  label: string;
  value: unknown;
  message: string;
  answer: string;
}) => (
  <Stack gap="xs">
    <PayloadHeader label={label} value={value} />
    {message.trim() && (
      <Text size="sm" c="dimmed" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
        {message}
      </Text>
    )}
    {answer.trim() && (
      <div style={{ minWidth: 0, maxWidth: "100%", overflowX: "auto" }}>
        <MarkdownRenderer markdown={answer} extraClass="execution-log-markdown" />
      </div>
    )}
  </Stack>
);

const readAttachmentInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const attachmentId = record?.attachment_id;
  const question = record?.question;
  if (typeof attachmentId !== "string" || !attachmentId.trim()) return null;
  if (typeof question !== "string") return null;
  return (
    <ReadAttachmentInput
      label={label}
      value={value}
      attachmentId={attachmentId}
      question={question}
    />
  );
};

const readAttachmentResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record || typeof record.answer !== "string") return null;
  const message = typeof record.message === "string" ? record.message : "";
  return (
    <ReadAttachmentResult
      label={label}
      value={value}
      message={message}
      answer={record.answer}
    />
  );
};

type TagView = {
  id: number;
  title: string;
  description?: string;
  color?: string;
};

const tagTint = (color?: string) => {
  const raw = (color || "").trim().replace(/^#/, "");
  const hex =
    raw.length === 3
      ? raw
          .split("")
          .map((channel) => channel + channel)
          .join("")
      : raw;
  if (!/^[0-9a-f]{6}$/i.test(hex)) return null;
  const value = parseInt(hex, 16);
  const red = (value >> 16) & 255;
  const green = (value >> 8) & 255;
  const blue = value & 255;
  return {
    color: `#${hex}`,
    backgroundColor: `rgba(${red}, ${green}, ${blue}, 0.18)`,
  };
};

const TagChips = ({ tags }: { tags: TagView[] }) => {
  const { t } = useTranslation();
  if (tags.length === 0) {
    return (
      <Text size="sm" c="dimmed">
        {t("execution-log-no-tags")}
      </Text>
    );
  }

  return (
    <Stack gap={6}>
      {tags.map((tag) => {
        const tint = tagTint(tag.color);
        return (
          <Group key={tag.id} gap="xs" align="flex-start" wrap="nowrap">
            <Badge
              variant="light"
              color="gray"
              size="sm"
              style={{ flexShrink: 0, textTransform: "none", ...(tint || {}) }}
            >
              {tag.title}
            </Badge>
            {tag.description?.trim() && (
              <Text
                size="xs"
                c="dimmed"
                style={{ flex: 1, minWidth: 0, wordBreak: "break-word" }}
              >
                {tag.description}
              </Text>
            )}
          </Group>
        );
      })}
    </Stack>
  );
};

let organizationTagsRequest: Promise<TTag[]> | null = null;

const loadOrganizationTags = () => {
  if (!organizationTagsRequest) {
    organizationTagsRequest = getTags().catch((error) => {
      organizationTagsRequest = null;
      throw error;
    });
  }
  return organizationTagsRequest;
};

const ResolvedTagChips = ({ ids }: { ids: number[] }) => {
  const [tags, setTags] = useState<TTag[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    loadOrganizationTags()
      .then((list) => {
        if (!cancelled) setTags(list);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (ids.length === 0) {
    return <TagChips tags={[]} />;
  }
  if (!tags && !failed) {
    return <Loader size="xs" color="violet" />;
  }

  const byId = new Map((tags || []).map((tag) => [tag.id, tag]));
  const views = ids.map((id) => {
    const tag = byId.get(id);
    return {
      id,
      title: tag?.title || `#${id}`,
      description: tag?.description || "",
      color: tag?.color || "",
    };
  });
  return <TagChips tags={views} />;
};

const StatusLine = ({
  message,
  failed,
}: {
  message: string;
  failed?: boolean;
}) => {
  if (!message.trim()) return null;
  return (
    <Text
      size="sm"
      c={failed ? "red" : "dimmed"}
      style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}
    >
      {message}
    </Text>
  );
};

const summaryInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const summary = record?.summary;
  if (typeof summary !== "string" || !summary.trim()) return null;
  return (
    <SummaryText label={label} value={value} summary={summary} />
  );
};

const SummaryText = ({
  label,
  value,
  summary,
}: {
  label: string;
  value: unknown;
  summary: string;
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <Text size="xs" fw={600}>
        {t("conversation-summary")}
      </Text>
      <Text size="sm" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
        {summary}
      </Text>
    </Stack>
  );
};

const statusResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record || typeof record.message !== "string") return null;
  const failed = record.success === false;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={record.message} failed={failed} />
    </Stack>
  );
};

const asNumberList = (value: unknown): number[] | null => {
  if (!Array.isArray(value)) return null;
  const ids: number[] = [];
  for (const item of value) {
    const id =
      typeof item === "number"
        ? item
        : typeof item === "string" && /^\d+$/.test(item)
          ? Number(item)
          : NaN;
    if (!Number.isFinite(id)) return null;
    ids.push(id);
  }
  return ids;
};

const parseOrganizationTags = (value: unknown): TagView[] | null => {
  const record = asRecord(value);
  if (!record || !Array.isArray(record.tags)) return null;
  const tags: TagView[] = [];
  for (const item of record.tags) {
    if (!item || typeof item !== "object" || Array.isArray(item)) return null;
    const row = item as Record<string, unknown>;
    const id = typeof row.id === "number" ? row.id : Number(row.id);
    if (!Number.isFinite(id) || typeof row.title !== "string" || !row.title.trim()) {
      return null;
    }
    tags.push({
      id,
      title: row.title,
      description: typeof row.description === "string" ? row.description : "",
      color: typeof row.color === "string" ? row.color : "",
    });
  }
  return tags;
};

const OrganizationTagsResult = ({
  label,
  value,
  message,
  tags,
}: {
  label: string;
  value: unknown;
  message: string;
  tags: TagView[];
}) => (
  <Stack gap="xs">
    <PayloadHeader label={label} value={value} />
    <StatusLine message={message} />
    <TagChips tags={tags} />
  </Stack>
);

const organizationTagsResult = (label: string, value: unknown) => {
  const tags = parseOrganizationTags(value);
  if (!tags) return null;
  const record = asRecord(value);
  const message = typeof record?.message === "string" ? record.message : "";
  return (
    <OrganizationTagsResult
      label={label}
      value={value}
      message={message}
      tags={tags}
    />
  );
};

const TagIdPayload = ({
  label,
  value,
  message,
  ids,
  failed,
}: {
  label: string;
  value: unknown;
  message?: string;
  ids: number[];
  failed?: boolean;
}) => (
  <Stack gap="xs">
    <PayloadHeader label={label} value={value} />
    {message != null && <StatusLine message={message} failed={failed} />}
    <ResolvedTagChips ids={ids} />
  </Stack>
);

const conversationTagsInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const ids = asNumberList(record?.tag_ids);
  if (!ids) return null;
  return <TagIdPayload label={label} value={value} ids={ids} />;
};

const conversationTagsResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record) return null;
  const ids = asNumberList(record.tag_ids);
  const message = typeof record.message === "string" ? record.message : "";
  if (!ids && !message) return null;
  return (
    <TagIdPayload
      label={label}
      value={value}
      message={message}
      ids={ids ?? []}
      failed={record.success === false}
    />
  );
};

const stringField = (record: Record<string, unknown> | null, key: string) => {
  const value = record?.[key];
  return typeof value === "string" ? value : "";
};

const stringList = (value: unknown): string[] => {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string" && item.trim().length > 0);
};

const FieldBlock = ({ title, text }: { title: string; text: string }) => {
  if (!text.trim()) return null;
  return (
    <Stack gap={4}>
      <Text size="xs" fw={600}>
        {title}
      </Text>
      <Text size="sm" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
        {text}
      </Text>
    </Stack>
  );
};

const ScrollText = ({ text }: { text: string }) => {
  if (!text.trim()) return null;
  return (
    <div style={{ maxHeight: 280, overflow: "auto" }}>
      <Text size="sm" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
        {text}
      </Text>
    </div>
  );
};

const MarkdownBlock = ({ markdown }: { markdown: string }) => {
  if (!markdown.trim()) return null;
  return (
    <div style={{ minWidth: 0, maxWidth: "100%", maxHeight: 480, overflow: "auto" }}>
      <MarkdownRenderer markdown={markdown} extraClass="execution-log-markdown" />
    </div>
  );
};

const ExternalLink = ({ href, text }: { href: string; text?: string }) => {
  const url = href.trim();
  if (!url) return null;
  return (
    <Anchor href={url} target="_blank" rel="noreferrer" size="sm" style={{ wordBreak: "break-all" }}>
      {(text || url).trim()}
    </Anchor>
  );
};

const AttachmentChips = ({ ids }: { ids: string[] }) => {
  const unique = [...new Set(ids.map((id) => id.trim()).filter(Boolean))];
  if (unique.length === 0) return null;
  return (
    <Stack gap="xs">
      {unique.map((id, index) => (
        <ReadAttachmentFile key={`${id}-${index}`} attachmentId={id} />
      ))}
    </Stack>
  );
};

const PromptFields = ({
  label,
  value,
  prompt,
  ids,
}: {
  label: string;
  value: unknown;
  prompt: string;
  ids: string[];
}) => {
  const { t } = useTranslation();
  if (!prompt.trim() && ids.length === 0) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <FieldBlock title={t("prompt")} text={prompt} />
      <AttachmentChips ids={ids} />
    </Stack>
  );
};

const mediaIds = (record: Record<string, unknown> | null, ...keys: string[]) => {
  const ids: string[] = [];
  for (const key of keys) {
    const single = stringField(record, key);
    if (single.trim()) ids.push(single);
    ids.push(...stringList(record?.[key]));
  }
  return ids;
};

const createImageInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const prompt = stringField(record, "prompt");
  const ids = stringList(record?.guidance_attachments);
  if (!prompt.trim() && ids.length === 0) return null;
  return <PromptFields label={label} value={value} prompt={prompt} ids={ids} />;
};

const generateVideoInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const prompt = stringField(record, "prompt");
  const ids = mediaIds(record, "image_attachment_id", "reference_attachment_ids");
  if (!prompt.trim() && ids.length === 0) return null;
  return <PromptFields label={label} value={value} prompt={prompt} ids={ids} />;
};

const editVideoInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const prompt = stringField(record, "prompt");
  const ids = mediaIds(record, "video_attachment_id", "reference_attachment_ids");
  if (!prompt.trim() && ids.length === 0) return null;
  return <PromptFields label={label} value={value} prompt={prompt} ids={ids} />;
};

const speechInput = (label: string, value: unknown) => {
  const text = stringField(asRecord(value), "text");
  if (!text.trim()) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <ScrollText text={text} />
    </Stack>
  );
};

const dialogueInput = (label: string, value: unknown) => {
  const turns = asRecord(value)?.turns;
  if (!Array.isArray(turns)) return null;
  const lines = turns
    .map((turn) => {
      if (!turn || typeof turn !== "object" || Array.isArray(turn)) return "";
      const row = turn as Record<string, unknown>;
      const text = typeof row.text === "string" ? row.text.trim() : "";
      const instructions = typeof row.instructions === "string" ? row.instructions.trim() : "";
      if (!text && !instructions) return "";
      return instructions ? `${instructions}\n${text}` : text;
    })
    .filter(Boolean);
  if (lines.length === 0) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <ScrollText text={lines.join("\n\n")} />
    </Stack>
  );
};

const textFileInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const content = stringField(record, "content");
  const filename = stringField(record, "filename");
  const extension = stringField(record, "extension");
  if (!content.trim() && !filename.trim()) return null;
  const name = filename && extension && !filename.endsWith(`.${extension}`)
    ? `${filename}.${extension}`
    : filename;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      {name.trim() && (
        <Text size="sm" fw={600} style={{ wordBreak: "break-word" }}>
          {name}
        </Text>
      )}
      <ScrollText text={content} />
    </Stack>
  );
};

const documentFileInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const body = stringField(record, "document_string");
  const filename = stringField(record, "output_filename");
  if (!body.trim() && !filename.trim()) return null;
  const extension = stringField(record, "extension");
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      {filename.trim() && (
        <Text size="sm" fw={600} style={{ wordBreak: "break-word" }}>
          {filename}
        </Text>
      )}
      {extension === "html" ? <ScrollText text={body} /> : <MarkdownBlock markdown={body} />}
    </Stack>
  );
};

const gammaInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const text = stringField(record, "input_text");
  const title = stringField(record, "title");
  if (!text.trim() && !title.trim()) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      {title.trim() && (
        <Text size="sm" fw={600} style={{ wordBreak: "break-word" }}>
          {title}
        </Text>
      )}
      <ScrollText text={text} />
    </Stack>
  );
};

const durationNote = (value: unknown) => {
  if (typeof value !== "number" || !Number.isFinite(value)) return "";
  const rounded = Number.isInteger(value) ? String(value) : String(Math.round(value * 10) / 10);
  return `${rounded}s`;
};

const voiceNotes = (record: Record<string, unknown>) => {
  const single = stringField(record, "voice_name");
  if (single.trim()) return [single];
  if (!Array.isArray(record.voices)) return [];
  return record.voices
    .map((voice) => {
      if (!voice || typeof voice !== "object" || Array.isArray(voice)) return "";
      return typeof (voice as Record<string, unknown>).voice_name === "string"
        ? (voice as Record<string, unknown>).voice_name as string
        : "";
    })
    .filter((name) => name.trim().length > 0);
};

const ProducedFile = ({
  label,
  value,
  attachmentId,
  message,
  failed,
  notes,
  link,
  warnings,
}: {
  label: string;
  value: unknown;
  attachmentId: string;
  message: string;
  failed?: boolean;
  notes: string[];
  link: string;
  warnings: string[];
}) => (
  <Stack gap="xs">
    <PayloadHeader label={label} value={value} />
    <StatusLine message={message} failed={failed} />
    {warnings.map((warning) => (
      <Text key={warning} size="sm" c="red" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
        {warning}
      </Text>
    ))}
    {notes.length > 0 && (
      <Text size="xs" c="dimmed">
        {notes.join(" · ")}
      </Text>
    )}
    <ExternalLink href={link} />
    <ReadAttachmentFile attachmentId={attachmentId} />
  </Stack>
);

const producedFileResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  const attachmentId = stringField(record, "attachment_id");
  if (!attachmentId.trim()) return null;
  const notes = [...voiceNotes(record || {}), durationNote(record?.duration_seconds)].filter(Boolean);
  return (
    <ProducedFile
      label={label}
      value={value}
      attachmentId={attachmentId}
      message={stringField(record, "message")}
      failed={record?.success === false}
      notes={notes}
      link={stringField(record, "gamma_url")}
      warnings={stringList(record?.warnings)}
    />
  );
};

const listAttachmentsResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record || !Array.isArray(record.attachments)) return null;
  return (
    <ListedAttachments
      label={label}
      value={value}
      message={stringField(record, "message")}
      items={record.attachments}
    />
  );
};

const ListedAttachments = ({
  label,
  value,
  message,
  items,
}: {
  label: string;
  value: unknown;
  message: string;
  items: unknown[];
}) => (
  <Stack gap="xs">
    <PayloadHeader label={label} value={value} />
    <StatusLine message={message} />
    {items.map((item, index) => {
      if (!item || typeof item !== "object" || Array.isArray(item)) return null;
      const row = item as Record<string, unknown>;
      const id = stringField(row, "attachment_id");
      if (!id) return null;
      const kind = stringField(row, "attachment_kind");
      const url = stringField(row, "url");
      const name = stringField(row, "name") || url || id;
      const tagIds = asNumberList(row.tag_ids) ?? [];
      return (
        <Stack key={`${id}-${index}`} gap={4}>
          {kind === "website" && url ? (
            <Thumbnail
              attachment_id={id}
              type="website"
              name={name}
              content={url}
              src={url}
              index={index}
            />
          ) : (
            <ReadAttachmentFile attachmentId={id} />
          )}
          {tagIds.length > 0 && <ResolvedTagChips ids={tagIds} />}
        </Stack>
      );
    })}
  </Stack>
);

const attachmentTagsInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const attachmentId = stringField(record, "attachment_id");
  const ids = asNumberList(record?.tag_ids);
  if (!attachmentId.trim() || !ids) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <ReadAttachmentFile attachmentId={attachmentId} />
      <ResolvedTagChips ids={ids} />
    </Stack>
  );
};

const attachmentTagsResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record) return null;
  const attachmentId = stringField(record, "attachment_id");
  const ids = asNumberList(record.tag_ids);
  const message = stringField(record, "message");
  if (!attachmentId.trim() && !ids && !message) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={message} failed={record.success === false} />
      {attachmentId.trim() && <ReadAttachmentFile attachmentId={attachmentId} />}
      {ids && <ResolvedTagChips ids={ids} />}
    </Stack>
  );
};

const DocumentTags = ({
  label,
  value,
  message,
  failed,
  documentId,
  ids,
}: {
  label: string;
  value: unknown;
  message?: string;
  failed?: boolean;
  documentId?: number;
  ids: number[];
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      {message != null && <StatusLine message={message} failed={failed} />}
      {documentId != null && (
        <Text size="xs" c="dimmed">
          {t("execution-log-document")} #{documentId}
        </Text>
      )}
      <ResolvedTagChips ids={ids} />
    </Stack>
  );
};

const documentIdOf = (value: unknown) =>
  typeof value === "number" && Number.isFinite(value) ? value : undefined;

const documentTagsInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const ids = asNumberList(record?.tag_ids);
  if (!ids) return null;
  return (
    <DocumentTags
      label={label}
      value={value}
      documentId={documentIdOf(record?.document_id)}
      ids={ids}
    />
  );
};

const documentTagsResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record) return null;
  const ids = asNumberList(record.tag_ids);
  const message = stringField(record, "message");
  if (!ids && !message) return null;
  return (
    <DocumentTags
      label={label}
      value={value}
      message={message}
      failed={record.success === false}
      documentId={documentIdOf(record.document_id)}
      ids={ids ?? []}
    />
  );
};

const organizationTagInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const title = stringField(record, "title");
  if (!title.trim()) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <TagChips
        tags={[
          {
            id: 0,
            title,
            description: stringField(record, "description"),
            color: stringField(record, "color"),
          },
        ]}
      />
    </Stack>
  );
};

const organizationTagResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record || typeof record.message !== "string") return null;
  const tagId = typeof record.tag_id === "number" ? record.tag_id : null;
  const title = stringField(record, "title");
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={record.message} failed={record.success === false} />
      {tagId != null ? (
        <ResolvedTagChips ids={[tagId]} />
      ) : (
        title.trim() && (
          <TagChips tags={[{ id: 0, title, description: "", color: "" }]} />
        )
      )}
    </Stack>
  );
};

const questionInput = (label: string, value: unknown) => {
  const question = stringField(asRecord(value), "question");
  if (!question.trim()) return null;
  return <QuestionText label={label} value={value} question={question} />;
};

const QuestionText = ({
  label,
  value,
  question,
}: {
  label: string;
  value: unknown;
  question: string;
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <FieldBlock title={t("execution-log-question")} text={question} />
    </Stack>
  );
};

const answerResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record) return null;
  const answer = stringField(record, "answer");
  const message = stringField(record, "message");
  if (!answer.trim() && !message.trim()) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={message} failed={record.success === false} />
      <MarkdownBlock markdown={answer} />
    </Stack>
  );
};

const fetchUrlInput = (label: string, value: unknown) => {
  const url = stringField(asRecord(value), "url");
  if (!url.trim()) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <ExternalLink href={url} />
    </Stack>
  );
};

const fetchUrlResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record) return null;
  const markdown = stringField(record, "markdown");
  const message = stringField(record, "message");
  const url = stringField(record, "url");
  if (!markdown.trim() && !message.trim() && !url.trim()) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={message} />
      <ExternalLink href={url} />
      <MarkdownBlock markdown={markdown} />
    </Stack>
  );
};

const exploreWebInput = (label: string, value: unknown) => {
  const query = stringField(asRecord(value), "query");
  if (!query.trim()) return null;
  return <SearchQuery label={label} value={value} query={query} />;
};

const SearchQuery = ({
  label,
  value,
  query,
}: {
  label: string;
  value: unknown;
  query: string;
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <FieldBlock title={t("search")} text={query} />
    </Stack>
  );
};

const exploreWebResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record || !Array.isArray(record.results)) return null;
  const results = record.results.filter(
    (item): item is Record<string, unknown> =>
      !!item && typeof item === "object" && !Array.isArray(item),
  );
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={stringField(record, "message")} />
      {results.map((item, index) => {
        const url = stringField(item, "url");
        if (!url.trim()) return null;
        const title = stringField(item, "title");
        const description = stringField(item, "description");
        return (
          <Stack key={`${url}-${index}`} gap={2}>
            <ExternalLink href={url} text={title || url} />
            {description.trim() && (
              <Text size="xs" c="dimmed" lineClamp={3}>
                {description}
              </Text>
            )}
          </Stack>
        );
      })}
    </Stack>
  );
};

const htmlToText = (html: string) =>
  html
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/&quot;/gi, '"')
    .replace(/\s+/g, " ")
    .trim();

const recipientLine = (item: unknown) => {
  if (!item || typeof item !== "object" || Array.isArray(item)) return "";
  const row = item as Record<string, unknown>;
  const type = typeof row.type === "string" ? row.type : "";
  const identifier = row.identifier;
  const id =
    typeof identifier === "string" || typeof identifier === "number" ? String(identifier) : "";
  if (type === "organization") return type;
  if (!type && !id) return "";
  return id ? `${type} ${id}`.trim() : type;
};

const EmailInput = ({
  label,
  value,
  subject,
  body,
  recipients,
  ids,
}: {
  label: string;
  value: unknown;
  subject: string;
  body: string;
  recipients: string;
  ids: string[];
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <FieldBlock title={t("execution-log-subject")} text={subject} />
      <FieldBlock title={t("execution-log-recipients")} text={recipients} />
      <ScrollText text={body} />
      <AttachmentChips ids={ids} />
    </Stack>
  );
};

const sendEmailInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record) return null;
  const subject = stringField(record, "subject");
  const body = htmlToText(stringField(record, "html"));
  const recipients = Array.isArray(record.recipients)
    ? record.recipients.map(recipientLine).filter(Boolean).join("\n")
    : "";
  const ids = stringList(record.attachment_ids);
  if (!subject.trim() && !body.trim() && !recipients.trim() && ids.length === 0) return null;
  return (
    <EmailInput
      label={label}
      value={value}
      subject={subject}
      body={body}
      recipients={recipients}
      ids={ids}
    />
  );
};

const sendEmailResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record || typeof record.message !== "string") return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={record.message} failed={record.sent === false} />
    </Stack>
  );
};

const fileShareInput = (label: string, value: unknown) => {
  const ids = stringList(asRecord(value)?.attachment_ids);
  if (ids.length === 0) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <AttachmentChips ids={ids} />
    </Stack>
  );
};

const fileShareResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record) return null;
  const message = stringField(record, "message");
  const url = stringField(record, "url");
  const files = Array.isArray(record.files) ? record.files : [];
  const ids = files
    .map((file) =>
      file && typeof file === "object" && !Array.isArray(file)
        ? stringField(file as Record<string, unknown>, "attachment_id")
        : "",
    )
    .filter(Boolean);
  if (!message.trim() && !url.trim() && ids.length === 0) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={message} failed={record.success === false} />
      <ExternalLink href={url} />
      <AttachmentChips ids={ids} />
    </Stack>
  );
};

const SignatureInput = ({
  label,
  value,
  attachmentId,
  signatory,
}: {
  label: string;
  value: unknown;
  attachmentId: string;
  signatory: string;
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <ReadAttachmentFile attachmentId={attachmentId} />
      <FieldBlock title={t("execution-log-signatory")} text={signatory} />
    </Stack>
  );
};

const signatureInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const attachmentId = stringField(record, "attachment_id");
  if (!attachmentId.trim()) return null;
  const signatory = [stringField(record, "signatory_name"), stringField(record, "signatory_email")]
    .filter((part) => part.trim())
    .join(" · ");
  return (
    <SignatureInput
      label={label}
      value={value}
      attachmentId={attachmentId}
      signatory={signatory}
    />
  );
};

const signatureResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record) return null;
  const status = stringField(record, "status");
  const url = stringField(record, "signing_url");
  if (!status.trim() && !url.trim()) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={status} />
      <ExternalLink href={url} />
    </Stack>
  );
};

const VisibilityFields = ({
  label,
  value,
  message,
  failed,
  attachmentId,
  visibility,
}: {
  label: string;
  value: unknown;
  message?: string;
  failed?: boolean;
  attachmentId: string;
  visibility: string;
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      {message != null && <StatusLine message={message} failed={failed} />}
      <FieldBlock title={t("execution-log-visibility")} text={visibility} />
      {attachmentId.trim() && <ReadAttachmentFile attachmentId={attachmentId} />}
    </Stack>
  );
};

const visibilityInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const attachmentId = stringField(record, "attachment_id");
  if (!attachmentId.trim()) return null;
  return (
    <VisibilityFields
      label={label}
      value={value}
      attachmentId={attachmentId}
      visibility={stringField(record, "visibility")}
    />
  );
};

const visibilityResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record) return null;
  const attachmentId = stringField(record, "attachment_id");
  const message = stringField(record, "message");
  if (!attachmentId.trim() && !message.trim()) return null;
  return (
    <VisibilityFields
      label={label}
      value={value}
      message={message}
      failed={record.success === false}
      attachmentId={attachmentId}
      visibility={stringField(record, "visibility")}
    />
  );
};

const HandoffInput = ({
  label,
  value,
  agent,
  message,
  instructions,
}: {
  label: string;
  value: unknown;
  agent: string;
  message: string;
  instructions: string;
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <FieldBlock title={t("agent")} text={agent} />
      <FieldBlock title={t("message")} text={message} />
      <FieldBlock title={t("execution-log-instructions")} text={instructions} />
    </Stack>
  );
};

const handoffInput = (label: string, value: unknown) => {
  const record = asRecord(value);
  const agent = stringField(record, "agent_slug");
  const message = stringField(record, "message_for_user");
  const instructions = stringField(record, "agent_instructions");
  if (!agent.trim() && !message.trim() && !instructions.trim()) return null;
  return (
    <HandoffInput
      label={label}
      value={value}
      agent={agent}
      message={message}
      instructions={instructions}
    />
  );
};

const handoffResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  if (!record || typeof record.message !== "string") return null;
  const agent = stringField(record, "to_agent_name") || stringField(record, "to_agent_slug");
  return (
    <HandoffResult
      label={label}
      value={value}
      message={record.message}
      failed={record.success === false}
      agent={agent}
    />
  );
};

const HandoffResult = ({
  label,
  value,
  message,
  failed,
  agent,
}: {
  label: string;
  value: unknown;
  message: string;
  failed?: boolean;
  agent: string;
}) => {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={message} failed={failed} />
      <FieldBlock title={t("agent")} text={agent} />
    </Stack>
  );
};

const knowledgeResult = (label: string, value: unknown) => {
  const record = asRecord(value);
  const name = stringField(record, "name");
  const brief = stringField(record, "brief");
  const text = stringField(record, "text");
  const message = stringField(record, "message");
  if (!name.trim() && !text.trim() && !message.trim()) return null;
  return (
    <Stack gap="xs">
      <PayloadHeader label={label} value={value} />
      <StatusLine message={message} />
      {name.trim() && (
        <Text size="sm" fw={600} style={{ wordBreak: "break-word" }}>
          {name}
        </Text>
      )}
      {brief.trim() && (
        <Text size="sm" c="dimmed" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
          {brief}
        </Text>
      )}
      <MarkdownBlock markdown={text} />
    </Stack>
  );
};

type PayloadKind = "input" | "result";

const TOOL_PAYLOAD_VIEWS: Record<
  string,
  Partial<Record<PayloadKind, (label: string, value: unknown) => ReactElement | null>>
> = {
  read_attachment: {
    input: readAttachmentInput,
    result: readAttachmentResult,
  },
  change_conversation_summary: {
    input: summaryInput,
    result: statusResult,
  },
  query_organization_tags: {
    result: organizationTagsResult,
  },
  change_conversation_tags: {
    input: conversationTagsInput,
    result: conversationTagsResult,
  },
  create_image: {
    input: createImageInput,
    result: producedFileResult,
  },
  generate_video: {
    input: generateVideoInput,
    result: producedFileResult,
  },
  edit_video: {
    input: editVideoInput,
    result: producedFileResult,
  },
  create_speech: {
    input: speechInput,
    result: producedFileResult,
  },
  generate_dialogue: {
    input: dialogueInput,
    result: producedFileResult,
  },
  generate_text_file: {
    input: textFileInput,
    result: producedFileResult,
  },
  generate_excel_file: {
    result: producedFileResult,
  },
  generate_document_file: {
    input: documentFileInput,
    result: producedFileResult,
  },
  render_document_template: {
    result: producedFileResult,
  },
  generate_gamma_attachment: {
    input: gammaInput,
    result: producedFileResult,
  },
  list_attachments: {
    result: listAttachmentsResult,
  },
  change_attachment_tags: {
    input: attachmentTagsInput,
    result: attachmentTagsResult,
  },
  change_document_tags: {
    input: documentTagsInput,
    result: documentTagsResult,
  },
  create_organization_tag: {
    input: organizationTagInput,
    result: organizationTagResult,
  },
  query_conversation: {
    input: questionInput,
    result: answerResult,
  },
  fetch_url: {
    input: fetchUrlInput,
    result: fetchUrlResult,
  },
  explore_web: {
    input: exploreWebInput,
    result: exploreWebResult,
  },
  send_email: {
    input: sendEmailInput,
    result: sendEmailResult,
  },
  create_file_share: {
    input: fileShareInput,
    result: fileShareResult,
  },
  request_signature: {
    input: signatureInput,
    result: signatureResult,
  },
  update_attachment_visibility: {
    input: visibilityInput,
    result: visibilityResult,
  },
  handoff_to_agent: {
    input: handoffInput,
    result: handoffResult,
  },
  read_knowledge_base_document: {
    result: knowledgeResult,
  },
};

export const ExecutionLogPayload = ({
  label,
  kind,
  toolName,
  value,
}: {
  label: string;
  kind: PayloadKind;
  toolName?: string | null;
  value: unknown;
}) => {
  const view = toolName ? TOOL_PAYLOAD_VIEWS[toolName]?.[kind]?.(label, value) : null;
  return view ?? <JsonPayload label={label} value={value} />;
};
