import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import {
  Badge,
  Box,
  Button,
  Card,
  Grid,
  Group,
  Loader,
  Modal,
  NativeSelect,
  Popover,
  ScrollArea,
  Stack,
  Table,
  Text,
  Textarea,
  Title,
  UnstyledButton,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconArrowLeft,
  IconDownload,
  IconInfoCircle,
  IconRefresh,
} from "@tabler/icons-react";
import { AppPage } from "../../components/AppPage/AppPage";
import { watchlistLabel } from "../pld/expediente/watchlistLabels";
import { PldOperationsCard } from "./PldOperationsCard";
import { PldThresholdsCard } from "./PldThresholdsCard";
import {
  approvePldScreening,
  deletePldEntity,
  downloadPldEntityBundle,
  downloadPldEntityDocument,
  downloadPldEntityPacket,
  downloadPldRunBundle,
  downloadPldRunPacket,
  getPldEntityProgress,
  getPldMatrix,
  listPldEntities,
  listPldEntityRuns,
  sendPldEntityInvite,
  requestPldScreeningInfo,
  setPldEntityMatrixProfile,
  startPldEntityRun,
  startPldPpeScreening,
  TPldEntity,
  TPldEntityProgress,
  TPldMatrix,
  TPldNextStep,
  TPldRun,
  TPldScreeningRequest,
  TPldScreeningReview,
  TPldScreeningSubject,
} from "../../modules/apiCalls";
import {
  CLOSED,
  entityDisplayName,
  riskBadgeColor,
  stepBadgeColor,
} from "./entityDisplay";

type TScreeningSearch = NonNullable<TPldEntityProgress["screening_searches"]>[number];

type TScreeningGroup = {
  key: string;
  label: string;
  subject: TPldScreeningSubject | null;
  terms: string[];
  checks: { term: string; list: string; hits: number }[];
  listCount: number;
  hits: number;
};

function groupScreeningSearches(searches: TScreeningSearch[]): TScreeningGroup[] {
  const groups = new Map<string, TScreeningGroup>();
  const lists = new Map<string, Set<string>>();
  for (const search of searches) {
    const term = (search.terms || []).join(" ");
    const subject = search.subject || null;
    const key = subject?.key || `term:${term}`;
    let group = groups.get(key);
    if (!group) {
      group = {
        key,
        label: subject?.name || subject?.rfc || term,
        subject,
        terms: [],
        checks: [],
        listCount: 0,
        hits: 0,
      };
      groups.set(key, group);
      lists.set(key, new Set());
    }
    if (!group.terms.includes(term)) group.terms.push(term);
    const detailed = search.results || [];
    const items = detailed.length
      ? detailed.map((item) => ({
          list: watchlistLabel(item.list_slug, item.list_name),
          hits: item.hit_count,
        }))
      : [{
          list: (search.lists || []).map((slug) => watchlistLabel(slug)).join(", "),
          hits: search.hit_count,
        }];
    for (const item of items) {
      group.checks.push({ term, ...item });
      group.hits += item.hits;
      lists.get(key)?.add(item.list);
    }
  }
  return [...groups.values()].map((group) => ({
    ...group,
    listCount: lists.get(group.key)?.size || 0,
  }));
}

function hitsLabel(t: (key: string, options?: { count: number }) => string, hits: number) {
  return hits === 0
    ? t("compliance-screening-hits_zero")
    : t("compliance-screening-hits", { count: hits });
}

