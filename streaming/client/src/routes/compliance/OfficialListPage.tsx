import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import {
  Box,
  Button,
  Group,
  Loader,
  Pagination,
  Stack,
  Table,
  Text,
  TextInput,
} from "@mantine/core";
import { IconArrowLeft, IconSearch } from "@tabler/icons-react";
import { AppPage } from "../../components/AppPage/AppPage";
import { getComplianceWatchlistRecords, TWatchlistRecordPage } from "../../modules/apiCalls";

const PAGE_SIZE = 50;
const SEARCH_DEBOUNCE_MS = 300;

function listLabel(t: (key: string, options?: { defaultValue: string }) => string, slug: string) {
  return t(`compliance-watchlist-${slug}`, { defaultValue: slug });
}

function columnLabel(
  t: (key: string, options?: { defaultValue: string }) => string,
  column: string,
  kind: TWatchlistRecordPage["column_kind"]
) {
  if (kind === "source") return column;
  return t(`compliance-watchlist-col-${column}`, { defaultValue: column });
}

function cellText(
  t: (key: string) => string,
  column: string,
  value: string,
  kind: TWatchlistRecordPage["column_kind"]
) {
  if (kind === "fields" && column === "type") {
    if (value === "individual") return t("compliance-watchlist-type-individual");
    if (value === "entity") return t("compliance-watchlist-type-entity");
  }
  return value;
}

export default function OfficialListPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { listSlug = "" } = useParams<{ listSlug: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const [pageData, setPageData] = useState<TWatchlistRecordPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [searchInput, setSearchInput] = useState(searchParams.get("q") || "");
  const [debouncedQuery, setDebouncedQuery] = useState(
    (searchParams.get("q") || "").trim()
  );
  const page = Math.max(1, parseInt(searchParams.get("page") || "1", 10) || 1);

  useEffect(() => {
    const handle = window.setTimeout(() => {
      setDebouncedQuery(searchInput.trim());
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(handle);
  }, [searchInput]);

  useEffect(() => {
    const next = new URLSearchParams(searchParams);
    if (debouncedQuery) next.set("q", debouncedQuery);
    else next.delete("q");
    const currentQ = (searchParams.get("q") || "").trim();
    if (currentQ !== debouncedQuery) next.set("page", "1");
    if (next.toString() !== searchParams.toString()) {
      setSearchParams(next, { replace: true });
    }
  }, [debouncedQuery, searchParams, setSearchParams]);

  const load = useCallback(async () => {
    if (!listSlug) return;
    setLoading(true);
    try {
      const data = await getComplianceWatchlistRecords(
        listSlug,
        page,
        PAGE_SIZE,
        debouncedQuery
      );
      setPageData(data ?? null);
    } catch {
      toast.error(t("compliance-watchlists-records-error"));
      setPageData(null);
    } finally {
      setLoading(false);
    }
  }, [listSlug, page, debouncedQuery, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const total = pageData?.total || 0;
  const columns = pageData?.columns || [];
  const records = pageData?.records || [];
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const kind = pageData?.column_kind || "fields";

  const setPage = (nextPage: number) => {
    const next = new URLSearchParams(searchParams);
    next.set("page", String(nextPage));
    setSearchParams(next);
  };

  return (
    <AppPage title={listLabel(t, listSlug)}>
      <Box w="100%" maw="80rem" mx="auto">
        <Stack gap="md">
          <Group>
            <Button
              variant="subtle"
              color="gray"
              leftSection={<IconArrowLeft size={16} />}
              onClick={() => navigate("/compliance?tab=watchlists")}
            >
              {t("compliance-watchlists-back")}
            </Button>
          </Group>
          {pageData ? (
            <Text size="xs" c="dimmed">
              {pageData.record_count.toLocaleString()} {t("org-list-records-label")}
              {pageData.date_generated
                ? ` · ${t("compliance-watchlists-updated", { date: pageData.date_generated })}`
                : ""}
            </Text>
          ) : null}
          <TextInput
            leftSection={<IconSearch size={16} />}
            placeholder={t("org-list-search-placeholder")}
            value={searchInput}
            onChange={(e) => {
              const value = e.currentTarget.value;
              setSearchInput(value);
            }}
          />
          {loading ? (
            <Group justify="center" py="xl">
              <Loader color="violet" />
            </Group>
          ) : records.length === 0 || columns.length === 0 ? (
            <Text c="dimmed">
              {debouncedQuery
                ? t("org-list-search-empty")
                : t("org-list-preview-empty")}
            </Text>
          ) : (
            <Stack gap="sm">
              <Text size="xs" c="dimmed">
                {t("org-list-preview-showing", {
                  shown: records.length,
                  total,
                })}
              </Text>
              <Table.ScrollContainer minWidth={480}>
                <Table
                  striped
                  highlightOnHover
                  withTableBorder
                  withColumnBorders
                  layout="auto"
                  style={{ width: "max-content", minWidth: "100%" }}
                >
                  <Table.Thead>
                    <Table.Tr>
                      {columns.map((column) => (
                        <Table.Th key={column} style={{ whiteSpace: "nowrap" }}>
                          {columnLabel(t, column, kind)}
                        </Table.Th>
                      ))}
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {records.map((row) => (
                      <Table.Tr key={row.id}>
                        {columns.map((column) => (
                          <Table.Td
                            key={column}
                            style={{
                              whiteSpace: "normal",
                              overflowWrap: "anywhere",
                            }}
                          >
                            {cellText(t, column, row.data[column] || "", kind)}
                          </Table.Td>
                        ))}
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
              {pageCount > 1 ? (
                <Group justify="center">
                  <Pagination total={pageCount} value={page} onChange={setPage} />
                </Group>
              ) : null}
            </Stack>
          )}
        </Stack>
      </Box>
    </AppPage>
  );
}
