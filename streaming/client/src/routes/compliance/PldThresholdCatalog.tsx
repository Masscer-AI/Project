import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, Group, ScrollArea, Table, Text } from "@mantine/core";
import { IconDownload, IconTable } from "@tabler/icons-react";
import { TPldCatalogLine, TPldThresholds } from "../../modules/apiCalls";

function money(value: string | null) {
  if (!value) return "";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  return amount.toLocaleString("es-MX", { style: "currency", currency: "MXN" });
}

function csvCell(value: string) {
  return `"${value.replace(/"/g, '""')}"`;
}

export function PldThresholdCatalog({ data }: { data: TPldThresholds }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);

  const rule = (line: TPldCatalogLine | null) => {
    if (!line) return t("compliance-catalog-not-applicable");
    if (line.operator === "always") return t("compliance-catalog-always");
    if (line.operator === "condition") return t("compliance-catalog-review");
    const sign = line.operator === ">" ? ">" : "≥";
    return `${sign} ${line.umas?.toLocaleString("es-MX")} UMA`;
  };

  const umas = (line: TPldCatalogLine | null) =>
    line && line.umas != null ? `${line.operator === ">" ? ">" : "≥"} ${line.umas}` : rule(line);

  const download = () => {
    const header = [
      t("compliance-catalog-fraction"),
      t("compliance-catalog-activity"),
      t("compliance-catalog-identify-uma"),
      t("compliance-catalog-identify-mxn"),
      t("compliance-catalog-notice-uma"),
      t("compliance-catalog-notice-mxn"),
      t("compliance-catalog-cash-uma"),
      t("compliance-catalog-cash-mxn"),
      t("compliance-catalog-accumulates"),
      t("compliance-catalog-note"),
    ];
    const rows = data.activities.map((row) => [
      row.code,
      row.label,
      umas(row.identify),
      row.identify.mxn || "",
      umas(row.notice),
      row.notice.mxn || "",
      umas(row.art32),
      row.art32?.mxn || "",
      row.accumulate ? t("compliance-catalog-yes") : t("compliance-catalog-no"),
      row.note,
    ]);
    const footer = [
      [t("compliance-catalog-uma", { uma: data.catalog.uma || "" })],
      [
        t("compliance-catalog-version", {
          version: data.catalog.version,
          cutoff: data.catalog.cutoff,
        }),
      ],
    ];
    const body = [header, ...rows, [], ...footer]
      .map((cells) => cells.map((cell) => csvCell(String(cell))).join(","))
      .join("\r\n");
    const blob = new Blob(["\ufeff" + body], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `umbrales-pld-${data.catalog.version}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <>
      <Group gap="xs">
        <Button
          variant="default"
          size="xs"
          leftSection={<IconTable size={14} />}
          onClick={() => setOpen((value) => !value)}
        >
          {open ? t("compliance-catalog-hide") : t("compliance-catalog-show")}
        </Button>
        <Button
          variant="default"
          size="xs"
          leftSection={<IconDownload size={14} />}
          onClick={download}
        >
          {t("compliance-catalog-download")}
        </Button>
      </Group>
      {open ? (
        <>
          <Text size="xs" c="dimmed">
            {t("compliance-catalog-uma", { uma: money(data.catalog.uma) })}{" "}
            {t("compliance-catalog-version", {
              version: data.catalog.version,
              cutoff: data.catalog.cutoff,
            })}
          </Text>
          <ScrollArea>
            <Table striped withTableBorder fz="xs" miw={900}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("compliance-catalog-fraction")}</Table.Th>
                  <Table.Th>{t("compliance-catalog-activity")}</Table.Th>
                  <Table.Th>{t("compliance-catalog-identify")}</Table.Th>
                  <Table.Th>{t("compliance-catalog-notice")}</Table.Th>
                  <Table.Th>{t("compliance-catalog-cash")}</Table.Th>
                  <Table.Th>{t("compliance-catalog-accumulates")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {data.activities.map((row) => (
                  <Table.Tr key={row.code}>
                    <Table.Td>{row.code}</Table.Td>
                    <Table.Td>
                      <Text size="xs">{row.label}</Text>
                      {row.note ? (
                        <Text size="xs" c="dimmed">
                          {row.note}
                        </Text>
                      ) : null}
                    </Table.Td>
                    {[row.identify, row.notice, row.art32].map((line, index) => (
                      <Table.Td key={index}>
                        <Text size="xs">{rule(line)}</Text>
                        {line?.mxn ? (
                          <Text size="xs" c="dimmed">
                            {money(line.mxn)}
                          </Text>
                        ) : null}
                      </Table.Td>
                    ))}
                    <Table.Td>
                      {row.accumulate ? t("compliance-catalog-yes") : t("compliance-catalog-no")}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </ScrollArea>
        </>
      ) : null}
    </>
  );
}
