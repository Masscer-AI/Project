import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import { Button, FileButton, Group, NativeSelect, Stack, Text, TextInput } from "@mantine/core";
import {
  confirmPldBankMovement,
  createPldAct,
  downloadPldThresholdReport,
  getPldThresholds,
  savePldMonthlyProfile,
  savePldThresholdReview,
  TPldFinding,
  TPldThresholds,
  uploadPldActEvidence,
  uploadPldBankCsv,
} from "../../modules/apiCalls";
import { PldThresholdCatalog } from "./PldThresholdCatalog";

function money(value: string | null) {
  if (!value) return null;
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  return amount.toLocaleString("es-MX", { style: "currency", currency: "MXN" });
}

export function PldThresholdsCard({ entityId }: { entityId: string }) {
  const { t } = useTranslation();
  const [data, setData] = useState<TPldThresholds | null>(null);
  const [activity, setActivity] = useState("VIII");
  const [legalDate, setLegalDate] = useState("");
  const [base, setBase] = useState("");
  const [vat, setVat] = useState("");
  const [instrument, setInstrument] = useState("spei");
  const [declared, setDeclared] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  const load = async () => {
    const next = await getPldThresholds(entityId);
    setData(next);
    return next;
  };

  useEffect(() => {
    void load().catch(() => toast.error(t("compliance-thresholds-error")));
  }, [entityId]);

  const run = async (work: () => Promise<TPldThresholds>) => {
    setBusy(true);
    try {
      setData(await work());
    } catch {
      toast.error(t("compliance-thresholds-error"));
    } finally {
      setBusy(false);
    }
  };

  const findingText = (finding: TPldFinding) =>
    t(`compliance-thresholds-${finding.code}-${finding.state}`, {
      amount: money(finding.amount) || t("compliance-thresholds-omitted"),
      limit: money(finding.limit) || t("compliance-thresholds-omitted"),
    });

  return (
    <Stack gap="sm">
      <Text fw={600}>{t("compliance-thresholds-title")}</Text>
      <Text size="sm">{t("compliance-thresholds-provisional")}</Text>
      {data ? <PldThresholdCatalog data={data} /> : null}
      {data ? (
        <Text size="sm">
          {t(`compliance-thresholds-owner-${data.beneficial_owner.status}`)}
        </Text>
      ) : null}
      {data ? <Text size="sm">{t(`compliance-thresholds-profile-${data.profile.status}`)}</Text> : null}
      <Group align="flex-end">
        <TextInput
          label={t("compliance-thresholds-declared")}
          value={declared}
          onChange={(event) => setDeclared(event.currentTarget.value)}
        />
        <Button
          variant="default"
          loading={busy}
          onClick={() => void run(() => savePldMonthlyProfile(entityId, declared))}
        >
          {t("compliance-thresholds-save-profile")}
        </Button>
      </Group>
      <Group align="flex-end">
        <NativeSelect
          label={t("compliance-thresholds-activity")}
          value={activity}
          onChange={(event) => setActivity(event.currentTarget.value)}
          data={(data?.activities || []).map((item) => ({
            value: item.code,
            label: `${item.code} · ${t(`compliance-thresholds-activity-${item.code}`)}`,
          }))}
        />
        <TextInput
          label={t("compliance-thresholds-date")}
          type="date"
          value={legalDate}
          onChange={(event) => setLegalDate(event.currentTarget.value)}
        />
        <TextInput
          label={t("compliance-thresholds-base")}
          value={base}
          onChange={(event) => setBase(event.currentTarget.value)}
        />
        <TextInput
          label={t("compliance-thresholds-vat")}
          value={vat}
          onChange={(event) => setVat(event.currentTarget.value)}
        />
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
      {(data?.acts || []).map((act) => (
        <Stack key={act.id} gap={4}>
          <Text size="sm" fw={600}>
            {t(`compliance-thresholds-activity-${act.activity}`)} · {act.legal_date}
          </Text>
          {act.findings.map((finding) => (
            <Text key={finding.code} size="sm">
              {findingText(finding)}
            </Text>
          ))}
          <Group>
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
      ))}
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
      <Text size="sm" c="dimmed">
        {t("compliance-thresholds-statement-hint")}
      </Text>
      {(data?.movements || []).map((movement) => (
        <Group key={movement.id}>
          <Text size="sm">
            {movement.booked_on} · {movement.amount} {movement.currency} ·{" "}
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
  );
}