function ScreeningSubjectCell({ group }: { group: TScreeningGroup }) {
  const { t } = useTranslation();
  const { subject } = group;
  const roles = (subject?.roles || [])
    .map((role) => t(`compliance-screening-role-${role}`, { defaultValue: role }))
    .join(" · ");
  const sources = (subject?.sources || [])
    .map((source) => t(`compliance-screening-source-${source}`, { defaultValue: source }))
    .join(" · ");
  return (
    <Popover width={320} position="bottom-start" withArrow shadow="md">
      <Popover.Target>
        <UnstyledButton aria-label={t("compliance-screening-subject-open")}>
          <Group gap={4} wrap="nowrap">
            <Text size="sm" fw={500} td="underline" style={{ textDecorationStyle: "dotted" }}>
              {group.label}
            </Text>
            <IconInfoCircle size={14} style={{ flexShrink: 0, opacity: 0.6 }} />
          </Group>
          <Text size="xs" c="dimmed">
            {roles || t("compliance-screening-subject-unmatched")}
          </Text>
        </UnstyledButton>
      </Popover.Target>
      <Popover.Dropdown>
        <Stack gap={6}>
          {subject ? (
            <>
              <Text size="sm" fw={600}>
                {subject.name || subject.rfc}
              </Text>
              <Text size="xs">
                <Text span c="dimmed" size="xs">
                  {t("compliance-screening-subject-role")}:{" "}
                </Text>
                {roles}
              </Text>
              {subject.rfc ? (
                <Text size="xs">
                  <Text span c="dimmed" size="xs">
                    RFC:{" "}
                  </Text>
                  {subject.rfc}
                </Text>
              ) : null}
              <Text size="xs">
                <Text span c="dimmed" size="xs">
                  {t("compliance-screening-subject-source")}:{" "}
                </Text>
                {sources}
              </Text>
            </>
          ) : (
            <Text size="xs">{t("compliance-screening-subject-unknown")}</Text>
          )}
          <Text size="xs">
            <Text span c="dimmed" size="xs">
              {t("compliance-screening-searched-terms")}:{" "}
            </Text>
            {group.terms.join(" · ")}
          </Text>
        </Stack>
      </Popover.Dropdown>
    </Popover>
  );
}

