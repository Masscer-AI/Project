import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import { Button, FileButton, Group, Stack, Switch, Text, TextInput } from "@mantine/core";
import {
  getPldOperations,
  listMyPldExpedients,
  skipMyPldOperations,
  TPldOperations,
  updatePldOperations,
  uploadMyPldCfdiBatch,
  uploadPldCfdiBatch,
} from "../../modules/apiCalls";

function money(currency: string, value: string) {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  if (currency === "MXN") {
    return amount.toLocaleString("es-MX", { style: "currency", currency: "MXN" });
  }
  return `${amount.toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${currency}`;
}

function coverageKey(coverage: string) {
  if (coverage === "pending_rfc") return "compliance-operations-pending-rfc";
  if (coverage === "partial") return "compliance-operations-partial";
  if (coverage === "ready") return "compliance-operations-ready";
  return "compliance-operations-not-analyzed";
}

async function waitForBatch(
  read: () => Promise<TPldOperations | null | undefined>
): Promise<TPldOperations | null> {
  let latest: TPldOperations | null = null;
  for (let attempt = 0; attempt < 20; attempt += 1) {
    const next = await read();
    if (!next) return latest;
    latest = next;
    const status = next.batch?.status;
    if (status !== "received" && status !== "processing") return next;
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  return latest;
}

export function PldOperationsCard({
  entityId,
  mode,
  operations,
  onChange,
}: {
  entityId: string;
  mode: "org" | "invitee";
  operations?: TPldOperations | null;
  onChange?: (next: TPldOperations) => void;
}) {
  const { t } = useTranslation();
  const [data, setData] = useState<TPldOperations | null>(operations || null);
  const [orgRfc, setOrgRfc] = useState("");
  const [counterpartyRfc, setCounterpartyRfc] = useState("");
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);

  const loadOrg = async () => {
    const next = await getPldOperations(entityId);
    setData(next);
    return next;
  };

  const loadInvitee = async () => {
    const listed = await listMyPldExpedients();
    const row = (listed.results || []).find((item) => item.id === entityId);
    const next = row?.operations || null;
    if (next) {
      setData(next);
      onChange?.(next);
    }
    return next;
  };

  useEffect(() => {
    if (mode === "invitee") {
      if (operations) setData(operations);
      return;
    }
    void loadOrg().catch(() => toast.error(t("compliance-operations-error")));
  }, [entityId, mode, operations]);

  const current = data;
  const busyStatus = current?.batch?.status;
  const processing = busyStatus === "received" || busyStatus === "processing";

  const saveSettings = async (patch: {
    operations_requested?: boolean;
    rfc?: string;
    organization_rfc?: string;
  }) => {
    setSaving(true);
    try {
      await updatePldOperations(entityId, patch);
      await loadOrg();
      if (patch.rfc || patch.organization_rfc) {
        toast.success(t("compliance-operations-rfc-saved"));
      }
    } catch {
      toast.error(t("compliance-operations-error"));
    } finally {
      setSaving(false);
    }
  };

  const onFile = async (file: File | null) => {
    if (!file) return;
    setUploading(true);
    try {
      if (mode === "org") {
        await uploadPldCfdiBatch(entityId, file);
        const next = await waitForBatch(loadOrg);
        if (next) setData(next);
      } else {
        await uploadMyPldCfdiBatch(entityId, file);
        const next = await waitForBatch(loadInvitee);
        if (next) setData(next);
      }
      toast.success(t("compliance-operations-uploaded"));
    } catch {
      toast.error(t("compliance-operations-error"));
    } finally {
      setUploading(false);
    }
  };

  return (
    <Stack gap="sm">
      <Text fw={600}>{t("compliance-operations-title")}</Text>
      <Text size="sm">{t("compliance-operations-hint")}</Text>
      {mode === "org" ? (
        <Switch
          label={t("compliance-operations-switch")}
          checked={Boolean(current?.operations_requested)}
          disabled={saving || !current}
          onChange={(event) => {
            const checked = event.currentTarget.checked;
            void saveSettings({ operations_requested: checked });
          }}
        />
      ) : null}
      {mode === "org" && current && !current.organization_rfc ? (
        <Group align="flex-end">
          <TextInput
            label={t("compliance-operations-org-rfc")}
            value={orgRfc}
            onChange={(event) => setOrgRfc(event.currentTarget.value)}
          />
          <Button
            variant="default"
            loading={saving}
            onClick={() => void saveSettings({ organization_rfc: orgRfc })}
          >
            {t("compliance-operations-rfc-save")}
          </Button>
        </Group>
      ) : null}
      {mode === "org" && current && !current.counterparty_rfc ? (
        <Group align="flex-end">
          <TextInput
            label={t("compliance-operations-counterparty-rfc")}
            value={counterpartyRfc}
            onChange={(event) => setCounterpartyRfc(event.currentTarget.value)}
          />
          <Button
            variant="default"
            loading={saving}
            onClick={() => void saveSettings({ rfc: counterpartyRfc })}
          >
            {t("compliance-operations-rfc-save")}
          </Button>
        </Group>
      ) : null}
      <Group>
        <FileButton onChange={(file) => void onFile(file)} accept=".xml,.zip,application/xml,application/zip">
          {(props) => (
            <Button variant="default" loading={uploading} {...props}>
              {t("compliance-operations-upload")}
            </Button>
          )}
        </FileButton>
        {mode === "invitee" ? (
          <Button
            variant="subtle"
            color="gray"
            loading={saving}
            onClick={async () => {
              setSaving(true);
              try {
                const row = await skipMyPldOperations(entityId);
                if (row.operations) {
                  setData(row.operations);
                  onChange?.(row.operations);
                }
              } catch {
                toast.error(t("compliance-operations-error"));
              } finally {
                setSaving(false);
              }
            }}
          >
            {t("compliance-operations-skip")}
          </Button>
        ) : null}
      </Group>
      {processing ? <Text size="sm">{t("compliance-operations-processing")}</Text> : null}
      {current?.batch?.status === "failed" ? (
        <Text size="sm">{t("compliance-operations-failed")}</Text>
      ) : null}
      {current && !processing && current.batch?.status !== "failed" ? (
        <Text size="sm" fw={500}>
          {t(coverageKey(current.coverage))}
        </Text>
      ) : null}
      {current?.batch ? (
        <Text size="sm" c="dimmed">
          {t("compliance-operations-counts", {
            accepted: current.batch.accepted_count,
            duplicate: current.batch.duplicate_count,
            conflict: current.batch.conflict_count,
            rejected: current.batch.rejected_count,
            outOfScope: current.batch.out_of_scope_count,
          })}
        </Text>
      ) : null}
      {(current?.totals || []).map((row) => (
        <Stack key={row.currency} gap={2}>
          <Text size="sm" fw={600}>
            {row.currency}
          </Text>
          <Text size="sm">
            {t("compliance-operations-issued")} · {t("compliance-operations-gross", { amount: money(row.currency, row.issued_gross) })}
            {" · "}
            {t("compliance-operations-adjustments", { amount: money(row.currency, row.issued_adjustments) })}
            {" · "}
            {t("compliance-operations-net", { amount: money(row.currency, row.issued_net) })}
          </Text>
          <Text size="sm">
            {t("compliance-operations-received")} · {t("compliance-operations-gross", { amount: money(row.currency, row.received_gross) })}
            {" · "}
            {t("compliance-operations-adjustments", { amount: money(row.currency, row.received_adjustments) })}
            {" · "}
            {t("compliance-operations-net", { amount: money(row.currency, row.received_net) })}
          </Text>
          <Text size="sm">
            {t("compliance-operations-collections", { amount: money(row.currency, row.collections) })}
          </Text>
          <Text size="sm">
            {t("compliance-operations-payments", { amount: money(row.currency, row.payments) })}
          </Text>
        </Stack>
      ))}
    </Stack>
  );
}
