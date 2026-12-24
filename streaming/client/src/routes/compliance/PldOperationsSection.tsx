import { Fragment, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Collapse,
  FileButton,
  Group,
  Modal,
  NativeSelect,
  Paper,
  ScrollArea,
  Stack,
  Switch,
  Table,
  Text,
  Textarea,
  TextInput,
  Title,
} from "@mantine/core";
import { IconFileUpload } from "@tabler/icons-react";
import {
  confirmPldBankMovement,
  createPldAct,
  downloadPldThresholdReport,
  getPldOperations,
  getPldThresholds,
  savePldMonthlyProfile,
  savePldRfc,
  savePldThresholdReview,
  TPldFinding,
  TPldOperations,
  TPldRfcChangeCheck,
  TPldThresholds,
  TPldVoucher,
  updatePldOperations,
  uploadPldActEvidence,
  uploadPldBankCsv,
  uploadPldCfdiBatch,
} from "../../modules/apiCalls";
import { PldThresholdCatalog } from "./PldThresholdCatalog";

const SAT_PORTAL = "https://portalcfdi.facturaelectronica.sat.gob.mx/";

type TBatchCounts = {
  files: number;
  accepted: number;
  duplicate: number;
  conflict: number;
  rejected: number;
  outOfScope: number;
  failed: number;
};

const EMPTY_COUNTS: TBatchCounts = {
  files: 0,
  accepted: 0,
  duplicate: 0,
  conflict: 0,
  rejected: 0,
  outOfScope: 0,
  failed: 0,
};

function money(value: string | null | undefined, currency = "MXN") {
  if (value == null || value === "") return "";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  if (currency && currency !== "MXN") {
    return `${amount.toLocaleString("es-MX", { minimumFractionDigits: 2 })} ${currency}`;
  }
  return amount.toLocaleString("es-MX", { style: "currency", currency: "MXN" });
}

function day(value: string | null) {
  if (!value) return "";
  return new Date(value).toLocaleDateString("es-MX");
}

