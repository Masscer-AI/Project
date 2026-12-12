import { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Box, Modal, Stack, UnstyledButton } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { IconPlayerPlay } from "@tabler/icons-react";
import { HtmlPreviewModal } from "../HtmlPreview/HtmlPreview";
import { isHtmlFile } from "../HtmlPreview/HtmlFrame";
import { DocumentFileIcon, getDocumentFileMeta } from "../../modules/documentFileMeta";

export type GalleryMediaKind = "image" | "video" | "audio" | "document";

export function mediaKindFromFile(
  contentType = "",
  name = ""
): GalleryMediaKind {
  const ct = contentType.toLowerCase().split(";")[0].trim();
  if (ct.startsWith("image/")) return "image";
  if (ct.startsWith("video/")) return "video";
  if (ct.startsWith("audio/")) return "audio";
  const lowerName = name.toLowerCase().split(/[?#]/)[0];
  if (/\.(png|jpe?g|gif|webp|bmp|svg)$/.test(lowerName)) return "image";
  if (/\.(mp4|webm|mov|m4v|ogv)$/.test(lowerName)) return "video";
  if (/\.(mp3|wav|ogg|m4a|aac|flac)$/.test(lowerName)) return "audio";
  return "document";
}

const COVER_IMAGE: React.CSSProperties = {
  width: "100%",
  height: "100%",
  objectFit: "cover",
  display: "block",
};

export function DocumentTypeMark({
  name,
  contentType = "",
  size = 52,
}: {
  name: string;
  contentType?: string;
  size?: number;
}) {
  const meta = getDocumentFileMeta(name, contentType);
  const iconSize = size >= 48 ? 28 : 22;
  return (
    <Box
      style={{
        width: size,
        height: size,
        borderRadius: size >= 48 ? 12 : 10,
        background: `var(--mantine-color-${meta.color}-9)`,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        flexShrink: 0,
      }}
    >
      <DocumentFileIcon
        name={name}
        contentType={contentType}
        size={iconSize}
        color="white"
      />
    </Box>
  );
}

export function DocumentFilePreview({
  name,
  url,
  contentType = "",
  size = 52,
}: {
  name: string;
  url?: string | null;
  contentType?: string;
  size?: number;
}) {
  const html = Boolean(url) && isHtmlFile(name, url || "", contentType);
  const [opened, { open, close }] = useDisclosure(false);
  const mark = (
    <DocumentTypeMark name={name} contentType={contentType} size={size} />
  );
  if (!html || !url) return mark;
  return (
    <>
      <UnstyledButton onClick={open} aria-label={name}>
        {mark}
      </UnstyledButton>
      <HtmlPreviewModal opened={opened} onClose={close} src={url} title={name} />
    </>
  );
}

export function GalleryAudioControl({ url }: { url: string }) {
  return (
    <audio
      controls
      src={url}
      preload="metadata"
      playsInline
      style={{ width: "100%" }}
    />
  );
}

export function GalleryMediaPreview({
  kind,
  url,
  name,
  label,
  lightboxHeader,
  lightboxFooter,
}: {
  kind: "image" | "video";
  url: string;
  name: string;
  label?: string;
  lightboxHeader?: ReactNode;
  lightboxFooter?: ReactNode;
}) {
  const { t } = useTranslation();
  const [opened, { open, close }] = useDisclosure(false);
  const accessibleName = label || name;
  const aspectRatio = kind === "image" ? "1 / 1" : "16 / 9";

  return (
    <>
      <UnstyledButton
        onClick={open}
        style={{
          display: "block",
          width: "100%",
          position: "relative",
        }}
        aria-label={accessibleName}
      >
        <Box
          style={{
            aspectRatio,
            background: "var(--mantine-color-dark-7)",
            overflow: "hidden",
          }}
        >
          {kind === "image" ? (
            <img src={url} alt={accessibleName} style={COVER_IMAGE} />
          ) : (
            <video
              src={url}
              muted
              playsInline
              preload="metadata"
              style={COVER_IMAGE}
            />
          )}
          {kind === "video" && (
            <Box
              style={{
                position: "absolute",
                inset: 0,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                background: "rgba(0,0,0,0.35)",
              }}
            >
              <Box
                style={{
                  width: 44,
                  height: 44,
                  borderRadius: "50%",
                  background: "rgba(0,0,0,0.65)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                <IconPlayerPlay size={22} color="white" />
              </Box>
            </Box>
          )}
        </Box>
      </UnstyledButton>
      <Modal
        opened={opened}
        onClose={close}
        title={kind === "video" ? t("generated-video") : t("image-preview")}
        size="lg"
        centered
      >
        <Stack gap="md">
          {lightboxHeader}
          {kind === "image" ? (
            <img
              src={url}
              alt={accessibleName}
              style={{
                width: "100%",
                maxHeight: "calc(100vh - 240px)",
                objectFit: "contain",
                borderRadius: 8,
              }}
            />
          ) : (
            <video
              src={url}
              controls
              autoPlay
              playsInline
              style={{
                width: "100%",
                maxHeight: "calc(100vh - 240px)",
                borderRadius: 8,
              }}
            />
          )}
          {lightboxFooter}
        </Stack>
      </Modal>
    </>
  );
}
