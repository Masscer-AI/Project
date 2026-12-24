import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import { AppPage } from "../../components/AppPage/AppPage";
import {
  Badge,
  Box,
  Button,
  Card,
  Group,
  Loader,
  Modal,
  NativeSelect,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconAdjustments,
  IconDownload,
  IconListSearch,
  IconPlus,
  IconUsers,
} from "@tabler/icons-react";
import {
  createPldEntity,
  downloadPldOrganizationBundle,
  getPldMatrix,
  listPldEntities,
  startPldProcess,
  TPldEntity,
  TPldMatrix,
} from "../../modules/apiCalls";
import { RiskMatrixPanel } from "./RiskMatrixPanel";
import { WatchlistsPanel } from "./WatchlistsPanel";
import { CLOSED, entityDisplayName, riskBadgeColor } from "./entityDisplay";

const HIGH_RISK = new Set(["orange", "red"]);
const STAGES = [
  "data_collection",
  "document_collection",
  "cross_reference",
  "waiting_sign",
  "signed",
  "delivered",
  "action_required",
];

type ComplianceTab = "counterparties" | "matrix" | "watchlists";

function parseComplianceTab(raw: string | null): ComplianceTab {
  if (raw === "matrix") return "matrix";
  if (raw === "watchlists") return "watchlists";
  return "counterparties";
}