async function waitForBatch(entityId: string) {
  let latest: TPldOperations | null = null;
  for (let attempt = 0; attempt < 30; attempt += 1) {
    latest = await getPldOperations(entityId);
    const status = latest?.batch?.status;
    if (status !== "received" && status !== "processing") return latest;
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  return latest;
}

function StepTitle({ number, title }: { number: number; title: string }) {
  return (
    <Group gap="xs">
      <Badge circle size="lg" variant="light" color="violet">
        {number}
      </Badge>
      <Text fw={600}>{title}</Text>
    </Group>
  );
}

type TRfcField = "rfc" | "organization_rfc";

function RfcField({
  label,
  description,
  value,
  busy,
  onSave,
}: {
  label: string;
  description?: string;
  value: string;
  busy: boolean;
  onSave: (rfc: string) => Promise<boolean>;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");

  useEffect(() => {
    setEditing(false);
  }, [value]);

  if (value && !editing) {
    return (
      <Group gap="xs">
        <Text size="sm">
          {label}: <b>{value}</b>
        </Text>
        <Button
          size="compact-xs"
          variant="subtle"
          onClick={() => {
            setDraft(value);
            setEditing(true);
          }}
        >
          {t("compliance-ops-rfc-change")}
        </Button>
      </Group>
    );
  }
  return (
    <Group align="flex-end">
      <TextInput
        label={label}
        description={description}
        value={draft}
        onChange={(event) => setDraft(event.currentTarget.value)}
      />
      <Button
        variant="default"
        loading={busy}
        onClick={() =>
          void onSave(draft.trim().toUpperCase()).then((saved) => {
            if (saved) setEditing(false);
          })
        }
      >
        {t("compliance-operations-rfc-save")}
      </Button>
      {editing ? (
        <Button variant="subtle" onClick={() => setEditing(false)}>
          {t("compliance-ops-cancel")}
        </Button>
      ) : null}
    </Group>
  );
}

export function PldOperationsSection({ entityId }: { entityId: string }) {
  const { t } = useTranslation();
  const [operations, setOperations] = useState<TPldOperations | null>(null);
  const [thresholds, setThresholds] = useState<TPldThresholds | null>(null);
  const [activity, setActivity] = useState("");
  const [rfcChange, setRfcChange] = useState<{
    field: TRfcField;
    value: string;
    check: TPldRfcChangeCheck;
  } | null>(null);
  const [rfcReason, setRfcReason] = useState("");
  const [counts, setCounts] = useState<TBatchCounts | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);
  const [legalDate, setLegalDate] = useState("");
  const [base, setBase] = useState("");
  const [vat, setVat] = useState("");
  const [instrument, setInstrument] = useState("spei");
  const [declared, setDeclared] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});

  const loadThresholds = async () => {
    const next = await getPldThresholds(entityId);
    setThresholds(next);
    setActivity((current) => current || next.suggested_activity || "");
    return next;
  };

  const loadAll = async () => {
    const [ops] = await Promise.all([getPldOperations(entityId), loadThresholds()]);
    setOperations(ops);
  };

  useEffect(() => {
    void loadAll().catch(() => toast.error(t("compliance-operations-error")));
  }, [entityId]);

  const run = async (work: () => Promise<TPldThresholds>) => {
    setBusy(true);
    try {
      setThresholds(await work());
    } catch {
      toast.error(t("compliance-thresholds-error"));
    } finally {
      setBusy(false);
    }
  };

  const saveSettings = async (patch: { operations_requested?: boolean }) => {
    setBusy(true);
    try {
      await updatePldOperations(entityId, patch);
      setOperations(await getPldOperations(entityId));
    } catch {
      toast.error(t("compliance-operations-error"));
    } finally {
      setBusy(false);
    }
  };

  const saveRfc = async (field: TRfcField, value: string, confirmed = false) => {
    setBusy(true);
    try {
      const check = await savePldRfc(entityId, {
        [field]: value,
        rfc_change_confirmed: confirmed,
        rfc_change_reason: rfcReason,
      });
      if (check) {
        setRfcChange({ field, value, check });
        return false;
      }
      setRfcChange(null);
      setRfcReason("");
      setCounts(null);
      await loadAll();
      toast.success(t("compliance-operations-rfc-saved"));
      return true;
    } catch {
      toast.error(t("compliance-ops-rfc-error"));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const upload = async (files: File[]) => {
    const picked = files.filter((file) => /\.(xml|zip)$/i.test(file.name));
    if (!picked.length) {
      toast.error(t("compliance-ops-upload-type"));
      return;
    }
    setUploading(true);
    const total = { ...EMPTY_COUNTS };
    try {
      for (const file of picked) {
        await uploadPldCfdiBatch(entityId, file);
        const next = await waitForBatch(entityId);
        total.files += 1;
        const batch = next?.batch;
        if (!batch || batch.status === "failed") {
          total.failed += 1;
          continue;
        }
        total.accepted += batch.accepted_count;
        total.duplicate += batch.duplicate_count;
        total.conflict += batch.conflict_count;
        total.rejected += batch.rejected_count;
        total.outOfScope += batch.out_of_scope_count;
        setOperations(next);
      }
      setCounts(total);
      await loadThresholds();
    } catch {
      toast.error(t("compliance-operations-error"));
    } finally {
      setUploading(false);
    }
  };

  const findingText = (finding: TPldFinding) =>
    t(`compliance-thresholds-${finding.code}-${finding.state}`, {
      amount: money(finding.amount) || t("compliance-thresholds-omitted"),
      limit: money(finding.limit) || t("compliance-thresholds-omitted"),
    });

  const actsById = Object.fromEntries((thresholds?.acts || []).map((act) => [act.id, act]));

  const resultBadges = (voucher: TPldVoucher) => {
    const act = voucher.act_id ? actsById[voucher.act_id] : null;
    if (!act) return <Badge variant="light" color="gray">{t("compliance-ops-not-reviewed")}</Badge>;
    const state = (code: string) => act.findings.find((item) => item.code === code)?.state;
    const marks = [];
    if (["yes", "always"].includes(state("identify") || "")) marks.push(["identify", "blue"]);
    if (["yes", "always"].includes(state("individual_notice") || "")) marks.push(["notice", "red"]);
    if (state("accumulation") === "yes") marks.push(["accumulation", "orange"]);
    if (state("individual_notice") === "review") marks.push(["review", "yellow"]);
    if (state("cash") === "yes") marks.push(["cash", "red"]);
    if (!marks.length) marks.push(["clear", "teal"]);
    return (
      <Group gap={4}>
        {marks.map(([key, color]) => (
          <Badge key={key} variant="light" color={color}>
            {t(`compliance-ops-result-${key}`)}
          </Badge>
        ))}
      </Group>
    );
  };

  const vouchers = thresholds?.vouchers || [];
  const totals = operations?.totals || [];

  return (
    <Card withBorder p="lg">
      <Stack gap="lg">
        <Stack gap={4}>
          <Title order={4}>{t("compliance-ops-title")}</Title>
          <Text size="sm">{t("compliance-ops-intro")}</Text>
          <Text size="xs" c="dimmed">
            {t("compliance-thresholds-provisional")}
          </Text>
        </Stack>

        <Stack gap="xs">
          <StepTitle number={1} title={t("compliance-ops-step-rfc")} />
          <Text size="sm" c="dimmed">
            {t("compliance-ops-step-rfc-help")}
          </Text>
          {operations ? (
            <>
              <RfcField
                label={t("compliance-operations-org-rfc")}
                description={t("compliance-ops-org-rfc-help")}
                value={operations.organization_rfc}
                busy={busy}
                onSave={(value) => saveRfc("organization_rfc", value)}
              />
              <RfcField
                label={t("compliance-operations-counterparty-rfc")}
                value={operations.counterparty_rfc}
                busy={busy}
                onSave={(value) => saveRfc("rfc", value)}
              />
            </>
          ) : null}
        </Stack>

        <Modal
          opened={Boolean(rfcChange)}
          onClose={() => setRfcChange(null)}
          title={t("compliance-ops-rfc-confirm-title")}
        >
          {rfcChange ? (
            <Stack gap="sm">
              <Text size="sm">{t("compliance-ops-rfc-confirm-new", { rfc: rfcChange.value })}</Text>
              {rfcChange.field === "organization_rfc" ? (
                <Text size="sm">{t("compliance-ops-rfc-confirm-company")}</Text>
              ) : null}
              {rfcChange.check.vouchers ? (
                <Alert variant="light" color="red">
                  <Stack gap={2}>
                    <Text size="sm">
                      {t("compliance-ops-rfc-remove-vouchers", { count: rfcChange.check.vouchers })}
                    </Text>
                    {rfcChange.check.acts ? (
                      <Text size="sm">{t("compliance-ops-rfc-remove-acts", { count: rfcChange.check.acts })}</Text>
                    ) : null}
                    <Text size="sm">{t("compliance-ops-rfc-reupload")}</Text>
                  </Stack>
                </Alert>
              ) : null}
              {rfcChange.check.reason_required ? (
                <Textarea
                  label={t("compliance-ops-rfc-reason")}
                  description={t("compliance-ops-rfc-reason-help")}
                  autosize
                  minRows={2}
                  value={rfcReason}
                  onChange={(event) => setRfcReason(event.currentTarget.value)}
                />
              ) : null}
              <Group justify="flex-end">
                <Button variant="default" onClick={() => setRfcChange(null)}>
                  {t("compliance-ops-cancel")}
                </Button>
                <Button
                  color="red"
                  loading={busy}
                  disabled={rfcChange.check.reason_required && !rfcReason.trim()}
                  onClick={() => void saveRfc(rfcChange.field, rfcChange.value, true)}
                >
                  {t("compliance-ops-rfc-confirm-button")}
                </Button>
              </Group>
            </Stack>
          ) : null}
        </Modal>

        <Stack gap="xs">
          <StepTitle number={2} title={t("compliance-ops-step-upload")} />
          <Paper
            withBorder
            p="lg"
            radius="md"
            style={{
              borderStyle: "dashed",
              borderColor: dragging ? "var(--mantine-color-violet-5)" : undefined,
            }}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              void upload(Array.from(event.dataTransfer.files));
            }}
          >
            <Stack align="center" gap="xs">
              <IconFileUpload size={28} />
              <Text size="sm" ta="center">
                {t("compliance-ops-drop")}
              </Text>
              <FileButton multiple accept=".xml,.zip,application/xml,text/xml,application/zip" onChange={(files) => void upload(files || [])}>
                {(props) => (
                  <Button variant="light" color="violet" loading={uploading} {...props}>
                    {t("compliance-ops-pick")}
                  </Button>
                )}
              </FileButton>
            </Stack>
          </Paper>
          <Text size="xs" c="dimmed">
            {t("compliance-ops-sat-help")}{" "}
            <Anchor href={SAT_PORTAL} target="_blank" rel="noreferrer" size="xs">
              {t("compliance-ops-sat-link")}
            </Anchor>
          </Text>
          {uploading ? <Text size="sm">{t("compliance-operations-processing")}</Text> : null}
          {counts ? (
            <Alert variant="light" color={counts.accepted ? "teal" : "yellow"}>
              <Stack gap={2}>
                <Text size="sm" fw={600}>
                  {t("compliance-ops-read", { count: counts.files })}
                </Text>
                {counts.accepted ? <Text size="sm">{t("compliance-ops-saved", { count: counts.accepted })}</Text> : null}
                {counts.duplicate ? <Text size="sm">{t("compliance-ops-duplicate", { count: counts.duplicate })}</Text> : null}
                {counts.outOfScope ? <Text size="sm">{t("compliance-ops-out-of-scope", { count: counts.outOfScope })}</Text> : null}
                {counts.rejected ? <Text size="sm">{t("compliance-ops-rejected", { count: counts.rejected })}</Text> : null}
                {counts.conflict ? <Text size="sm">{t("compliance-ops-conflict", { count: counts.conflict })}</Text> : null}
                {counts.failed ? <Text size="sm">{t("compliance-ops-failed", { count: counts.failed })}</Text> : null}
                {operations?.coverage === "pending_rfc" ? (
                  <Text size="sm">{t("compliance-operations-pending-rfc")}</Text>
                ) : null}
              </Stack>
            </Alert>
          ) : null}
          <Switch
            label={t("compliance-ops-request-switch")}
            description={t("compliance-ops-request-help")}
            checked={Boolean(operations?.operations_requested)}
            disabled={busy || !operations}
            onChange={(event) => void saveSettings({ operations_requested: event.currentTarget.checked })}
          />
        </Stack>

        {totals.length ? (
          <ScrollArea>
            <Table withTableBorder fz="sm" miw={560}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th />
                  <Table.Th>{t("compliance-ops-col-gross")}</Table.Th>
                  <Table.Th>{t("compliance-ops-col-credit-notes")}</Table.Th>
                  <Table.Th>{t("compliance-ops-col-net")}</Table.Th>
                  <Table.Th>{t("compliance-ops-col-paid")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {totals.map((row) => (
                  <Fragment key={row.currency}>
                    <Table.Tr key={`${row.currency}-issued`}>
                      <Table.Td>{t("compliance-ops-issued", { currency: row.currency })}</Table.Td>
                      <Table.Td>{money(row.issued_gross, row.currency)}</Table.Td>
                      <Table.Td>{money(row.issued_adjustments, row.currency)}</Table.Td>
                      <Table.Td>{money(row.issued_net, row.currency)}</Table.Td>
                      <Table.Td>{money(row.collections, row.currency)}</Table.Td>
                    </Table.Tr>
                    <Table.Tr key={`${row.currency}-received`}>
                      <Table.Td>{t("compliance-ops-received", { currency: row.currency })}</Table.Td>
                      <Table.Td>{money(row.received_gross, row.currency)}</Table.Td>
                      <Table.Td>{money(row.received_adjustments, row.currency)}</Table.Td>
                      <Table.Td>{money(row.received_net, row.currency)}</Table.Td>
                      <Table.Td>{money(row.payments, row.currency)}</Table.Td>
                    </Table.Tr>
                  </Fragment>
                ))}
              </Table.Tbody>
            </Table>
          </ScrollArea>
        ) : null}

        <Stack gap="xs">
          <StepTitle number={3} title={t("compliance-ops-step-review")} />
          <NativeSelect
            label={t("compliance-ops-activity")}
            description={t("compliance-ops-activity-help")}
            value={activity}
            onChange={(event) => setActivity(event.currentTarget.value)}
            data={[
              { value: "", label: t("compliance-ops-activity-pick") },
              ...(thresholds?.activities || []).map((item) => ({
                value: item.code,
                label: `${item.code} · ${t(`compliance-thresholds-activity-${item.code}`)}`,
              })),
            ]}
          />
          {thresholds ? <PldThresholdCatalog data={thresholds} /> : null}
          {vouchers.length ? (
            <ScrollArea>
              <Table striped withTableBorder fz="sm" miw={760}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>{t("compliance-ops-col-date")}</Table.Th>
                    <Table.Th>{t("compliance-ops-col-direction")}</Table.Th>
                    <Table.Th>{t("compliance-ops-col-base")}</Table.Th>
                    <Table.Th>{t("compliance-ops-col-tax")}</Table.Th>
                    <Table.Th>{t("compliance-ops-col-payment")}</Table.Th>
                    <Table.Th>{t("compliance-ops-col-result")}</Table.Th>
                    <Table.Th />
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {vouchers.map((voucher) => (
                    <Table.Tr key={voucher.id}>
                      <Table.Td>
                        <Text size="sm">{day(voucher.issued_at)}</Text>
                        <Text size="xs" c="dimmed">
                          {voucher.uuid.slice(0, 8)}
                        </Text>
                      </Table.Td>
                      <Table.Td>{t(`compliance-ops-direction-${voucher.direction}`)}</Table.Td>
                      <Table.Td>{money(voucher.concept_base, voucher.currency)}</Table.Td>
                      <Table.Td>{money(voucher.transferred_tax, voucher.currency)}</Table.Td>
                      <Table.Td>{voucher.forma_pago
                          ? t(`compliance-ops-forma-${voucher.forma_pago}`, { defaultValue: voucher.forma_pago })
                          : ""}</Table.Td>
                      <Table.Td>{resultBadges(voucher)}</Table.Td>
                      <Table.Td>
                        {voucher.act_id ? null : (
                          <Button
                            size="xs"
                            variant="light"
                            color="violet"
                            disabled={!activity}
                            loading={busy}
                            onClick={() =>
                              void run(() =>
                                createPldAct(entityId, {
                                  activity,
                                  legal_date: "",
                                  voucher_id: voucher.id,
                                })
                              )
                            }
                          >
                            {t("compliance-ops-review-invoice")}
                          </Button>
                        )}
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </ScrollArea>
          ) : (
            <Text size="sm" c="dimmed">
              {t("compliance-ops-no-invoices")}
            </Text>
          )}
          {!activity && vouchers.length ? (
            <Text size="xs" c="dimmed">
              {t("compliance-ops-activity-needed")}
            </Text>
          ) : null}
          <Button variant="subtle" size="xs" w="fit-content" onClick={() => setManualOpen((value) => !value)}>
            {t("compliance-ops-manual-toggle")}
          </Button>
          <Collapse in={manualOpen}>
            <Group align="flex-end">
              <TextInput
                label={t("compliance-thresholds-date")}
                type="date"
                value={legalDate}
                onChange={(event) => setLegalDate(event.currentTarget.value)}
              />
              <TextInput label={t("compliance-thresholds-base")} value={base} onChange={(event) => setBase(event.currentTarget.value)} />
              <TextInput label={t("compliance-thresholds-vat")} value={vat} onChange={(event) => setVat(event.currentTarget.value)} />
              <NativeSelect
                label={t("compliance-thresholds-instrument")}
                value={instrument}
                onChange={(event) => setInstrument(event.currentTarget.value)}
                data={[
                  { value: "spei", label: t("compliance-thresholds-instrument-spei") },
                  { value: "cash", label: t("compliance-thresholds-instrument-cash") },
                  { value: "other", label: t("compliance-thresholds-instrument-other") },
                  { value: "unknown", label: t("compliance-thresholds-instrument-unknown") },
                ]}
              />
              <Button
                loading={busy}
                disabled={!activity}
                onClick={() =>
                  void run(() =>
                    createPldAct(entityId, {
                      activity,
                      legal_date: legalDate,
                      base_mxn: base,
                      vat_mxn: vat,
                      instrument,
                    })
                  )
                }
              >
                {t("compliance-thresholds-add-act")}
              </Button>
            </Group>
          </Collapse>
        </Stack>

        {thresholds?.acts.length ? (
          <Stack gap="sm">
            <Text fw={600}>{t("compliance-ops-acts-title")}</Text>
            {thresholds.acts.map((act) => (
              <Paper key={act.id} withBorder p="sm" radius="md">
                <Stack gap={4}>
                  <Text size="sm" fw={600}>
                    {act.activity} · {t(`compliance-thresholds-activity-${act.activity}`)} · {act.legal_date}
                    {act.base_mxn ? ` · ${money(act.base_mxn)}` : ""}
                  </Text>
                  {act.findings.map((finding) => (
                    <Text key={finding.code} size="sm">
                      {findingText(finding)}
                    </Text>
                  ))}
                  <Text size="xs" c="dimmed">
                    {t("compliance-ops-evidence-help")}
                  </Text>
                  <Group gap="xs">
                    {(["contract", "xml", "transfer"] as const).map((kind) => (
                      <FileButton
                        key={kind}
                        onChange={(file) => {
                          if (!file) return;
                          void run(() => uploadPldActEvidence(entityId, act.id, kind, file));
                        }}
                      >
                        {(props) => (
                          <Button size="xs" variant="default" loading={busy} {...props}>
                            {t(`compliance-thresholds-evidence-${kind}`)}
                            {act.evidence.some((item) => item.kind === kind)
                              ? ` · ${t("compliance-thresholds-evidence-stored")}`
                              : ""}
                          </Button>
                        )}
                      </FileButton>
                    ))}
                  </Group>
                  <Group align="flex-end">
                    <TextInput
                      label={t("compliance-thresholds-review")}
                      value={notes[act.id] || ""}
                      onChange={(event) => {
                        const value = event.currentTarget.value;
                        setNotes((prev) => ({ ...prev, [act.id]: value }));
                      }}
                    />
                    <Button
                      size="xs"
                      variant="subtle"
                      loading={busy}
                      onClick={() =>
                        void run(() =>
                          savePldThresholdReview(entityId, {
                            act_id: act.id,
                            finding_code: "identify",
                            note: notes[act.id] || "",
                          })
                        )
                      }
                    >
                      {t("compliance-thresholds-save-review")}
                    </Button>
                  </Group>
                </Stack>
              </Paper>
            ))}
          </Stack>
        ) : null}

        <Stack gap="xs">
          <Text fw={600}>{t("compliance-ops-more-title")}</Text>
          {thresholds ? (
            <>
              <Text size="sm">{t(`compliance-thresholds-owner-${thresholds.beneficial_owner.status}`)}</Text>
              <Text size="sm">{t(`compliance-thresholds-profile-${thresholds.profile.status}`)}</Text>
            </>
          ) : null}
          <Group align="flex-end">
            <TextInput
              label={t("compliance-thresholds-declared")}
              value={declared}
              onChange={(event) => setDeclared(event.currentTarget.value)}
            />
            <Button variant="default" loading={busy} onClick={() => void run(() => savePldMonthlyProfile(entityId, declared))}>
              {t("compliance-thresholds-save-profile")}
            </Button>
          </Group>
          <Group>
            <FileButton
              accept=".csv,.pdf,text/csv,application/pdf"
              onChange={(file) => {
                if (!file) return;
                void run(() => uploadPldBankCsv(entityId, file));
              }}
            >
              {(props) => (
                <Button variant="default" loading={busy} {...props}>
                  {t("compliance-thresholds-upload-bank")}
                </Button>
              )}
            </FileButton>
            <Button
              variant="default"
              loading={busy}
              onClick={() => {
                setBusy(true);
                void downloadPldThresholdReport(entityId)
                  .catch(() => toast.error(t("compliance-thresholds-error")))
                  .finally(() => setBusy(false));
              }}
            >
              {t("compliance-thresholds-report")}
            </Button>
          </Group>
          <Text size="xs" c="dimmed">
            {t("compliance-thresholds-statement-hint")}
          </Text>
          {(thresholds?.movements || []).map((movement) => (
            <Group key={movement.id}>
              <Text size="sm">
                {movement.booked_on} · {money(movement.amount, movement.currency)} ·{" "}
                {t(`compliance-thresholds-match-${movement.match_status}`)}
              </Text>
              {movement.match_status === "proposed" ? (
                <Button
                  size="xs"
                  variant="subtle"
                  loading={busy}
                  onClick={() => void run(() => confirmPldBankMovement(entityId, movement.id))}
                >
                  {t("compliance-thresholds-confirm")}
                </Button>
              ) : null}
            </Group>
          ))}
        </Stack>
      </Stack>
    </Card>
  );
}