function ScreeningListsCell({ group }: { group: TScreeningGroup }) {
  const { t } = useTranslation();
  return (
    <Popover width={460} position="bottom-start" withArrow shadow="md">
      <Popover.Target>
        <UnstyledButton aria-label={t("compliance-screening-lists-open")}>
          <Group gap={4} wrap="nowrap">
            <Text size="sm" td="underline" style={{ textDecorationStyle: "dotted" }}>
              {t("compliance-screening-list-count", { count: group.listCount })}
            </Text>
            <IconInfoCircle size={14} style={{ flexShrink: 0, opacity: 0.6 }} />
          </Group>
        </UnstyledButton>
      </Popover.Target>
      <Popover.Dropdown p="xs">
        <ScrollArea.Autosize mah={360}>
          <Table striped>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("compliance-screening-audit-term")}</Table.Th>
                <Table.Th>{t("compliance-screening-audit-list")}</Table.Th>
                <Table.Th>{t("compliance-screening-audit-result")}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {group.checks.map((check, index) => (
                <Table.Tr key={`${check.term}-${check.list}-${index}`}>
                  <Table.Td>
                    <Text size="xs">{check.term}</Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs">{check.list}</Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c={check.hits > 0 ? "red" : undefined}>
                      {hitsLabel(t, check.hits)}
                    </Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea.Autosize>
      </Popover.Dropdown>
    </Popover>
  );
}

const NEXT_STEP_COLORS: Record<TPldNextStep["actor"], string> = {
  reviewer: "violet",
  counterparty: "orange",
  system: "blue",
  done: "green",
};

const SIGNER_COLORS: Record<string, string> = {
  pending: "gray",
  signed: "green",
  rejected: "red",
};

function NextStepCard({
  step,
  packet,
  downloading,
  onDownloadPacket,
}: {
  step: TPldNextStep;
  packet: "signed" | "draft" | "";
  downloading: boolean;
  onDownloadPacket: () => void;
}) {
  const { t, i18n } = useTranslation();
  const color = step.code === "packet_failed" ? "red" : NEXT_STEP_COLORS[step.actor];
  const formatWhen = (value: string) =>
    new Date(value).toLocaleString(i18n.language, {
      dateStyle: "medium",
      timeStyle: "short",
    });
  const { params } = step;

  return (
    <Card
      withBorder
      p="lg"
      style={{ borderLeft: `4px solid var(--mantine-color-${color}-6)` }}
    >
      <Group justify="space-between" align="flex-start" wrap="wrap" gap="md">
        <Stack gap="xs" style={{ flex: 1, minWidth: 260 }}>
          <Group gap="sm">
            <Badge variant="light" color={color}>
              {t(`compliance-next-actor-${step.actor}`)}
            </Badge>
            <Title order={4}>{t(`compliance-next-${step.code}-title`)}</Title>
          </Group>
          <Text size="sm">
            {t(`compliance-next-${step.code}-body`, {
              count: params.count ?? 0,
              semaphore: params.semaphore
                ? t(`compliance-risk-${params.semaphore}`, {
                    defaultValue: params.semaphore,
                  })
                : "",
              date: params.sent_at
                ? formatWhen(params.sent_at)
                : params.completed_at
                  ? formatWhen(params.completed_at)
                  : "",
            })}
          </Text>
          {(params.signers || []).map((signer) => (
            <Group key={signer.email} gap="sm" wrap="nowrap">
              <Badge variant="light" color={SIGNER_COLORS[signer.status] || "gray"}>
                {t(`compliance-next-signer-${signer.status}`)}
              </Badge>
              <Text size="sm" truncate>
                {signer.name} · {signer.email}
                {signer.signed_at ? ` · ${formatWhen(signer.signed_at)}` : ""}
              </Text>
            </Group>
          ))}
        </Stack>
        {packet ? (
          <Button
            variant="light"
            leftSection={<IconDownload size={16} />}
            loading={downloading}
            onClick={onDownloadPacket}
          >
            {t(`compliance-next-download-${packet}`)}
          </Button>
        ) : null}
      </Group>
    </Card>
  );
}

const REVIEW_MESSAGE_LIMIT = 400;

type TReviewMode = "comment" | "request";

function ScreeningReviewsCard({
  reviews,
  requests,
}: {
  reviews: TPldScreeningReview[];
  requests: TPldScreeningRequest[];
}) {
  const { t, i18n } = useTranslation();
  const formatWhen = (value: string) =>
    new Date(value).toLocaleString(i18n.language, {
      dateStyle: "medium",
      timeStyle: "short",
    });
  const requestById = new Map(requests.map((item) => [item.id, item]));

  return (
    <Card withBorder p="lg">
      <Stack gap="md">
        <Title order={4}>{t("compliance-review-history-title")}</Title>
        {[...reviews].reverse().map((review) => {
          const request = review.request_id ? requestById.get(review.request_id) : undefined;
          const decision =
            review.decision === "info_requested"
              ? "info_requested"
              : review.comment
                ? "approved_with_comment"
                : "approved";
          return (
            <Stack key={`${review.at}-${review.decision}`} gap={4}>
              <Group justify="space-between" wrap="nowrap" align="flex-start">
                <Badge
                  variant="light"
                  color={review.decision === "info_requested" ? "orange" : "green"}
                >
                  {t(`compliance-review-decision-${decision}`)}
                </Badge>
                <Text size="xs" c="dimmed">
                  {formatWhen(review.at)}
                </Text>
              </Group>
              <Text size="xs" c="dimmed">
                {review.reviewer.name}
                {review.reviewer.email ? ` · ${review.reviewer.email}` : ""}
              </Text>
              {review.comment ? (
                <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>
                  {review.comment}
                </Text>
              ) : null}
              {request ? (
                request.status === "open" ? (
                  <Text size="sm" c="orange">
                    {t("compliance-review-request-waiting")}
                  </Text>
                ) : (
                  <Stack gap={2}>
                    <Text size="sm" fw={600}>
                      {t("compliance-review-request-answer")}
                    </Text>
                    {request.text_answer ? (
                      <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>
                        {request.text_answer}
                      </Text>
                    ) : null}
                    {request.document_filename ? (
                      <Text size="sm">
                        {t("compliance-review-request-file", {
                          name: request.document_filename,
                        })}
                      </Text>
                    ) : null}
                  </Stack>
                )
              ) : null}
            </Stack>
          );
        })}
      </Stack>
    </Card>
  );
}

export default function ComplianceEntityPage() {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const { entityId = "" } = useParams<{ entityId: string }>();
  const [entity, setEntity] = useState<TPldEntity | null>(null);
  const [progress, setProgress] = useState<TPldEntityProgress | null>(null);
  const [matrix, setMatrix] = useState<TPldMatrix | null>(null);
  const [runs, setRuns] = useState<TPldRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [missing, setMissing] = useState(false);
  const [changingProfile, setChangingProfile] = useState(false);
  const [approving, setApproving] = useState(false);
  const [reviewMode, setReviewMode] = useState<TReviewMode | null>(null);
  const [reviewText, setReviewText] = useState("");
  const [startingPpe, setStartingPpe] = useState(false);
  const [inviting, setInviting] = useState(false);
  const [startingRun, setStartingRun] = useState(false);
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);
  const [newRunOpened, { open: openNewRun, close: closeNewRun }] =
    useDisclosure(false);
  const [deleteOpened, { open: openDelete, close: closeDelete }] =
    useDisclosure(false);
  const [ppeOpened, { open: openPpe, close: closePpe }] = useDisclosure(false);

  const backToHub = () => navigate("/compliance");

  const loadEntity = async () => {
    const rows = (await listPldEntities()).results || [];
    const row = rows.find((item) => item.id === entityId) || null;
    setEntity(row);
    setMissing(row === null);
    return row;
  };

  const loadRuns = async () => {
    try {
      setRuns((await listPldEntityRuns(entityId)).results);
    } catch {
      toast.error(t("compliance-history-error"));
    }
  };

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      setProgress(null);
      setRuns([]);
      try {
        const rows = (await listPldEntities()).results || [];
        const row = rows.find((item) => item.id === entityId) || null;
        if (!active) return;
        setEntity(row);
        setMissing(row === null);
        if (!row) return;
        const [progressData, matrixData] = await Promise.all([
          getPldEntityProgress(entityId),
          getPldMatrix(),
        ]);
        if (!active) return;
        setProgress(progressData);
        setMatrix(matrixData);
      } catch {
        if (active) toast.error(t("compliance-progress-error"));
      } finally {
        if (active) setLoading(false);
      }
      try {
        const runData = await listPldEntityRuns(entityId);
        if (active) setRuns(runData.results);
      } catch {
        if (active) toast.error(t("compliance-history-error"));
      }
    };
    void load();
    return () => {
      active = false;
    };
  }, [entityId, t]);

  const shouldPoll =
    progress?.ppe_status === "pending" || progress?.next_step?.actor === "system";

  useEffect(() => {
    if (!shouldPoll) return;
    const timer = window.setInterval(() => {
      void getPldEntityProgress(entityId)
        .then(setProgress)
        .catch(() => undefined);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [entityId, shouldPoll]);

  const profileOptions = [
    { value: "", label: t("compliance-matrix-base") },
    ...(matrix?.profiles || []).map((row) => ({ value: row.id, label: row.name })),
  ];

  const handleDownload = async (key: string, run: () => Promise<void>) => {
    setDownloadingKey(key);
    try {
      await run();
    } catch {
      toast.error(t("compliance-files-download-error"));
    } finally {
      setDownloadingKey(null);
    }
  };

  const handleProfileChange = async (value: string) => {
    setChangingProfile(true);
    try {
      setEntity(await setPldEntityMatrixProfile(entityId, value || null));
      setProgress(await getPldEntityProgress(entityId));
    } catch {
      toast.error(t("compliance-matrix-assign-error"));
    } finally {
      setChangingProfile(false);
    }
  };

  const openReview = (mode: TReviewMode) => {
    setReviewText("");
    setReviewMode(mode);
  };

  const handleApproveScreening = async (comment = "") => {
    setApproving(true);
    try {
      setProgress(await approvePldScreening(entityId, comment));
      await loadEntity();
      setReviewMode(null);
    } catch {
      toast.error(t("compliance-screening-approve-error"));
    } finally {
      setApproving(false);
    }
  };

  const handleRequestInfo = async () => {
    setApproving(true);
    try {
      setProgress(await requestPldScreeningInfo(entityId, reviewText.trim()));
      setReviewMode(null);
      toast.success(t("compliance-review-request-sent"));
    } catch {
      toast.error(t("compliance-review-request-error"));
    } finally {
      setApproving(false);
    }
  };

  const handleStartPpe = async () => {
    setStartingPpe(true);
    try {
      setProgress(await startPldPpeScreening(entityId));
      await loadEntity();
      closePpe();
    } catch {
      toast.error(t("compliance-ppe-start-error"));
    } finally {
      setStartingPpe(false);
    }
  };

  const handleInvite = async () => {
    setInviting(true);
    try {
      await sendPldEntityInvite(entityId);
      toast.success(t("compliance-invite-sent"));
      await loadEntity();
    } catch {
      toast.error(t("compliance-invite-send-error"));
    } finally {
      setInviting(false);
    }
  };

  const handleStartRun = async () => {
    setStartingRun(true);
    try {
      const updated = await startPldEntityRun(entityId);
      closeNewRun();
      toast.success(t("compliance-new-run-started"));
      if (updated.relationship == null) {
        navigate("/pld/expediente");
        return;
      }
      setEntity(updated);
      setProgress(await getPldEntityProgress(entityId));
      await loadRuns();
    } catch {
      toast.error(t("compliance-new-run-error"));
    } finally {
      setStartingRun(false);
    }
  };

  const handleDelete = async () => {
    try {
      await deletePldEntity(entityId);
      toast.success(t("compliance-counterparty-deleted"));
      closeDelete();
      backToHub();
    } catch {
      toast.error(t("compliance-counterparty-delete-error"));
    }
  };

  const formatDate = (value: string) => new Date(value).toLocaleDateString();

  const backButton = (
    <Group>
      <Button
        variant="subtle"
        color="gray"
        leftSection={<IconArrowLeft size={16} />}
        onClick={backToHub}
      >
        {t("compliance-back-to-hub")}
      </Button>
    </Group>
  );

  if (loading || missing || !entity) {
    return (
      <AppPage title={t("compliance-hub-title")}>
        <Box w="100%" maw="80rem" mx="auto">
          <Stack gap="md">
            {backButton}
            {loading ? (
              <Group justify="center" py="xl">
                <Loader color="violet" size="sm" />
              </Group>
            ) : (
              <Text c="dimmed" ta="center" py="xl">
                {t("compliance-entity-not-found")}
              </Text>
            )}
          </Stack>
        </Box>
      </AppPage>
    );
  }

  const name = entityDisplayName(entity);
  const closed = CLOSED.has(entity.expedient?.status || "");
  const screeningReviews = progress?.screening_reviews || [];
  const openScreeningRequests = (progress?.screening_requests || []).filter(
    (item) => item.status === "open"
  );
  const reviewTextReady = reviewText.trim().length > 0;
  const searches = progress?.screening_searches || [];
  const screeningGroups = groupScreeningSearches(searches);

  return (
    <AppPage title={name}>
      <Box w="100%" maw="80rem" mx="auto">
        <Stack gap="lg">
          {backButton}

          <Group justify="space-between" align="flex-start" wrap="wrap">
            <Stack gap={4} style={{ minWidth: 0 }}>
              <Group gap="sm">
                <Title order={2}>{name}</Title>
                {entity.expedient?.semaphore ? (
                  <Badge variant="light" color={riskBadgeColor(entity.expedient.semaphore)}>
                    {t(`compliance-risk-${entity.expedient.semaphore}`, {
                      defaultValue: entity.expedient.semaphore,
                    })}
                  </Badge>
                ) : null}
              </Group>
              <Text size="sm" c="dimmed">
                {t(`compliance-person-${entity.person_type}`)}
                {" · "}
                {entity.relationship
                  ? t(`compliance-rel-${entity.relationship}`)
                  : t("compliance-self-entity")}
                {entity.rfc ? ` · ${entity.rfc}` : ""}
                {entity.email ? ` · ${entity.email}` : ""}
              </Text>
              {entity.expedient ? (
                <Text size="sm" c="dimmed">
                  {t(`compliance-status-${entity.expedient.status}`, {
                    defaultValue: entity.expedient.status,
                  })}
                </Text>
              ) : null}
            </Stack>
            <Group gap="xs">
              {closed ? (
                <Button leftSection={<IconRefresh size={16} />} onClick={openNewRun}>
                  {t("compliance-new-run")}
                </Button>
              ) : null}
              {entity.relationship ? (
                <>
                  <Button
                    variant="default"
                    loading={inviting}
                    onClick={() => void handleInvite()}
                  >
                    {entity.invite?.status === "pending"
                      ? t("compliance-invite-resend")
                      : t("compliance-invite-send")}
                  </Button>
                  <Button color="red" variant="light" onClick={openDelete}>
                    {t("delete")}
                  </Button>
                </>
              ) : null}
            </Group>
          </Group>

          {progress?.next_step ? (
            <NextStepCard
              step={progress.next_step}
              packet={progress.files.packet}
              downloading={downloadingKey === "packet"}
              onDownloadPacket={() =>
                void handleDownload("packet", () =>
                  downloadPldEntityPacket(entityId, progress.files.packet === "signed")
                )
              }
            />
          ) : null}

          {progress ? (
            <Grid gutter="lg">
              <Grid.Col span={{ base: 12, md: 4 }}>
                <Stack gap="lg">
                  {progress.screening_verdict === "human_review" ? (
                    <Card withBorder p="lg">
                      <Stack gap="sm">
                        <Title order={4}>{t("compliance-entity-review-title")}</Title>
                        {progress.screening_notes ? (
                          <Text size="sm">{progress.screening_notes}</Text>
                        ) : null}
                        {openScreeningRequests.length > 0 ? (
                          <Text size="sm" c="orange">
                            {t("compliance-review-request-pending", {
                              count: openScreeningRequests.length,
                            })}
                          </Text>
                        ) : null}
                        <Button loading={approving} onClick={() => void handleApproveScreening()}>
                          {t("compliance-screening-approve")}
                        </Button>
                        <Button
                          variant="light"
                          disabled={approving}
                          onClick={() => openReview("comment")}
                        >
                          {t("compliance-review-approve-with-comment")}
                        </Button>
                        <Button
                          variant="default"
                          disabled={approving || !entity.email}
                          onClick={() => openReview("request")}
                        >
                          {t("compliance-review-request-info")}
                        </Button>
                      </Stack>
                    </Card>
                  ) : null}

                  {screeningReviews.length > 0 ? (
                    <ScreeningReviewsCard
                      reviews={screeningReviews}
                      requests={progress.screening_requests || []}
                    />
                  ) : null}

                  <Card withBorder p="lg">
                    <Stack gap="sm">
                      <Title order={4}>{t("compliance-entity-progress-title")}</Title>
                      {progress.steps.map((step) => (
                        <Group key={step.id} justify="space-between">
                          <Text size="sm">{t(`compliance-step-${step.id}`)}</Text>
                          <Group gap="xs">
                            {step.id === "pep" &&
                            step.state === "skipped" &&
                            !progress.signature.status ? (
                              <Button size="compact-xs" variant="light" onClick={openPpe}>
                                {t("compliance-ppe-start")}
                              </Button>
                            ) : null}
                            <Badge variant="light" color={stepBadgeColor(step.state)}>
                              {t(`compliance-step-${step.state}`)}
                            </Badge>
                          </Group>
                        </Group>
                      ))}
                      <Text size="sm">
                        {t("compliance-documents-progress", {
                          filled: progress.documents.filled,
                          required: progress.documents.required,
                        })}
                      </Text>
                      <Text size="sm">
                        {t("compliance-list-hits", { hits: progress.screening_hit_count })}
                      </Text>
                      {progress.ppe_status === "succeeded" ? (
                        <Text size="sm">
                          {t("compliance-ppe-hits", { hits: progress.ppe_hit_count })}
                        </Text>
                      ) : null}
                      <Text size="sm">
                        {progress.signature.status === "signed"
                          ? t("compliance-signature-signed")
                          : progress.signature.status === "waiting"
                            ? t("compliance-signature-waiting")
                            : t("compliance-signature-none")}
                      </Text>
                    </Stack>
                  </Card>

                  <Card withBorder p="lg">
                    <Stack gap="sm">
                      <Title order={4}>{t("compliance-entity-risk-title")}</Title>
                      <NativeSelect
                        label={t("compliance-matrix-profile")}
                        value={entity.matrix_profile?.id || ""}
                        disabled={changingProfile || closed}
                        onChange={(e) => {
                          const val = e.currentTarget.value;
                          void handleProfileChange(val);
                        }}
                        data={profileOptions}
                      />
                      {progress.matrix ? (
                        <Group gap="xs">
                          <Text size="sm">
                            {t("compliance-matrix-score", { score: progress.matrix.total })}
                          </Text>
                          <Badge variant="light" color={riskBadgeColor(progress.matrix.color)}>
                            {t(`compliance-risk-${progress.matrix.color}`, {
                              defaultValue: progress.matrix.color,
                            })}
                          </Badge>
                        </Group>
                      ) : null}
                      {progress.recommended_action ? (
                        <Text size="sm">
                          {t("compliance-recommended-action")}:{" "}
                          {t(`compliance-action-${progress.recommended_action}`, {
                            defaultValue: progress.recommended_action,
                          })}
                        </Text>
                      ) : null}
                      {progress.reasons.length > 0 ? (
                        <Stack gap={4}>
                          <Text size="sm" fw={500}>{t("compliance-reasons")}</Text>
                          {progress.reasons.map((reason) => (
                            <Text key={reason} size="sm" c="dimmed">
                              {t(`compliance-reason-${reason}`, { defaultValue: reason })}
                            </Text>
                          ))}
                        </Stack>
                      ) : null}
                    </Stack>
                  </Card>
                </Stack>
              </Grid.Col>

              <Grid.Col span={{ base: 12, md: 8 }}>
                <Stack gap="lg">
                  {searches.length > 0 ? (
                    <Card withBorder p="lg">
                      <Stack gap="sm">
                        <Title order={4}>{t("compliance-screening-audit")}</Title>
                        {progress.screened_at ? (
                          <Text size="xs" c="dimmed">
                            {t("compliance-screening-audit-when", {
                              when: new Date(progress.screened_at).toLocaleString(i18n.language, {
                                dateStyle: "medium",
                                timeStyle: "short",
                              }),
                            })}
                          </Text>
                        ) : null}
                        <Table.ScrollContainer minWidth={520}>
                          <Table withTableBorder striped>
                            <Table.Thead>
                              <Table.Tr>
                                <Table.Th>{t("compliance-screening-audit-subject")}</Table.Th>
                                <Table.Th>{t("compliance-screening-audit-where")}</Table.Th>
                                <Table.Th>{t("compliance-screening-audit-result")}</Table.Th>
                              </Table.Tr>
                            </Table.Thead>
                            <Table.Tbody>
                              {screeningGroups.map((group) => (
                                <Table.Tr key={group.key}>
                                  <Table.Td>
                                    <ScreeningSubjectCell group={group} />
                                  </Table.Td>
                                  <Table.Td>
                                    <ScreeningListsCell group={group} />
                                  </Table.Td>
                                  <Table.Td>
                                    <Text size="sm" c={group.hits > 0 ? "red" : undefined}>
                                      {group.hits === 0
                                        ? t("compliance-screening-no-hits")
                                        : t("compliance-screening-hits", { count: group.hits })}
                                    </Text>
                                  </Table.Td>
                                </Table.Tr>
                              ))}
                            </Table.Tbody>
                          </Table>
                        </Table.ScrollContainer>
                      </Stack>
                    </Card>
                  ) : null}

                  <Card withBorder p="lg">
                    <Stack gap="xs">
                      <Title order={4}>{t("compliance-files-title")}</Title>
                      {progress.files.packet ? (
                        <Button
                          variant="light"
                          justify="space-between"
                          rightSection={<IconDownload size={14} />}
                          loading={downloadingKey === "packet"}
                          onClick={() =>
                            void handleDownload("packet", () =>
                              downloadPldEntityPacket(
                                entityId,
                                progress.files.packet === "signed"
                              )
                            )
                          }
                        >
                          {t(`compliance-files-packet-${progress.files.packet}`)}
                        </Button>
                      ) : null}
                      {progress.files.documents.length === 0 ? (
                        <Text size="sm" c="dimmed">{t("compliance-files-empty")}</Text>
                      ) : (
                        progress.files.documents.map((doc) => (
                          <Button
                            key={doc.id}
                            variant="subtle"
                            justify="space-between"
                            rightSection={<IconDownload size={14} />}
                            loading={downloadingKey === doc.id}
                            onClick={() =>
                              void handleDownload(doc.id, () =>
                                downloadPldEntityDocument(
                                  entityId,
                                  doc.id,
                                  doc.original_filename || doc.document_kind
                                )
                              )
                            }
                          >
                            <Text size="sm" truncate>
                              {doc.original_filename || doc.document_kind}
                            </Text>
                          </Button>
                        ))
                      )}
                      <Group>
                        <Button
                          variant="light"
                          leftSection={<IconDownload size={16} />}
                          loading={downloadingKey === "bundle"}
                          onClick={() =>
                            void handleDownload("bundle", () =>
                              downloadPldEntityBundle(entityId, `${name}.zip`)
                            )
                          }
                        >
                          {t("compliance-files-bundle")}
                        </Button>
                      </Group>
                    </Stack>
                  </Card>

                  {runs.length > 1 ? (
                    <Card withBorder p="lg">
                      <Stack gap="xs">
                        <Title order={4}>{t("compliance-history-title")}</Title>
                        {runs.map((run, index) => (
                          <Card key={run.id} withBorder p="sm">
                            <Group justify="space-between" wrap="nowrap" align="flex-start">
                              <Stack gap={2}>
                                <Group gap="xs">
                                  <Text size="sm" fw={500}>
                                    {t("compliance-history-version", { version: run.version })}
                                  </Text>
                                  {index === 0 ? (
                                    <Badge size="xs" variant="light" color="violet">
                                      {t("compliance-history-current")}
                                    </Badge>
                                  ) : null}
                                </Group>
                                <Text size="xs" c="dimmed">
                                  {run.completed_at
                                    ? t("compliance-history-completed", {
                                        date: formatDate(run.completed_at),
                                      })
                                    : t("compliance-history-started", {
                                        date: formatDate(run.created_at),
                                      })}
                                </Text>
                                <Text size="xs" c="dimmed">
                                  {t(`compliance-status-${run.status}`, {
                                    defaultValue: run.status,
                                  })}
                                </Text>
                              </Stack>
                              {run.semaphore ? (
                                <Badge variant="light" color={riskBadgeColor(run.semaphore)}>
                                  {t(`compliance-risk-${run.semaphore}`, {
                                    defaultValue: run.semaphore,
                                  })}
                                </Badge>
                              ) : null}
                            </Group>
                            {index > 0 ? (
                              <Group gap="xs" mt="xs">
                                {run.files.packet ? (
                                  <Button
                                    size="xs"
                                    variant="subtle"
                                    leftSection={<IconDownload size={14} />}
                                    loading={downloadingKey === `packet-${run.id}`}
                                    onClick={() =>
                                      void handleDownload(`packet-${run.id}`, () =>
                                        downloadPldRunPacket(entityId, run)
                                      )
                                    }
                                  >
                                    {t(`compliance-files-packet-${run.files.packet}`)}
                                  </Button>
                                ) : null}
                                <Button
                                  size="xs"
                                  variant="subtle"
                                  leftSection={<IconDownload size={14} />}
                                  loading={downloadingKey === `bundle-${run.id}`}
                                  onClick={() =>
                                    void handleDownload(`bundle-${run.id}`, () =>
                                      downloadPldRunBundle(
                                        entityId,
                                        run,
                                        `${name}-v${run.version}.zip`
                                      )
                                    )
                                  }
                                >
                                  {t("compliance-files-bundle")}
                                </Button>
                              </Group>
                            ) : null}
                          </Card>
                        ))}
                      </Stack>
                    </Card>
                  ) : null}
                </Stack>
              </Grid.Col>
            </Grid>
          ) : null}

          {entity.relationship ? (
            <>
              <PldOperationsCard entityId={entityId} mode="org" />
              <PldThresholdsCard entityId={entityId} />
            </>
          ) : null}
        </Stack>
      </Box>

      <Modal
        opened={newRunOpened}
        onClose={closeNewRun}
        title={t("compliance-new-run")}
        centered
      >
        <Stack gap="md">
          <Text size="sm">
            {entity.relationship
              ? t("compliance-new-run-hint-counterparty")
              : t("compliance-new-run-hint-self")}
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={closeNewRun} disabled={startingRun}>
              {t("cancel")}
            </Button>
            <Button loading={startingRun} onClick={() => void handleStartRun()}>
              {t("compliance-new-run")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      <Modal
        opened={deleteOpened}
        onClose={closeDelete}
        title={t("compliance-delete-counterparty-title")}
        centered
      >
        <Stack gap="md">
          <Text size="sm">
            {t("compliance-delete-counterparty-description", { name })}
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={closeDelete}>
              {t("cancel")}
            </Button>
            <Button color="red" onClick={() => void handleDelete()}>
              {t("delete")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      <Modal
        opened={reviewMode !== null}
        onClose={() => setReviewMode(null)}
        title={
          reviewMode === "request"
            ? t("compliance-review-request-info")
            : t("compliance-review-approve-with-comment")
        }
        centered
      >
        <Stack gap="md">
          <Text size="sm">
            {reviewMode === "request"
              ? t("compliance-review-request-description", { email: entity.email })
              : t("compliance-review-comment-description")}
          </Text>
          <Textarea
            autosize
            minRows={4}
            maxLength={REVIEW_MESSAGE_LIMIT}
            value={reviewText}
            onChange={(e) => setReviewText(e.currentTarget.value)}
            placeholder={
              reviewMode === "request"
                ? t("compliance-review-request-placeholder")
                : t("compliance-review-comment-placeholder")
            }
            description={t("compliance-review-characters", {
              count: reviewText.length,
              limit: REVIEW_MESSAGE_LIMIT,
            })}
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setReviewMode(null)}>
              {t("cancel")}
            </Button>
            <Button
              loading={approving}
              disabled={!reviewTextReady}
              onClick={() =>
                void (reviewMode === "request"
                  ? handleRequestInfo()
                  : handleApproveScreening(reviewText.trim()))
              }
            >
              {reviewMode === "request"
                ? t("compliance-review-request-send")
                : t("compliance-screening-approve")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      <Modal
        opened={ppeOpened}
        onClose={closePpe}
        title={t("compliance-ppe-start-title")}
        centered
      >
        <Stack gap="md">
          <Text size="sm">{t("compliance-ppe-start-description")}</Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={closePpe}>
              {t("cancel")}
            </Button>
            <Button loading={startingPpe} onClick={() => void handleStartPpe()}>
              {t("compliance-ppe-start")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </AppPage>
  );
}
