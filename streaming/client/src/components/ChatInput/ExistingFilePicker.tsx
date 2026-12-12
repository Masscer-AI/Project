import { useEffect, useRef, useState, type CSSProperties } from "react";
import toast from "react-hot-toast";
import { useTranslation } from "react-i18next";
import {
  Badge,
  Button,
  Card,
  Group,
  Loader,
  Modal,
  ScrollArea,
  SimpleGrid,
  Stack,
  Tabs,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { IconMusic, IconPlus, IconRefresh, IconSearch } from "@tabler/icons-react";
import {
  generateDocumentBrief,
  getDocuments,
  getGalleryItems,
  syncDriveDocument,
  TGalleryItem,
  TGalleryType,
} from "../../modules/apiCalls";
import { useStore } from "../../modules/store";
import { TAttachment, TDocument } from "../../types";
import { isHtmlFile } from "../HtmlPreview/HtmlFrame";
import {
  DocumentFilePreview,
  GalleryAudioControl,
  GalleryMediaKind,
  GalleryMediaPreview,
  mediaKindFromFile,
} from "../GalleryMedia/GalleryMediaPreview";

const PAGE_SIZE = 24;

type PickerTab = "knowledge-base" | TGalleryType;

const EMPTY_COUNTS: Record<TGalleryType, number> = {
  image: 0,
  video: 0,
  audio: 0,
  document: 0,
};

function galleryAttachmentType(item: TGalleryItem): string {
  if (item.content_type) return item.content_type;
  if (item.type === "image") return "image/*";
  if (item.type === "video") return "video/*";
  if (item.type === "audio") return "audio/*";
  return "application/octet-stream";
}

function knowledgeBaseAttachment(document: TDocument): TAttachment {
  const kind = mediaKindFromFile(document.content_type || "", document.name);
  const fileUrl = document.file_url || "";
  const html = Boolean(fileUrl) && isHtmlFile(document.name, fileUrl, document.content_type);
  const showFile =
    Boolean(fileUrl) &&
    (kind === "image" || kind === "video" || kind === "audio" || html);
  return {
    content: showFile ? fileUrl : document.text,
    name: document.name,
    type: document.content_type || "text/plain",
    id: document.id,
    mode: "all_possible_text",
    text: document.text,
  };
}

function galleryAttachment(item: TGalleryItem): TAttachment {
  return {
    content: item.url,
    name: item.name,
    type: galleryAttachmentType(item),
    id: item.id,
    attachment_id: item.id,
    mode: "all_possible_text",
    text: "",
  };
}

function matchesDocument(document: TDocument, query: string): boolean {
  if (!query) return true;
  const name = document.name?.toLowerCase() || "";
  const brief = document.brief?.toLowerCase() || "";
  return name.includes(query) || brief.includes(query);
}

export function ExistingFilePicker({
  opened,
  onClose,
  existingFilesOnly = false,
}: {
  opened: boolean;
  onClose: () => void;
  existingFilesOnly?: boolean;
}) {
  const { t } = useTranslation();
  const [tab, setTab] = useState<PickerTab>("knowledge-base");
  const [search, setSearch] = useState("");
  const [debouncedSearch] = useDebouncedValue(search, 300);
  const [documents, setDocuments] = useState<TDocument[]>([]);
  const [docsLoading, setDocsLoading] = useState(false);
  const [galleryItems, setGalleryItems] = useState<TGalleryItem[]>([]);
  const [counts, setCounts] = useState(EMPTY_COUNTS);
  const [offset, setOffset] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [galleryLoading, setGalleryLoading] = useState(false);
  const [galleryLoadingMore, setGalleryLoadingMore] = useState(false);
  const galleryRequest = useRef(0);

  useEffect(() => {
    if (!opened) return;
    let cancelled = false;
    setDocsLoading(true);
    getDocuments({ hasFileOnly: existingFilesOnly })
      .then((docs) => {
        if (!cancelled) setDocuments(Array.isArray(docs) ? docs : []);
      })
      .catch(() => {
        if (!cancelled) {
          toast.error(t("error-loading-documents"));
          setDocuments([]);
        }
      })
      .finally(() => {
        if (!cancelled) setDocsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [opened, existingFilesOnly, t]);

  useEffect(() => {
    if (!opened || tab === "knowledge-base") return;
    const request = ++galleryRequest.current;
    setGalleryLoading(true);
    setGalleryLoadingMore(false);
    setGalleryItems([]);
    getGalleryItems({
      type: tab,
      limit: PAGE_SIZE,
      offset: 0,
      query: debouncedSearch,
    })
      .then((data) => {
        if (request !== galleryRequest.current) return;
        setGalleryItems(data.results || []);
        setOffset(data.offset);
        setHasNext(data.has_next);
        setCounts({ ...EMPTY_COUNTS, ...(data.counts || {}) });
      })
      .catch(() => {
        if (request !== galleryRequest.current) return;
        toast.error(t("gallery-load-error"));
        setGalleryItems([]);
        setHasNext(false);
      })
      .finally(() => {
        if (request === galleryRequest.current) setGalleryLoading(false);
      });
  }, [opened, tab, debouncedSearch, t]);

  useEffect(() => {
    if (!opened || tab !== "knowledge-base") return;
    let cancelled = false;
    getGalleryItems({
      type: "image",
      limit: 1,
      offset: 0,
      query: debouncedSearch,
    })
      .then((data) => {
        if (!cancelled && data.counts) {
          setCounts({ ...EMPTY_COUNTS, ...(data.counts || {}) });
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [opened, tab, debouncedSearch]);

  const handleClose = () => {
    setSearch("");
    setTab("knowledge-base");
    onClose();
  };

  const loadMore = async () => {
    if (tab === "knowledge-base" || galleryLoadingMore) return;
    const request = galleryRequest.current;
    const type = tab;
    setGalleryLoadingMore(true);
    try {
      const data = await getGalleryItems({
        type,
        limit: PAGE_SIZE,
        offset: offset + PAGE_SIZE,
        query: debouncedSearch,
      });
      if (request !== galleryRequest.current) return;
      setGalleryItems((prev) => [...prev, ...(data.results || [])]);
      setOffset(data.offset);
      setHasNext(data.has_next);
      setCounts({ ...EMPTY_COUNTS, ...(data.counts || {}) });
    } catch {
      if (request === galleryRequest.current) toast.error(t("gallery-load-error"));
    } finally {
      if (request === galleryRequest.current) setGalleryLoadingMore(false);
    }
  };

  const query = search.trim().toLowerCase();
  const filteredDocuments = documents.filter((document) =>
    matchesDocument(document, query)
  );
  const loading = tab === "knowledge-base" ? docsLoading : galleryLoading;
  const isEmpty =
    !loading &&
    (tab === "knowledge-base"
      ? filteredDocuments.length === 0
      : galleryItems.length === 0);

  return (
    <Modal
      opened={opened}
      onClose={handleClose}
      title={<Title order={4}>{t("select-documents-to-use")}</Title>}
      size="xl"
      centered
      overlayProps={{ backgroundOpacity: 0.55, blur: 3 }}
    >
      <Stack gap="sm">
        <TextInput
          placeholder={t("gallery-search")}
          aria-label={t("gallery-search")}
          leftSection={<IconSearch size={16} />}
          value={search}
          onChange={(e) => setSearch(e.currentTarget.value)}
        />
        <Tabs value={tab} onChange={(value) => value && setTab(value as PickerTab)}>
          <Tabs.List>
            <Tabs.Tab value="knowledge-base">{t("knowledge-base")}</Tabs.Tab>
            <Tabs.Tab
              value="image"
              rightSection={<TabCount count={counts.image} active={tab === "image"} />}
            >
              {t("images")}
            </Tabs.Tab>
            <Tabs.Tab
              value="video"
              rightSection={<TabCount count={counts.video} active={tab === "video"} />}
            >
              {t("video")}
            </Tabs.Tab>
            <Tabs.Tab
              value="audio"
              rightSection={<TabCount count={counts.audio} active={tab === "audio"} />}
            >
              {t("audio")}
            </Tabs.Tab>
            <Tabs.Tab
              value="document"
              rightSection={
                <TabCount count={counts.document} active={tab === "document"} />
              }
            >
              {t("documents")}
            </Tabs.Tab>
          </Tabs.List>
        </Tabs>
        <ScrollArea.Autosize mah="60vh" offsetScrollbars>
          {loading && (
            <Stack align="center" py="xl">
              <Loader />
              <Text size="sm" c="dimmed">
                {t("loading-documents")}
              </Text>
            </Stack>
          )}
          {isEmpty && (
            <Text c="dimmed" ta="center" py="xl">
              {query
                ? t("existing-files-empty")
                : tab === "knowledge-base"
                  ? t("no-documents-found")
                  : t("gallery-empty")}
            </Text>
          )}
          {!loading && tab === "knowledge-base" && filteredDocuments.length > 0 && (
            <SimpleGrid cols={{ base: 1, xs: 2 }} spacing="sm">
              {filteredDocuments.map((document) => (
                <KnowledgeBaseCard
                  key={document.id}
                  document={document}
                  existingFilesOnly={existingFilesOnly}
                  onUpdated={(updated) =>
                    setDocuments((prev) =>
                      prev.map((item) => (item.id === updated.id ? updated : item))
                    )
                  }
                />
              ))}
            </SimpleGrid>
          )}
          {!loading && tab !== "knowledge-base" && galleryItems.length > 0 && (
            <Stack gap="sm">
              <SimpleGrid
                cols={
                  tab === "image" || tab === "video"
                    ? { base: 1, xs: 2, sm: 3 }
                    : { base: 1, xs: 2 }
                }
                spacing="sm"
              >
                {galleryItems.map((item) => (
                  <GalleryPickerCard key={item.id} item={item} />
                ))}
              </SimpleGrid>
              {hasNext && (
                <Button
                  variant="default"
                  onClick={() => void loadMore()}
                  loading={galleryLoadingMore}
                >
                  {t("gallery-load-more")}
                </Button>
              )}
            </Stack>
          )}
        </ScrollArea.Autosize>
      </Stack>
    </Modal>
  );
}

function TabCount({ count, active }: { count: number; active: boolean }) {
  return (
    <Badge size="xs" variant={active ? "filled" : "light"} radius="xl">
      {count}
    </Badge>
  );
}

function attachedCardStyle(attached: boolean): CSSProperties {
  return {
    backgroundColor: attached ? "var(--mantine-color-violet-light)" : undefined,
    borderColor: attached ? "var(--mantine-color-violet-6)" : undefined,
  };
}

function AddButton({
  attached,
  onClick,
}: {
  attached: boolean;
  onClick: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Button
      onClick={onClick}
      leftSection={<IconPlus size={16} />}
      variant={attached ? "filled" : "light"}
      color={attached ? "violet" : "gray"}
      size="xs"
    >
      {attached ? t("remove-document") : t("add-document")}
    </Button>
  );
}

function KnowledgeBaseCard({
  document,
  existingFilesOnly,
  onUpdated,
}: {
  document: TDocument;
  existingFilesOnly: boolean;
  onUpdated: (document: TDocument) => void;
}) {
  const { addAttachment, attachments, removeAttachment } = useStore((s) => ({
    addAttachment: s.addAttachment,
    attachments: s.chatState.attachments,
    removeAttachment: s.deleteAttachment,
  }));
  const { t } = useTranslation();
  const attachedIndex = attachments.findIndex((a) => a.id == document.id);
  const isAttached = attachedIndex !== -1;
  const kind = mediaKindFromFile(document.content_type || "", document.name);
  const fileUrl = document.file_url || "";
  const hasVisual =
    Boolean(fileUrl) && (kind === "image" || kind === "video" || kind === "audio");
  const visualKind =
    hasVisual && (kind === "image" || kind === "video") ? kind : null;

  const toggle = () => {
    if (!isAttached) {
      addAttachment(knowledgeBaseAttachment(document), true);
      return;
    }
    removeAttachment(attachedIndex);
  };

  const generateBrief = async () => {
    toast.success(t("generating-brief"));
    await generateDocumentBrief(String(document.id));
  };

  const syncFromDrive = async () => {
    try {
      toast.loading(t("drive-sync-loading"), { id: `sync-${document.id}` });
      const updated = await syncDriveDocument(document.id);
      if (isAttached) {
        removeAttachment(attachedIndex);
        addAttachment(knowledgeBaseAttachment(updated), true);
      }
      onUpdated(updated);
      toast.success(t("drive-sync-success"), { id: `sync-${document.id}` });
    } catch {
      toast.error(t("drive-sync-error"), { id: `sync-${document.id}` });
    }
  };

  return (
    <Card padding={visualKind ? 0 : "sm"} radius="md" withBorder style={attachedCardStyle(isAttached)}>
      {visualKind && (
        <GalleryMediaPreview
          kind={visualKind}
          url={fileUrl}
          name={document.name}
        />
      )}
      <Stack gap="xs" p={visualKind ? "sm" : 0}>
        {hasVisual && kind === "audio" && (
          <>
            <Group gap="xs" wrap="nowrap">
              <IconMusic size={18} />
              <Text fw={500} lineClamp={2} style={{ flex: 1 }}>
                {document.name}
              </Text>
            </Group>
            <GalleryAudioControl url={fileUrl} />
          </>
        )}
        {kind === "document" && (
          <Group gap="sm" wrap="nowrap" align="flex-start">
            <DocumentFilePreview
              name={document.name}
              url={fileUrl}
              contentType={document.content_type}
              size={44}
            />
            <Text fw={500} lineClamp={2} style={{ flex: 1 }}>
              {document.name}
            </Text>
          </Group>
        )}
        {kind !== "audio" && kind !== "document" && (
          <Text fw={500} lineClamp={2}>
            {document.name}
          </Text>
        )}
        {document.brief && (
          <Text size="sm" c="dimmed" lineClamp={3}>
            {document.brief}
          </Text>
        )}
        {existingFilesOnly && (
          <Text size="xs" c="dimmed">
            {document.has_file ? t("source-file-available") : t("source-file-missing")}
            {document.is_drive_linked ? ` · ${t("drive-linked-badge")}` : ""}
          </Text>
        )}
        <Group gap="xs">
          <AddButton attached={isAttached} onClick={toggle} />
          {document.is_drive_linked && (
            <Button
              onClick={() => void syncFromDrive()}
              leftSection={<IconRefresh size={16} />}
              variant="light"
              size="xs"
            >
              {t("drive-sync-action")}
            </Button>
          )}
          {!document.brief && (
            <Button
              onClick={() => void generateBrief()}
              leftSection={<IconPlus size={16} />}
              variant="light"
              size="xs"
            >
              {t("generate-brief")}
            </Button>
          )}
        </Group>
      </Stack>
    </Card>
  );
}

function GalleryPickerCard({ item }: { item: TGalleryItem }) {
  const { addAttachment, attachments, removeAttachment } = useStore((s) => ({
    addAttachment: s.addAttachment,
    attachments: s.chatState.attachments,
    removeAttachment: s.deleteAttachment,
  }));
  const attachedIndex = attachments.findIndex(
    (a) => a.attachment_id === item.id || a.id === item.id
  );
  const isAttached = attachedIndex !== -1;
  const kind: GalleryMediaKind = item.type;
  const visualKind = kind === "image" || kind === "video" ? kind : null;

  const toggle = () => {
    if (!isAttached) {
      addAttachment(galleryAttachment(item), true);
      return;
    }
    removeAttachment(attachedIndex);
  };

  return (
    <Card
      padding={visualKind ? 0 : "sm"}
      radius="md"
      withBorder
      style={attachedCardStyle(isAttached)}
    >
      {visualKind && (
        <GalleryMediaPreview
          kind={visualKind}
          url={item.url}
          name={item.name}
          label={item.prompt || item.name}
        />
      )}
      <Stack gap="xs" p={visualKind ? "sm" : 0}>
        {kind === "audio" && (
          <>
            <Group gap="xs" wrap="nowrap">
              <IconMusic size={18} />
              <Text fw={500} lineClamp={2} style={{ flex: 1 }}>
                {item.name}
              </Text>
            </Group>
            <GalleryAudioControl url={item.url} />
          </>
        )}
        {kind === "document" && (
          <Group gap="sm" wrap="nowrap" align="flex-start">
            <DocumentFilePreview
              name={item.name}
              url={item.url}
              contentType={item.content_type}
              size={44}
            />
            <Stack gap={2} style={{ flex: 1, minWidth: 0 }}>
              <Text fw={500} lineClamp={2}>
                {item.name}
              </Text>
              {item.prompt && (
                <Text size="xs" c="dimmed" lineClamp={2}>
                  {item.prompt}
                </Text>
              )}
            </Stack>
          </Group>
        )}
        {visualKind && (
          <Text fw={500} lineClamp={2}>
            {item.prompt || item.name}
          </Text>
        )}
        <AddButton attached={isAttached} onClick={toggle} />
      </Stack>
    </Card>
  );
}