export default function ComplianceHubPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab = parseComplianceTab(searchParams.get("tab"));
  const [matrix, setMatrix] = useState<TPldMatrix | null>(null);
  const [matrixProfileId, setMatrixProfileId] = useState("");
  const [entities, setEntities] = useState<TPldEntity[]>([]);
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [starting, setStarting] = useState(false);
  const [addOpened, { open: openAdd, close: closeAdd }] = useDisclosure(false);
  const [personType, setPersonType] = useState("persona_moral");
  const [relationship, setRelationship] = useState("cliente");
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [ppeEnabled, setPpeEnabled] = useState(false);
  const [query, setQuery] = useState("");
  const [relFilter, setRelFilter] = useState("all");
  const [stageFilter, setStageFilter] = useState("all");
  const [riskFilter, setRiskFilter] = useState("all");

  const loadEntities = async () => {
    try {
      const data = await listPldEntities();
      setEntities(data.results || []);
    } catch {
      toast.error(t("compliance-entities-load-error"));
      setEntities([]);
    } finally {
      setLoading(false);
    }
  };

  const defaultProfileId = (data: TPldMatrix | null) =>
    data?.profiles.find((row) => row.is_default)?.id || "";

  const loadMatrix = async () => {
    try {
      const data = await getPldMatrix();
      setMatrix(data);
      setMatrixProfileId(defaultProfileId(data));
    } catch {
      toast.error(t("compliance-matrix-load-error"));
    }
  };

  useEffect(() => {
    void loadEntities();
    void loadMatrix();
  }, []);

  const setActiveTab = (value: string | null) => {
    if (!value) return;
    const next = new URLSearchParams(searchParams);
    if (value === "counterparties") {
      next.delete("tab");
    } else {
      next.set("tab", value);
    }
    setSearchParams(next, { replace: true });
  };

  const handleMatrixChange = (data: TPldMatrix) => {
    setMatrix(data);
    setMatrixProfileId(defaultProfileId(data));
    void loadEntities();
  };

  const resetAddForm = () => {
    setDisplayName("");
    setEmail("");
    setPersonType("persona_moral");
    setRelationship("cliente");
    setPpeEnabled(false);
    setMatrixProfileId(defaultProfileId(matrix));
  };

  const handleCreate = async () => {
    const name = displayName.trim();
    const inviteEmail = email.trim();
    if (!name) {
      toast.error(t("compliance-counterparty-name-required"));
      return;
    }
    if (!inviteEmail) {
      toast.error(t("compliance-counterparty-email-required"));
      return;
    }
    setSaving(true);
    try {
      await createPldEntity({
        person_type: personType,
        relationship,
        email: inviteEmail,
        ppe_screening_enabled: ppeEnabled,
        matrix_profile_id: matrixProfileId || null,
        metadata:
          personType === "persona_moral"
            ? { legal_name: name }
            : { name },
      });
      closeAdd();
      resetAddForm();
      toast.success(t("compliance-counterparty-created"));
      setLoading(true);
      await loadEntities();
    } catch {
      toast.error(t("compliance-counterparty-create-error"));
    } finally {
      setSaving(false);
    }
  };

  const handleStartProcess = async () => {
    setStarting(true);
    try {
      await startPldProcess();
      navigate("/pld/expediente");
    } catch {
      toast.error(t("compliance-start-process-error"));
    } finally {
      setStarting(false);
    }
  };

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

  const inviteLabel = (entity: TPldEntity) => {
    if (entity.invite?.status === "accepted") return t("compliance-invite-accepted");
    if (entity.invite?.status === "pending") return t("compliance-invite-pending");
    return t("compliance-invite-none");
  };

  const selfEntity = entities.find((entity) => entity.relationship == null);
  const counterparties = entities.filter((entity) => entity.relationship != null);
  const needle = query.trim().toLowerCase();
  const visible = counterparties.filter((entity) => {
    if (needle) {
      const blob = [
        entityDisplayName(entity),
        entity.email || "",
        entity.rfc || "",
      ]
        .join(" ")
        .toLowerCase();
      if (!blob.includes(needle)) return false;
    }
    if (relFilter !== "all" && entity.relationship !== relFilter) {
      return false;
    }
    if (stageFilter !== "all" && entity.expedient?.status !== stageFilter) return false;
    const semaphore = entity.expedient?.semaphore || "";
    if (riskFilter === "none" && semaphore) return false;
    if (riskFilter !== "all" && riskFilter !== "none" && semaphore !== riskFilter) {
      return false;
    }
    return true;
  });
  const openCount = counterparties.filter(
    (entity) => !CLOSED.has(entity.expedient?.status || "")
  ).length;
  const actionCount = counterparties.filter(
    (entity) => entity.expedient?.status === "action_required"
  ).length;
  const highRiskCount = counterparties.filter((entity) =>
    HIGH_RISK.has(entity.expedient?.semaphore || "")
  ).length;

  return (
    <AppPage title={t("compliance-hub-title")}>
        <Box w="100%" maw="80rem" mx="auto">
          <Text c="dimmed" mb="lg" size="sm">
            {t("compliance-hub-description")}
          </Text>

          <Tabs value={activeTab} onChange={setActiveTab}>
            <Tabs.List mb="md">
              <Tabs.Tab value="counterparties" leftSection={<IconUsers size={16} />}>
                {t("compliance-tab-counterparties")}
              </Tabs.Tab>
              <Tabs.Tab value="matrix" leftSection={<IconAdjustments size={16} />}>
                {t("compliance-tab-matrix")}
              </Tabs.Tab>
              <Tabs.Tab value="watchlists" leftSection={<IconListSearch size={16} />}>
                {t("compliance-tab-watchlists")}
              </Tabs.Tab>
            </Tabs.List>

            <Tabs.Panel value="matrix">
              <RiskMatrixPanel matrix={matrix} onChange={handleMatrixChange} />
            </Tabs.Panel>

            <Tabs.Panel value="watchlists">
              <WatchlistsPanel />
            </Tabs.Panel>

            <Tabs.Panel value="counterparties">
              <SimpleGrid cols={{ base: 2, sm: 4 }} mb="lg">
                <Card withBorder p="md">
                  <Text size="xl" fw={600}>{counterparties.length}</Text>
                  <Text size="sm" c="dimmed">{t("compliance-count-files")}</Text>
                </Card>
                <Card withBorder p="md">
                  <Text size="xl" fw={600}>{openCount}</Text>
                  <Text size="sm" c="dimmed">{t("compliance-count-open")}</Text>
                </Card>
                <Card withBorder p="md">
                  <Text size="xl" fw={600}>{actionCount}</Text>
                  <Text size="sm" c="dimmed">{t("compliance-count-action")}</Text>
                </Card>
                <Card withBorder p="md">
                  <Text size="xl" fw={600}>{highRiskCount}</Text>
                  <Text size="sm" c="dimmed">{t("compliance-count-high-risk")}</Text>
                </Card>
              </SimpleGrid>

              <Card withBorder p="lg" mb="lg">
                <Group justify="space-between" align="flex-start" wrap="wrap">
                  <Text size="sm" c="dimmed" style={{ flex: 1, minWidth: 0 }}>
                    {t("compliance-start-process-hint")}
                  </Text>
                  <Group gap="xs">
                    {selfEntity?.expedient ? (
                      <Button
                        variant="default"
                        onClick={() => navigate(`/compliance/entities/${selfEntity.id}`)}
                      >
                        {t("compliance-self-entity-open")}
                      </Button>
                    ) : null}
                    <Button
                      variant="default"
                      leftSection={<IconDownload size={16} />}
                      disabled={entities.length === 0}
                      loading={downloadingKey === "org-bundle"}
                      onClick={() =>
                        void handleDownload("org-bundle", downloadPldOrganizationBundle)
                      }
                    >
                      {t("compliance-org-bundle")}
                    </Button>
                    <Button
                      loading={starting}
                      onClick={() => void handleStartProcess()}
                    >
                      {t("compliance-start-process")}
                    </Button>
                  </Group>
                </Group>
              </Card>

              <Card withBorder p="lg">
                <Group justify="space-between" mb="md">
                  <Title order={4}>{t("compliance-counterparties")}</Title>
                  <Button
                    size="xs"
                    leftSection={<IconPlus size={14} />}
                    onClick={openAdd}
                  >
                    {t("compliance-add-counterparty")}
                  </Button>
                </Group>

                <Group mb="md" grow align="flex-end">
                  <TextInput
                    placeholder={t("compliance-search")}
                    value={query}
                    onChange={(e) => {
                      const val = e.currentTarget.value;
                      setQuery(val);
                    }}
                  />
                  <NativeSelect
                    aria-label={t("compliance-filter-relationship")}
                    value={relFilter}
                    onChange={(e) => {
                      const val = e.currentTarget.value;
                      setRelFilter(val);
                    }}
                    data={[
                      { value: "all", label: t("compliance-filter-all") },
                      { value: "cliente", label: t("compliance-rel-cliente") },
                      { value: "proveedor", label: t("compliance-rel-proveedor") },
                      { value: "ambos", label: t("compliance-rel-ambos") },
                    ]}
                  />
                  <NativeSelect
                    aria-label={t("compliance-filter-stage")}
                    value={stageFilter}
                    onChange={(e) => {
                      const val = e.currentTarget.value;
                      setStageFilter(val);
                    }}
                    data={[
                      { value: "all", label: t("compliance-filter-all") },
                      ...STAGES.map((status) => ({
                        value: status,
                        label: t(`compliance-status-${status}`),
                      })),
                    ]}
                  />
                  <NativeSelect
                    aria-label={t("compliance-filter-risk")}
                    value={riskFilter}
                    onChange={(e) => {
                      const val = e.currentTarget.value;
                      setRiskFilter(val);
                    }}
                    data={[
                      { value: "all", label: t("compliance-filter-all") },
                      { value: "green", label: t("compliance-risk-green") },
                      { value: "yellow", label: t("compliance-risk-yellow") },
                      { value: "orange", label: t("compliance-risk-orange") },
                      { value: "red", label: t("compliance-risk-red") },
                      { value: "none", label: t("compliance-risk-none") },
                    ]}
                  />
                </Group>

                {loading ? (
                  <Stack align="center" py="xl">
                    <Loader color="violet" size="sm" />
                  </Stack>
                ) : counterparties.length === 0 ? (
                  <Text c="dimmed" ta="center" py="xl">
                    {t("compliance-no-counterparties")}
                  </Text>
                ) : visible.length === 0 ? (
                  <Text c="dimmed" ta="center" py="xl">
                    {t("compliance-no-matches")}
                  </Text>
                ) : (
                  <Table.ScrollContainer minWidth={720}>
                    <Table highlightOnHover>
                      <Table.Thead>
                        <Table.Tr>
                          <Table.Th>{t("compliance-col-name")}</Table.Th>
                          <Table.Th>{t("compliance-col-rfc")}</Table.Th>
                          <Table.Th>{t("compliance-col-type")}</Table.Th>
                          <Table.Th>{t("compliance-col-stage")}</Table.Th>
                          <Table.Th>{t("compliance-col-risk")}</Table.Th>
                          <Table.Th>{t("compliance-col-invite")}</Table.Th>
                        </Table.Tr>
                      </Table.Thead>
                      <Table.Tbody>
                        {visible.map((entity) => (
                          <Table.Tr
                            key={entity.id}
                            style={{ cursor: "pointer" }}
                            onClick={() => navigate(`/compliance/entities/${entity.id}`)}
                          >
                            <Table.Td>
                              <Text fw={500}>{entityDisplayName(entity)}</Text>
                              <Text size="xs" c="dimmed">
                                {t(`compliance-person-${entity.person_type}`)}
                              </Text>
                            </Table.Td>
                            <Table.Td>{entity.rfc || "—"}</Table.Td>
                            <Table.Td>
                              {t(`compliance-rel-${entity.relationship}`)}
                            </Table.Td>
                            <Table.Td>
                              {entity.expedient
                                ? t(`compliance-status-${entity.expedient.status}`, {
                                    defaultValue: entity.expedient.status,
                                  })
                                : "—"}
                            </Table.Td>
                            <Table.Td>
                              {entity.expedient?.semaphore ? (
                                <Badge
                                  variant="light"
                                  color={riskBadgeColor(entity.expedient.semaphore)}
                                >
                                  {t(`compliance-risk-${entity.expedient.semaphore}`, {
                                    defaultValue: entity.expedient.semaphore,
                                  })}
                                </Badge>
                              ) : (
                                "—"
                              )}
                            </Table.Td>
                            <Table.Td>
                              {inviteLabel(entity)}
                            </Table.Td>
                          </Table.Tr>
                        ))}
                      </Table.Tbody>
                    </Table>
                  </Table.ScrollContainer>
                )}
              </Card>
            </Tabs.Panel>
          </Tabs>
        </Box>

      <Modal
        opened={addOpened}
        onClose={closeAdd}
        title={t("compliance-add-counterparty")}
        centered
      >
        <Stack gap="md">
          <NativeSelect
            label={t("compliance-person-type")}
            value={personType}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setPersonType(val);
            }}
            data={[
              {
                value: "persona_moral",
                label: t("compliance-person-persona_moral"),
              },
              {
                value: "persona_fisica",
                label: t("compliance-person-persona_fisica"),
              },
            ]}
          />
          <NativeSelect
            label={t("compliance-relationship")}
            value={relationship}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setRelationship(val);
            }}
            data={[
              { value: "cliente", label: t("compliance-rel-cliente") },
              { value: "proveedor", label: t("compliance-rel-proveedor") },
              { value: "ambos", label: t("compliance-rel-ambos") },
            ]}
          />
          <TextInput
            label={t("name")}
            value={displayName}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setDisplayName(val);
            }}
          />
          <TextInput
            label={t("email")}
            type="email"
            value={email}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setEmail(val);
            }}
          />
          <NativeSelect
            label={t("compliance-matrix-profile")}
            description={t("compliance-matrix-profile-help")}
            value={matrixProfileId}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setMatrixProfileId(val);
            }}
            data={profileOptions}
          />
          <Switch
            label={t("compliance-ppe-toggle")}
            description={t("compliance-ppe-toggle-help")}
            checked={ppeEnabled}
            onChange={(e) => setPpeEnabled(e.currentTarget.checked)}
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={closeAdd} disabled={saving}>
              {t("cancel")}
            </Button>
            <Button onClick={handleCreate} loading={saving}>
              {t("compliance-add-counterparty")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </AppPage>
  );
}
