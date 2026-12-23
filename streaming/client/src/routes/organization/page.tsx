import React, { useState, useEffect } from "react";
import { useSearchParams } from "react-router-dom";
import { useStore } from "../../modules/store";
import { AppPage } from "../../components/AppPage/AppPage";
import {
  assignRoleToMember,
  buyCredits,
  createBillingPortalSession,
  createCheckoutSession,
  createOrganization,
  acceptOrganizationInvite,
  createOrganizationInvite,
  createOrganizationRole,
  claimTenantSubdomain,
  deactivateOrganizationMember,
  deleteOrganizationRole,
  getFeatureFlagNames,
  getOrganizationBilling,
  getOrganizationTenant,
  getOrganizationMembers,
  getOrganizationInvites,
  getOrganizationRoles,
  getUserOrganizations,
  reactivateOrganizationSubscription,
  removeOrganizationMember,
  releaseTenantSubdomain,
  removeRoleAssignment,
  updateOrganizationTenant,
  revokeOrganizationInvite,
  getWhatsappNumbers,
  getWhatsappTemplates,
  TOrganizationData,
  updateOrganization,
  updateOrganizationMemberProfile,
  updateOrganizationRole,
} from "../../modules/apiCalls";
import { API_URL } from "../../modules/constants";
import {
  TOrganization,
  TWatermarkFileType,
  TWatermarkSettings,
  TOrganizationBilling,
  TOrganizationMember,
  TOrganizationInvite,
  TOrganizationRole,
  TOrganizationTenant,
} from "../../types";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import { QRCodeDisplay } from "../../components/QRGenerator/QRGenerator";
import { useForm } from "@mantine/form";
import { useDisclosure } from "@mantine/hooks";
import {
  DEFAULT_ORGANIZATION_TIMEZONE,
  getOrganizationTimezoneOptions,
} from "../../utils/organizationTimezones";

import {
  ActionIcon,
  Anchor,
  Badge,
  Box,
  Button,
  Card,
  Checkbox,
  ColorInput,
  Divider,
  FileButton,
  Group,
  Image,
  Input,
  Loader,
  Modal,
  NativeSelect,
  Select,
  Slider,
  Stack,
  Switch,
  Tabs,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import {
  IconBuilding,
  IconCopy,
  IconCreditCard,
  IconDeviceFloppy,
  IconEdit,
  IconLink,
  IconPlayerPause,
  IconPlayerPlay,
  IconPlus,
  IconQuestionMark,
  IconShield,
  IconTrash,
  IconUsers,
  IconDatabase,
  IconHash,
} from "@tabler/icons-react";
import { useIsFeatureEnabled } from "../../hooks/useFeatureFlag";
import { DataGovernanceTab } from "./DataGovernanceTab";
import { TagsTab } from "./TagsTab";
import {
  buildTenantSubdomainUrl,
  formatTenantSubdomainHost,
  isValidSubdomainInput,
} from "../../utils/tenantSubdomain";
import {
  applyTenantBranding,
  resolveTenantBranding,
} from "../../utils/tenantTheme";
import type { WhatsappLine, WhatsappTemplate } from "../whatsapp/shared";
import { WhatsappTemplatePreview } from "../whatsapp/TemplatePreview";
import { PhoneCountrySelect } from "../../components/PhoneField/PhoneCountrySelect";
import {
  getDialCodeForIso,
  normalizePhoneForWhatsapp,
  phoneCountrySelectData,
  splitInternationalPhone,
} from "../../utils/countryDialCodes";

const CREDIT_PACKAGES = [
  { amountUsd: 50, creditsUsd: 40 },
  { amountUsd: 100, creditsUsd: 80 },
  { amountUsd: 200, creditsUsd: 160 },
] as const;

const ORGANIZATION_TAB_VALUES = [
  "settings",
  "roles",
  "members",
  "billing",
  "data",
  "tags",
] as const;

export type OrganizationTab = (typeof ORGANIZATION_TAB_VALUES)[number];

const WATERMARK_FILE_TYPES: TWatermarkFileType[] = ["image", "pdf", "docx", "pptx", "xlsx"];
const WATERMARK_MODES = ["off", "metadata", "visible"] as const;
const WATERMARK_POSITIONS = ["top_left", "top_right", "bottom_left", "bottom_right"] as const;
const WATERMARK_CONTENTS = ["logo_and_text", "logo", "text"] as const;
const DEFAULT_WATERMARK_SETTINGS: TWatermarkSettings = {
  content: "logo_and_text",
  image: { mode: "off", position: "bottom_right", opacity: 60 },
  pdf: { mode: "visible", position: "top_right", opacity: 60 },
  docx: { mode: "visible", position: "top_right", opacity: 60 },
  pptx: { mode: "off", position: "top_right", opacity: 60 },
  xlsx: { mode: "off" },
};

const WATERMARK_PREVIEW_FILE_TYPES = ["image", "pdf", "docx", "pptx"] as const;
const WATERMARK_PREVIEW_SIZES: Record<(typeof WATERMARK_PREVIEW_FILE_TYPES)[number], [number, number]> = {
  image: [132, 132],
  pdf: [120, 168],
  docx: [120, 168],
  pptx: [176, 99],
};

function WatermarkPreview({
  fileType,
  position,
  opacity,
  logoSrc,
  text,
  label,
}: {
  fileType: (typeof WATERMARK_PREVIEW_FILE_TYPES)[number];
  position: TWatermarkSettings["image"]["position"];
  opacity: number;
  logoSrc: string | null;
  text: string;
  label: string;
}) {
  const [width, height] = WATERMARK_PREVIEW_SIZES[fileType];
  const isImage = fileType === "image";
  const [vertical, horizontal] = position.split("_");
  return (
    <Stack gap={4} align="center">
      <Box
        w={width}
        h={height}
        style={{
          position: "relative",
          borderRadius: 4,
          overflow: "hidden",
          background: isImage ? "linear-gradient(160deg, #3b6fb5, #7fb069)" : "#ffffff",
        }}
      >
        {!isImage && (
          <Stack gap={6} style={{ position: "absolute", inset: "28px 14px" }}>
            {[70, 100, 100, 85, 100, 60].slice(0, fileType === "pptx" ? 3 : 6).map((lineWidth, index) => (
              <Box key={index} h={4} w={`${lineWidth}%`} bg="#d5d8dc" style={{ borderRadius: 2 }} />
            ))}
          </Stack>
        )}
        <Group
          gap={4}
          wrap="nowrap"
          style={{ position: "absolute", [vertical]: 6, [horizontal]: 6, maxWidth: width - 12 }}
        >
          {logoSrc && <img src={logoSrc} alt="" style={{ height: 12, opacity: opacity / 100 }} />}
          {text && (
            <span
              style={{
                fontSize: 8,
                lineHeight: "12px",
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
                color: isImage ? "#ffffff" : "#151515",
                opacity: isImage ? Math.min(1, (opacity / 100) * 1.5) : opacity / 100,
                textShadow: isImage ? "0 0 2px rgba(0,0,0,0.8)" : undefined,
              }}
            >
              {text}
            </span>
          )}
        </Group>
      </Box>
      <Text size="xs" c="dimmed">
        {label}
      </Text>
    </Stack>
  );
}

function organizationFormValues(org: TOrganization | null) {
  return {
    name: org?.name || "",
    description: org?.description || "",
    timezone: org?.timezone || DEFAULT_ORGANIZATION_TIMEZONE,
    watermark_enabled: Boolean(org?.watermark_enabled),
    watermark_text: org?.watermark_text || "",
    watermark_settings: org?.watermark_settings || DEFAULT_WATERMARK_SETTINGS,
  };
}

export function parseOrganizationActiveTab(
  searchParams: URLSearchParams
): OrganizationTab {
  const raw = (searchParams.get("activeTab") || "").toLowerCase();
  if ((ORGANIZATION_TAB_VALUES as readonly string[]).includes(raw)) {
    return raw as OrganizationTab;
  }
  return "settings";
}

const PHONE_COUNTRY_OPTIONS = phoneCountrySelectData();
const EMPTY_WELCOME_PHONE = { iso: "MX", local: "" };

function memberPhoneRows(member: TOrganizationMember) {
  const rows = (member.phone_numbers || [])
    .map((phone) =>
      splitInternationalPhone(`${phone.country_code}${phone.number}`)
    )
    .filter((row) => row.local);
  return rows.length ? rows : [{ ...EMPTY_WELCOME_PHONE }];
}

function memberPhoneDigits(rows: { iso: string; local: string }[]) {
  return rows
    .map((phone) => {
      const normalized = normalizePhoneForWhatsapp(
        getDialCodeForIso(phone.iso),
        phone.local
      );
      if (!normalized.country_code || !normalized.number) return "";
      return `${normalized.country_code}${normalized.number}`;
    })
    .filter(Boolean);
}
const EMPTY_INVITE_FORM = {
  email: "",
  name: "",
  bio: "",
  expires_at: "",
  role_id: "",
  send_welcome_message: false,
  welcome_phones: [{ ...EMPTY_WELCOME_PHONE }],
  welcome_line_id: "",
  welcome_help_text: "",
};

export default function OrganizationPage() {
  const { setTenantBranding } = useStore((s) => ({
    setTenantBranding: s.setTenantBranding,
  }));
  const { t, i18n } = useTranslation();
  const [searchParams, setSearchParams] = useSearchParams();
  const organizationTab = parseOrganizationActiveTab(searchParams);

  const setOrganizationTab = (tab: OrganizationTab) => {
    const next = new URLSearchParams(searchParams);
    if (tab === "settings") {
      next.delete("activeTab");
    } else {
      next.set("activeTab", tab);
    }
    setSearchParams(next);
  };

  const [orgs, setOrgs] = useState<TOrganization[]>([]);
  const [members, setMembers] = useState<TOrganizationMember[]>([]);
  const [roles, setRoles] = useState<TOrganizationRole[]>([]);
  const [featureFlagNames, setFeatureFlagNames] = useState<
    { name: string; organization_only: boolean }[]
  >([]);
  const [loading, setLoading] = useState(true);
  const [loadingMembers, setLoadingMembers] = useState(false);
  const [loadingRoles, setLoadingRoles] = useState(false);
  const [billing, setBilling] = useState<TOrganizationBilling | null>(null);
  const [loadingBilling, setLoadingBilling] = useState(false);
  const [checkoutLoading, setCheckoutLoading] = useState<string | null>(null);
  const [billingPortalLoading, setBillingPortalLoading] = useState(false);
  const [reactivatingSubscription, setReactivatingSubscription] = useState(false);
  const [creditAmount, setCreditAmount] = useState<number>(50);
  const [buyingCredits, setBuyingCredits] = useState(false);
  const [subdomainInput, setSubdomainInput] = useState("");
  const [claimingSubdomain, setClaimingSubdomain] = useState(false);
  const [releasingSubdomain, setReleasingSubdomain] = useState(false);
  const [tenant, setTenant] = useState<TOrganizationTenant | null>(null);
  const [loadingTenant, setLoadingTenant] = useState(false);
  const [portalAppName, setPortalAppName] = useState("");
  const [portalPrimaryColor, setPortalPrimaryColor] = useState("");
  const [portalHidePoweredBy, setPortalHidePoweredBy] = useState(false);
  const [savingPortalBranding, setSavingPortalBranding] = useState(false);
  const canUseOneDollarPackage =
    useIsFeatureEnabled("one-dolar-credits-package") === true;
  const canManageTags = useIsFeatureEnabled("tags-management") === true;
  const availableCreditPackages = canUseOneDollarPackage
    ? ([{ amountUsd: 1, creditsUsd: 0.8 }, ...CREDIT_PACKAGES] as const)
    : CREDIT_PACKAGES;

  const getBillingCycleLabel = (interval?: string) => {
    switch (interval) {
      case "monthly":
        return t("billing-cycle-monthly");
      case "quarterly":
        return t("billing-cycle-quarterly");
      case "yearly":
        return t("billing-cycle-yearly");
      case "one_time":
        return t("billing-cycle-one-time");
      case "custom":
        return t("billing-cycle-custom");
      default:
        return t("billing-cycle-monthly");
    }
  };

  const renderSubscriptionPrice = (subscription: NonNullable<TOrganizationBilling["subscription"]>) => {
    const raw = subscription.display_monthly_price_usd ?? subscription.plan.monthly_price_usd ?? "0";
    const amount = Number.parseFloat(raw);
    if (!Number.isFinite(amount) || amount === 0) {
      return `${t("free")} (${getBillingCycleLabel(subscription.billing_interval)})`;
    }
    return `$${raw} USD (${getBillingCycleLabel(subscription.billing_interval)})`;
  };

  const handleBuyCredits = async () => {
    if (!org?.id) return;
    setBuyingCredits(true);
    try {
      const { checkout_url } = await buyCredits(org.id, creditAmount);
      window.location.href = checkout_url;
    } catch (e) {
      toast.error("Could not start checkout. Please try again.");
    } finally {
      setBuyingCredits(false);
    }
  };

  const handleSubscribe = async (planSlug: "organization") => {
    if (!org?.id) return;
    setCheckoutLoading(planSlug);
    try {
      const { checkout_url } = await createCheckoutSession(org.id, planSlug);
      window.location.href = checkout_url;
    } catch (e) {
      toast.error("Could not start checkout. Please try again.");
    } finally {
      setCheckoutLoading(null);
    }
  };

  const handleClaimSubdomain = async () => {
    if (!org?.id) return;
    const normalized = subdomainInput.trim().toLowerCase();
    if (!isValidSubdomainInput(normalized)) {
      toast.error(t("subdomain-invalid"));
      return;
    }
    setClaimingSubdomain(true);
    try {
      const updated = await claimTenantSubdomain(org.id, normalized);
      setTenant(updated);
      setSubdomainInput(updated.subdomain || normalized);
      toast.success(t("subdomain-claimed"));
    } catch (e: any) {
      const message =
        e?.response?.data?.error || e?.message || t("subdomain-claim-error");
      toast.error(message);
    } finally {
      setClaimingSubdomain(false);
    }
  };

  const handleReleaseSubdomain = async () => {
    if (!org?.id) return;
    setReleasingSubdomain(true);
    try {
      const updated = await releaseTenantSubdomain(org.id);
      setTenant(updated);
      setSubdomainInput("");
      toast.success(t("subdomain-released"));
    } catch (e: any) {
      const message =
        e?.response?.data?.error || e?.message || t("subdomain-release-error");
      toast.error(message);
    } finally {
      setReleasingSubdomain(false);
    }
  };

  const handleSavePortalBranding = async () => {
    if (!org?.id) return;
    const trimmedColor = portalPrimaryColor.trim();
    if (trimmedColor && !/^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(trimmedColor)) {
      toast.error(t("portal-branding-invalid-color"));
      return;
    }
    setSavingPortalBranding(true);
    try {
      const theme = trimmedColor ? { primary_color: trimmedColor } : {};
      const updated = await updateOrganizationTenant(org.id, {
        app_name: portalAppName.trim(),
        hide_powered_by: portalHidePoweredBy,
        theme,
      });
      setTenant(updated);
      setPortalAppName(updated.app_name || "");
      setPortalPrimaryColor(updated.theme?.primary_color || "");
      setPortalHidePoweredBy(updated.hide_powered_by);
      const branding = resolveTenantBranding({
        app_name: updated.app_name,
        logo_url: updated.logo_url,
        favicon_url: updated.favicon_url,
        theme: updated.theme,
        hide_powered_by: updated.hide_powered_by,
        subdomain: updated.subdomain ?? undefined,
      });
      setTenantBranding(branding);
      applyTenantBranding(branding);
      toast.success(t("portal-branding-saved"));
    } catch (e: any) {
      const message =
        e?.response?.data?.error || e?.message || t("portal-branding-save-error");
      toast.error(message);
    } finally {
      setSavingPortalBranding(false);
    }
  };

  const subdomainPreviewHost = subdomainInput.trim()
    ? formatTenantSubdomainHost(subdomainInput.trim().toLowerCase())
    : "";

  const handleManageSubscription = async () => {
    if (!org?.id) return;
    setBillingPortalLoading(true);
    try {
      const { portal_url } = await createBillingPortalSession(org.id);
      window.location.href = portal_url;
    } catch {
      toast.error(t("billing-portal-error"));
    } finally {
      setBillingPortalLoading(false);
    }
  };

  const handleReactivateSubscription = async () => {
    if (!org?.id) return;
    setReactivatingSubscription(true);
    try {
      await reactivateOrganizationSubscription(org.id);
      toast.success(t("subscription-reactivated"));
      const refreshed = await getOrganizationBilling(org.id);
      setBilling(refreshed);
    } catch {
      toast.error(t("subscription-reactivate-error"));
    } finally {
      setReactivatingSubscription(false);
    }
  };
  const [assigningUserId, setAssigningUserId] = useState<number | null>(null);

  const [roleModalOpened, setRoleModalOpened] = useState(false);
  const [editingRole, setEditingRole] = useState<TOrganizationRole | null>(
    null
  );
  const [roleForm, setRoleForm] = useState({
    name: "",
    description: "",
    capabilities: [] as string[],
  });

  const orgForm = useForm({ initialValues: organizationFormValues(null) });
  const timezoneOptions = React.useMemo(() => getOrganizationTimezoneOptions(), []);
  const [logoFile, setLogoFile] = useState<File | null>(null);
  const [deleteLogo, setDeleteLogo] = useState(false);
  const [savingOrg, setSavingOrg] = useState(false);
  const [logoCacheKey, setLogoCacheKey] = useState(0);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [createForm, setCreateForm] = useState({ name: "", description: "" });
  const [creating, setCreating] = useState(false);

  const [showInviteLink, setShowInviteLink] = useState(false);

  const [memberAction, setMemberAction] = useState<{
    member: TOrganizationMember;
    action: "deactivate" | "reactivate" | "remove";
  } | null>(null);
  const [memberActionLoading, setMemberActionLoading] = useState(false);

  const [createMemberOpened, setCreateMemberOpened] = useState(false);
  const [createMemberForm, setCreateMemberForm] = useState(EMPTY_INVITE_FORM);
  const [createMemberLoading, setCreateMemberLoading] = useState(false);
  const [welcomeLines, setWelcomeLines] = useState<WhatsappLine[]>([]);
  const [welcomeTemplates, setWelcomeTemplates] = useState<WhatsappTemplate[]>([]);
  const [invites, setInvites] = useState<TOrganizationInvite[]>([]);
  const [loadingInvites, setLoadingInvites] = useState(false);
  const [acceptInviteOpened, { open: openAcceptInvite, close: closeAcceptInvite }] =
    useDisclosure(false);
  const [acceptingInvite, setAcceptingInvite] = useState<TOrganizationInvite | null>(null);
  const [acceptInviteLoading, setAcceptInviteLoading] = useState(false);

  const [editingMember, setEditingMember] = useState<TOrganizationMember | null>(null);
  const [editMemberForm, setEditMemberForm] = useState({
    name: "",
    bio: "",
    expires_at: "",
    phones: [{ ...EMPTY_WELCOME_PHONE }],
  });
  const [editMemberLoading, setEditMemberLoading] = useState(false);

  const [memberTab, setMemberTab] = useState<"active" | "inactive" | "expired">("active");

  const loadOrgs = async () => {
    try {
      const data = await getUserOrganizations();
      setOrgs(data.filter((o: TOrganization) => o.is_owner || o.can_manage));
    } catch {
      setOrgs([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadOrgs();
  }, []);

  useEffect(() => {
    const raw = searchParams.get("activeTab");
    if (!raw) return;
    if (parseOrganizationActiveTab(searchParams) !== raw.toLowerCase()) {
      const next = new URLSearchParams(searchParams);
      next.delete("activeTab");
      setSearchParams(next, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  const org = orgs[0] ?? null;
  const hasActiveSubscription = Boolean(billing?.subscription?.is_active);
  const hasCustomSubscription = billing?.subscription?.plan?.slug === "custom";
  const hasActiveOrganizationPlan = Boolean(
    billing?.subscription?.is_active &&
    billing?.subscription?.plan?.slug === "organization"
  );
  const canSubscribeToStripePlan = !hasActiveOrganizationPlan && !hasCustomSubscription;
  const canBuyCredits = hasActiveOrganizationPlan && !hasCustomSubscription;

  useEffect(() => {
    if (org) {
      orgForm.setValues(organizationFormValues(org));
      orgForm.resetDirty();
      setLogoFile(null);
      setDeleteLogo(false);
      setLogoCacheKey(Date.now());
    }
  }, [org?.id]);

  useEffect(() => {
    if (!createMemberOpened || !org?.id) return;
    let cancelled = false;
    getWhatsappNumbers()
      .then((rows) => {
        if (cancelled) return;
        const list = Array.isArray(rows) ? (rows as WhatsappLine[]) : [];
        setWelcomeLines(
          list.filter(
            (line) =>
              Boolean(line.platform_id) &&
              String(line.organization) === String(org.id)
          )
        );
      })
      .catch(() => {
        if (!cancelled) setWelcomeLines([]);
      });
    getWhatsappTemplates()
      .then((res) => {
        if (cancelled) return;
        setWelcomeTemplates(res?.templates || []);
      })
      .catch(() => {
        if (!cancelled) setWelcomeTemplates([]);
      });
    return () => {
      cancelled = true;
    };
  }, [createMemberOpened, org?.id]);

  useEffect(() => {
    if (!org?.id) {
      setTenant(null);
      setPortalAppName("");
      setPortalPrimaryColor("");
      setPortalHidePoweredBy(false);
      return;
    }
    setLoadingTenant(true);
    getOrganizationTenant(org.id)
      .then((data) => {
        setTenant(data);
        setSubdomainInput(data.subdomain || "");
        setPortalAppName(data.app_name || "");
        setPortalPrimaryColor(data.theme?.primary_color || "");
        setPortalHidePoweredBy(data.hide_powered_by);
      })
      .catch(() => {
        setTenant(null);
      })
      .finally(() => setLoadingTenant(false));
  }, [org?.id]);

  useEffect(() => {
    if (!org?.id) {
      setMembers([]);
      return;
    }
    setLoadingMembers(true);
    getOrganizationMembers(org.id)
      .then(setMembers)
      .catch(() => setMembers([]))
      .finally(() => setLoadingMembers(false));
  }, [org?.id]);

  useEffect(() => {
    if (!org?.id) {
      setRoles([]);
      return;
    }
    setLoadingRoles(true);
    getOrganizationRoles(org.id)
      .then(setRoles)
      .catch(() => setRoles([]))
      .finally(() => setLoadingRoles(false));
  }, [org?.id]);

  useEffect(() => {
    if (!org?.id) { setBilling(null); return; }
    setLoadingBilling(true);
    getOrganizationBilling(org.id)
      .then(setBilling)
      .catch(() => setBilling(null))
      .finally(() => setLoadingBilling(false));
  }, [org?.id]);

  useEffect(() => {
    if (!org?.id) {
      setInvites([]);
      return;
    }
    setLoadingInvites(true);
    getOrganizationInvites(org.id)
      .then(setInvites)
      .catch(() => setInvites([]))
      .finally(() => setLoadingInvites(false));
  }, [org?.id]);

  useEffect(() => {
    getFeatureFlagNames()
      .then(setFeatureFlagNames)
      .catch(() => setFeatureFlagNames([]));
  }, []);

  const reloadInvites = () => {
    if (org?.id)
      getOrganizationInvites(org.id)
        .then(setInvites)
        .catch(() => setInvites([]));
  };

  const inviteUrl = org
    ? `${window.location.origin}/signup?orgId=${org.id}`
    : "";

  const reloadMembers = () => {
    if (org?.id)
      getOrganizationMembers(org.id)
        .then(setMembers)
        .catch(() => setMembers([]));
  };

  const reloadRoles = () => {
    if (org?.id)
      getOrganizationRoles(org.id)
        .then(setRoles)
        .catch(() => setRoles([]));
  };

  const handleCreateOrg = async () => {
    if (!createForm.name.trim()) {
      toast.error(t("organization-name-required"));
      return;
    }
    setCreating(true);
    const tid = toast.loading(t("loading"));
    try {
      await createOrganization(createForm as TOrganizationData);
      toast.success(t("organization-created"));
      setShowCreateForm(false);
      setCreateForm({ name: "", description: "" });
      await loadOrgs();
    } catch (e: any) {
      toast.error(
        e?.response?.data?.detail || t("an-error-occurred")
      );
    } finally {
      toast.dismiss(tid);
      setCreating(false);
    }
  };

  const handleSaveOrgSettings = async () => {
    if (!org?.id || !orgForm.values.name.trim()) return;
    setSavingOrg(true);
    const tid = toast.loading(t("loading"));
    try {
      let options: { logoFile?: File; deleteLogo: boolean } | undefined;
      if (logoFile) {
        options = { logoFile, deleteLogo: false };
      } else if (deleteLogo) {
        options = { deleteLogo: true };
      }
      await updateOrganization(org.id, orgForm.values, options);
      toast.success(t("organization-updated"));
      setLogoFile(null);
      setDeleteLogo(false);
      orgForm.resetDirty();
      setLogoCacheKey(Date.now());
      await loadOrgs();
      if (options) {
        try {
          const refreshedTenant = await getOrganizationTenant(org.id);
          setTenant(refreshedTenant);
        } catch {
        }
      }
    } catch (e: any) {
      toast.error(
        e?.response?.data?.detail || t("error-updating-organization")
      );
    } finally {
      toast.dismiss(tid);
      setSavingOrg(false);
    }
  };

  const isOrgDirty = orgForm.isDirty() || !!logoFile || deleteLogo;
  const logoSrc = org?.logo_url ? `${API_URL}${org.logo_url}?v=${logoCacheKey}` : null;
  const watermarkContent = orgForm.values.watermark_settings.content;
  const watermarkLogoUsable = Boolean(logoSrc) && !deleteLogo && !/\.svg$/i.test(org?.logo_url || "");
  const watermarkPreviewLogoSrc = watermarkContent !== "text" && watermarkLogoUsable ? logoSrc : null;
  const watermarkTypedText = orgForm.values.watermark_text.trim();
  const watermarkPreviewText =
    watermarkContent !== "logo" && watermarkTypedText
      ? watermarkTypedText
      : watermarkPreviewLogoSrc
        ? ""
        : watermarkTypedText || orgForm.values.name;
  const watermarkPreviewFileTypes = WATERMARK_PREVIEW_FILE_TYPES.filter(
    (fileType) => orgForm.values.watermark_settings[fileType].mode === "visible"
  );
  const handleSaveRole = async () => {
    if (!org?.id || !roleForm.name.trim()) return;
    const tid = toast.loading(t("loading"));
    try {
      if (editingRole) {
        await updateOrganizationRole(org.id, editingRole.id, {
          name: roleForm.name.trim(),
          description: roleForm.description.trim() || undefined,
          capabilities: roleForm.capabilities,
        });
        toast.success(t("role-updated"));
      } else {
        await createOrganizationRole(org.id, {
          name: roleForm.name.trim(),
          description: roleForm.description.trim() || undefined,
          capabilities: roleForm.capabilities,
        });
        toast.success(t("role-created"));
      }
      setRoleModalOpened(false);
      setEditingRole(null);
      setRoleForm({ name: "", description: "", capabilities: [] });
      reloadRoles();
    } catch (e: any) {
      toast.error(
        e?.response?.data?.name?.[0] ||
          e?.response?.data?.detail ||
          t("an-error-occurred")
      );
    } finally {
      toast.dismiss(tid);
    }
  };

  const handleDeleteRole = async (role: TOrganizationRole) => {
    const tid = toast.loading(t("loading"));
    try {
      await deleteOrganizationRole(org!.id, role.id);
      toast.success(t("role-deleted"));
      reloadRoles();
    } catch {
      toast.error(t("an-error-occurred"));
    } finally {
      toast.dismiss(tid);
    }
  };

  const handleAssignRole = async (userId: number, roleId: string | null) => {
    if (!org?.id) return;
    setAssigningUserId(userId);
    const tid = toast.loading(t("loading"));
    try {
      if (roleId) {
        await assignRoleToMember(org.id, {
          user_id: userId,
          role_id: roleId,
        });
        toast.success(t("role-assigned"));
      } else {
        const member = members.find((m) => m.id === userId);
        await removeRoleAssignment(org.id, {
          userId,
          assignmentId: member?.current_role?.assignment_id,
        });
        toast.success(t("role-removed"));
      }
      reloadMembers();
    } catch {
      toast.error(t("an-error-occurred"));
    } finally {
      toast.dismiss(tid);
      setAssigningUserId(null);
    }
  };

  const openCreateRole = () => {
    setEditingRole(null);
    setRoleForm({ name: "", description: "", capabilities: [] });
    setRoleModalOpened(true);
  };

  const openEditRole = (role: TOrganizationRole) => {
    setEditingRole(role);
    setRoleForm({
      name: role.name,
      description: role.description || "",
      capabilities: role.capabilities || [],
    });
    setRoleModalOpened(true);
  };

  const copyInviteLink = () => {
    if (!inviteUrl) return;
    navigator.clipboard.writeText(inviteUrl);
    toast.success(t("copied-to-clipboard"));
  };

  const openMemberAction = (
    member: TOrganizationMember,
    action: "deactivate" | "reactivate" | "remove"
  ) => {
    setMemberAction({ member, action });
  };

  const closeMemberAction = () => {
    setMemberAction(null);
    setMemberActionLoading(false);
  };

  const confirmMemberAction = async () => {
    if (!org?.id || !memberAction) return;
    setMemberActionLoading(true);
    const tid = toast.loading(t("loading"));
    try {
      const { member, action } = memberAction;
      if (action === "remove") {
        await removeOrganizationMember(org.id, member.id);
        toast.success(t("member-removed"));
      } else {
        const newStatus = action === "reactivate";
        await deactivateOrganizationMember(org.id, member.id, newStatus);
        toast.success(
          newStatus ? t("member-reactivated") : t("member-deactivated")
        );
      }
      reloadMembers();
      closeMemberAction();
    } catch {
      toast.error(t("an-error-occurred"));
    } finally {
      toast.dismiss(tid);
      setMemberActionLoading(false);
    }
  };

  const isExpired = (m: TOrganizationMember) => {
    if (!m.expires_at) return false;
    return new Date(m.expires_at) < new Date();
  };

  const handleCreateMember = async () => {
    if (!org?.id) return;
    const {
      email,
      name,
      bio,
      expires_at,
      role_id,
      send_welcome_message,
      welcome_phones,
      welcome_line_id,
      welcome_help_text,
    } = createMemberForm;
    if (!email.trim()) {
      toast.error(t("email-required-hint"));
      return;
    }
    const phones = welcome_phones
      .map((p) => {
        const normalized = normalizePhoneForWhatsapp(
          getDialCodeForIso(p.iso),
          p.local
        );
        if (!normalized.country_code || !normalized.number) return "";
        return `${normalized.country_code}${normalized.number}`;
      })
      .filter(Boolean);
    if (send_welcome_message) {
      if (!phones.length) {
        toast.error(t("welcome-phone-required"));
        return;
      }
      if (!welcome_line_id) {
        toast.error(t("welcome-line-required"));
        return;
      }
      if (!welcome_help_text.trim()) {
        toast.error(t("welcome-help-required"));
        return;
      }
    }
    setCreateMemberLoading(true);
    const tid = toast.loading(t("loading"));
    try {
      const welcomeLanguage = (i18n.language || "en").toLowerCase().startsWith("es")
        ? "es"
        : "en";
      await createOrganizationInvite(org.id, {
        email: email.trim(),
        name: name.trim() || undefined,
        bio: bio.trim() || undefined,
        expires_at: expires_at ? new Date(expires_at).toISOString() : null,
        role_id: role_id.trim() || null,
        send_welcome_message,
        welcome_phones: send_welcome_message ? phones : [],
        welcome_line_ids: send_welcome_message && welcome_line_id
          ? [Number(welcome_line_id)]
          : [],
        welcome_help_text: send_welcome_message ? welcome_help_text.trim() : "",
        welcome_language: welcomeLanguage,
      });
      setCreateMemberOpened(false);
      setCreateMemberForm(EMPTY_INVITE_FORM);
      toast.success(t("invite-sent-success"));
      reloadInvites();
    } catch (e: any) {
      const data = e?.response?.data || {};
      const welcomePhones = data.welcome_phones;
      const fieldMsg = Array.isArray(welcomePhones)
        ? welcomePhones[0]
        : welcomePhones;
      toast.error(
        t(
          data.error ||
            data.detail ||
            fieldMsg ||
            "an-error-occurred"
        )
      );
    } finally {
      toast.dismiss(tid);
      setCreateMemberLoading(false);
    }
  };

  const handleRevokeInvite = async (invite: TOrganizationInvite) => {
    if (!org?.id) return;
    const tid = toast.loading(t("loading"));
    try {
      await revokeOrganizationInvite(org.id, invite.id);
      toast.success(t("invite-revoked"));
      reloadInvites();
    } catch {
      toast.error(t("an-error-occurred"));
    } finally {
      toast.dismiss(tid);
    }
  };

  const openManualAccept = (invite: TOrganizationInvite) => {
    setAcceptingInvite(invite);
    openAcceptInvite();
  };

  const closeManualAccept = () => {
    closeAcceptInvite();
    setAcceptingInvite(null);
  };

  const handleAcceptInviteManually = async () => {
    if (!org?.id || !acceptingInvite) return;
    setAcceptInviteLoading(true);
    const tid = toast.loading(t("loading"));
    try {
      const result = await acceptOrganizationInvite(org.id, acceptingInvite.id);
      toast.success(
        result.welcome_queued
          ? t("invite-accepted-welcome-queued")
          : t("invite-accepted-manually")
      );
      closeManualAccept();
      reloadInvites();
      reloadMembers();
    } catch (err: any) {
      const data = err?.response?.data || err?.data || {};
      toast.error(t(data.error || "an-error-occurred"));
    } finally {
      toast.dismiss(tid);
      setAcceptInviteLoading(false);
    }
  };

  const openEditMember = (m: TOrganizationMember) => {
    setEditingMember(m);
    const localExpires = m.expires_at
      ? (() => {
          const d = new Date(m.expires_at);
          const pad = (n: number) => String(n).padStart(2, "0");
          return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
        })()
      : "";
    setEditMemberForm({
      name: m.profile_name,
      bio: m.bio,
      expires_at: localExpires,
      phones: memberPhoneRows(m),
    });
  };

  const handleEditMember = async () => {
    if (!org?.id || !editingMember) return;
    setEditMemberLoading(true);
    const tid = toast.loading(t("loading"));
    try {
      const expiresPayload = editMemberForm.expires_at
        ? new Date(editMemberForm.expires_at).toISOString()
        : null;
      await updateOrganizationMemberProfile(org.id, editingMember.id, {
        name: editMemberForm.name,
        bio: editMemberForm.bio,
        expires_at: expiresPayload,
        phone_numbers: memberPhoneDigits(editMemberForm.phones),
      });
      toast.success(t("member-updated"));
      setEditingMember(null);
      reloadMembers();
    } catch (err: any) {
      const data = err?.response?.data || err?.data || {};
      toast.error(t(data.error || "an-error-occurred"));
    } finally {
      toast.dismiss(tid);
      setEditMemberLoading(false);
    }
  };

  const welcomeLanguage = (i18n.language || "en").toLowerCase().startsWith("es")
    ? "es"
    : "en";
  const welcomeTemplate = welcomeTemplates.find(
    (tpl) =>
      tpl.template_id ===
      (welcomeLanguage === "es"
        ? "bienvenido_a_presentacion_agente_es"
        : "welcome_to_agent_presentation_en")
  );
  const selectedWelcomeLine = welcomeLines.find(
    (line) => String(line.id) === createMemberForm.welcome_line_id
  );

  if (loading) {
    return (
      <AppPage title={t("organization")}>
          <Stack align="center" justify="center" pt="xl">
            <Loader color="violet" />
          </Stack>
      </AppPage>
    );
  }

  return (
    <AppPage title={t("organization")}>
        <Box maw={1100} w="100%" mx="auto">
          {!org ? (
            <Card withBorder p="xl">
              {!showCreateForm ? (
                <Stack align="center" gap="md" py="xl">
                  <Text c="dimmed">{t("no-organizations-message")}</Text>
                  <Button
                    leftSection={<IconPlus size={16} />}
                    onClick={() => setShowCreateForm(true)}
                  >
                    {t("create-organization")}
                  </Button>
                </Stack>
              ) : (
                <Stack gap="md">
                  <Title order={4}>{t("create-organization")}</Title>
                  <TextInput
                    label={t("organization-name")}
                    placeholder={t("name-for-your-organization")}
                    value={createForm.name}
                    onChange={(e) =>
                      setCreateForm({
                        ...createForm,
                        name: e.currentTarget.value,
                      })
                    }
                  />
                  <Textarea
                    label={t("describe-your-organization")}
                    placeholder={t("describe-your-organization")}
                    value={createForm.description}
                    onChange={(e) =>
                      setCreateForm({
                        ...createForm,
                        description: e.currentTarget.value,
                      })
                    }
                    autosize
                    minRows={3}
                  />
                  <Group>
                    <Button
                      onClick={handleCreateOrg}
                      loading={creating}
                      flex={1}
                    >
                      {t("create")}
                    </Button>
                    <Button
                      variant="default"
                      onClick={() => {
                        setShowCreateForm(false);
                        setCreateForm({ name: "", description: "" });
                      }}
                    >
                      {t("cancel")}
                    </Button>
                  </Group>
                </Stack>
              )}
            </Card>
          ) : (
            <Tabs
              value={organizationTab}
              onChange={(v) => {
                if (v) setOrganizationTab(v as OrganizationTab);
              }}
            >
              <Tabs.List mb="md">
                <Tabs.Tab
                  value="settings"
                  leftSection={<IconBuilding size={16} />}
                >
                  {t("settings")}
                </Tabs.Tab>
                <Tabs.Tab
                  value="roles"
                  leftSection={<IconShield size={16} />}
                >
                  {t("roles")}
                </Tabs.Tab>
                <Tabs.Tab
                  value="members"
                  leftSection={<IconUsers size={16} />}
                >
                  {t("members")}
                </Tabs.Tab>
                <Tabs.Tab
                  value="billing"
                  leftSection={<IconCreditCard size={16} />}
                >
                  {t("billing")}
                </Tabs.Tab>
                <Tabs.Tab
                  value="data"
                  leftSection={<IconDatabase size={16} />}
                >
                  {t("data-governance-tab")}
                </Tabs.Tab>
                {canManageTags && (
                  <Tabs.Tab
                    value="tags"
                    leftSection={<IconHash size={16} />}
                  >
                    {t("tags")}
                  </Tabs.Tab>
                )}
              </Tabs.List>

              {}
              <Tabs.Panel value="settings">
                <Stack gap="md">
                <Card withBorder p="lg">
                  <Group justify="space-between" mb="md">
                    <Title order={4}>{t("organization-settings")}</Title>
                  </Group>

                  <Stack gap="md">
                    {}
                    <Stack gap={4}>
                      <Text size="sm" c="dimmed">
                        {t("organization-logo")}
                      </Text>
                      <Group gap="md" align="center">
                        {logoSrc && !deleteLogo && !logoFile ? (
                          <Image
                            src={logoSrc}
                            alt={org.name}
                            radius="sm"
                            w={64}
                            h={64}
                            fit="cover"
                          />
                        ) : logoFile ? (
                          <LogoPreview file={logoFile} />
                        ) : (
                          <Box
                            w={64}
                            h={64}
                            bg="rgba(255,255,255,0.05)"
                            style={{
                              borderRadius: 8,
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "center",
                            }}
                          >
                            <Text size="xs" c="dimmed">
                              {t("no-logo")}
                            </Text>
                          </Box>
                        )}
                        <Group gap="xs">
                          <FileButton
                            onChange={(f) => {
                              if (f) {
                                setLogoFile(f);
                                setDeleteLogo(false);
                              }
                            }}
                            accept="image/*"
                          >
                            {(props) => (
                              <Button variant="default" size="xs" {...props}>
                                {t("change-logo")}
                              </Button>
                            )}
                          </FileButton>
                          {(org.logo_url || logoFile) && !deleteLogo && (
                            <Button
                              variant="default"
                              size="xs"
                              color="red"
                              onClick={() => {
                                setDeleteLogo(true);
                                setLogoFile(null);
                              }}
                            >
                              {t("remove-logo")}
                            </Button>
                          )}
                        </Group>
                      </Group>
                    </Stack>

                    <TextInput
                      label={t("organization-name")}
                      required
                      {...orgForm.getInputProps("name")}
                    />
                    <Textarea
                      label={t("describe-your-organization")}
                      autosize
                      minRows={3}
                      {...orgForm.getInputProps("description")}
                    />
                    <Select
                      label={t("organization-timezone")}
                      description={t("organization-timezone-description")}
                      searchable
                      nothingFoundMessage={t("no-results")}
                      data={timezoneOptions}
                      {...orgForm.getInputProps("timezone")}
                    />
                    <Group gap="sm">
                      <Button
                        leftSection={<IconDeviceFloppy size={16} />}
                        onClick={handleSaveOrgSettings}
                        loading={savingOrg}
                        disabled={!isOrgDirty}
                        flex={1}
                      >
                        {t("save")}
                      </Button>
                      <Button
                        variant="default"
                        disabled={!isOrgDirty}
                        onClick={() => {
                          orgForm.setValues(organizationFormValues(org));
                          orgForm.resetDirty();
                          setLogoFile(null);
                          setDeleteLogo(false);
                        }}
                      >
                        {t("cancel")}
                      </Button>
                    </Group>
                  </Stack>
                </Card>

                <Card withBorder p="lg">
                  <Title order={4} mb="md">
                    {t("organization-watermark-title")}
                  </Title>
                  <Stack gap="md">
                    <Switch
                      label={t("organization-watermark")}
                      description={t("organization-watermark-description")}
                      {...orgForm.getInputProps("watermark_enabled", { type: "checkbox" })}
                    />
                    {orgForm.values.watermark_enabled && (
                      <>
                        <TextInput
                          label={t("organization-watermark-text")}
                          description={t("organization-watermark-text-description")}
                          placeholder={t("organization-watermark-text-placeholder")}
                          maxLength={80}
                          {...orgForm.getInputProps("watermark_text")}
                        />
                        <Select
                          label={t("organization-watermark-content")}
                          description={t("organization-watermark-content-description")}
                          allowDeselect={false}
                          data={WATERMARK_CONTENTS.map((value) => ({
                            value,
                            label: t(`organization-watermark-content-${value}`),
                          }))}
                          {...orgForm.getInputProps("watermark_settings.content")}
                        />
                        <Divider
                          label={t("organization-watermark-by-file-type")}
                          labelPosition="left"
                        />
                        {WATERMARK_FILE_TYPES.map((fileType) => {
                          const metadataOnly = fileType === "xlsx";
                          const positionKey = fileType === "docx" ? "docx-" : "";
                          return (
                            <Group key={fileType} gap="sm" align="flex-start" grow>
                              <Select
                                label={t(`organization-watermark-type-${fileType}`)}
                                description={
                                  metadataOnly ? t("organization-watermark-xlsx-hint") : undefined
                                }
                                allowDeselect={false}
                                data={WATERMARK_MODES.filter(
                                  (mode) => !metadataOnly || mode !== "visible"
                                ).map((value) => ({
                                  value,
                                  label: t(`organization-watermark-mode-${value}`),
                                }))}
                                {...orgForm.getInputProps(`watermark_settings.${fileType}.mode`)}
                              />
                              {!metadataOnly && (
                                <Select
                                  label={t("organization-watermark-position")}
                                  allowDeselect={false}
                                  disabled={
                                    orgForm.values.watermark_settings[fileType].mode !== "visible"
                                  }
                                  data={WATERMARK_POSITIONS.map((value) => ({
                                    value,
                                    label: t(`organization-watermark-position-${positionKey}${value}`),
                                  }))}
                                  {...orgForm.getInputProps(
                                    `watermark_settings.${fileType}.position`
                                  )}
                                />
                              )}
                              {!metadataOnly && (
                                <Input.Wrapper
                                  label={`${t("organization-watermark-opacity")}: ${orgForm.values.watermark_settings[fileType].opacity}%`}
                                >
                                  <Slider
                                    mt={10}
                                    min={10}
                                    max={100}
                                    step={5}
                                    label={(value) => `${value}%`}
                                    disabled={
                                      orgForm.values.watermark_settings[fileType].mode !== "visible"
                                    }
                                    {...orgForm.getInputProps(
                                      `watermark_settings.${fileType}.opacity`
                                    )}
                                  />
                                </Input.Wrapper>
                              )}
                            </Group>
                          );
                        })}
                        <Stack gap="xs">
                          <Text size="sm" fw={500}>
                            {t("organization-watermark-preview")}
                          </Text>
                          {watermarkPreviewFileTypes.length === 0 ? (
                            <Text size="xs" c="dimmed">
                              {t("organization-watermark-preview-empty")}
                            </Text>
                          ) : (
                            <Group gap="lg" align="flex-end">
                              {watermarkPreviewFileTypes.map((fileType) => (
                                <WatermarkPreview
                                  key={fileType}
                                  fileType={fileType}
                                  position={orgForm.values.watermark_settings[fileType].position}
                                  opacity={orgForm.values.watermark_settings[fileType].opacity}
                                  logoSrc={watermarkPreviewLogoSrc}
                                  text={watermarkPreviewText}
                                  label={t(`organization-watermark-type-${fileType}`)}
                                />
                              ))}
                            </Group>
                          )}
                          <Text size="xs" c="dimmed">
                            {t("organization-watermark-preview-note")}
                          </Text>
                        </Stack>
                        <Text size="xs" c="dimmed">
                          {t("organization-watermark-notes")}
                        </Text>
                      </>
                    )}
                    <Button
                      leftSection={<IconDeviceFloppy size={16} />}
                      onClick={handleSaveOrgSettings}
                      loading={savingOrg}
                      disabled={!isOrgDirty}
                    >
                      {t("save")}
                    </Button>
                  </Stack>
                </Card>

                <Card withBorder p="lg">
                  <Title order={4} mb="xs">
                    {t("custom-subdomain")}
                  </Title>
                  <Text size="sm" c="dimmed" mb="md">
                    {t("custom-subdomain-description")}
                  </Text>

                  {loadingBilling || loadingTenant ? (
                    <Loader size="sm" />
                  ) : !hasActiveSubscription ? (
                    <Text size="sm" c="dimmed">
                      {t("custom-subdomain-requires-subscription")}
                    </Text>
                  ) : tenant?.subdomain ? (
                    <Stack gap="sm">
                      <Group gap="xs">
                        <IconLink size={16} />
                        <Anchor
                          href={buildTenantSubdomainUrl(tenant.subdomain)}
                          target="_blank"
                          rel="noopener noreferrer"
                          size="sm"
                        >
                          {formatTenantSubdomainHost(tenant.subdomain)}
                        </Anchor>
                      </Group>
                      <Group gap="sm" align="flex-end">
                        <TextInput
                          label={t("custom-subdomain-change-label")}
                          value={subdomainInput}
                          onChange={(e) => {
                            const val = e.currentTarget.value;
                            setSubdomainInput(val.toLowerCase());
                          }}
                          placeholder="acme"
                          style={{ flex: 1 }}
                        />
                        <Button
                          onClick={handleClaimSubdomain}
                          loading={claimingSubdomain}
                          disabled={
                            !subdomainInput.trim() ||
                            subdomainInput.trim().toLowerCase() === tenant.subdomain
                          }
                        >
                          {t("custom-subdomain-change")}
                        </Button>
                        <Button
                          variant="default"
                          color="red"
                          onClick={handleReleaseSubdomain}
                          loading={releasingSubdomain}
                        >
                          {t("custom-subdomain-release")}
                        </Button>
                      </Group>
                    </Stack>
                  ) : (
                    <Stack gap="sm">
                      <TextInput
                        label={t("custom-subdomain-input-label")}
                        value={subdomainInput}
                        onChange={(e) => {
                          const val = e.currentTarget.value;
                          setSubdomainInput(val.toLowerCase());
                        }}
                        placeholder="acme"
                        description={
                          subdomainPreviewHost
                            ? t("custom-subdomain-preview", {
                                host: subdomainPreviewHost,
                              })
                            : undefined
                        }
                      />
                      <Button
                        onClick={handleClaimSubdomain}
                        loading={claimingSubdomain}
                        disabled={!isValidSubdomainInput(subdomainInput)}
                        w="fit-content"
                      >
                        {t("custom-subdomain-claim")}
                      </Button>
                    </Stack>
                  )}
                </Card>

                <Card withBorder p="lg">
                  <Title order={4} mb="xs">
                    {t("portal-branding")}
                  </Title>
                  <Text size="sm" c="dimmed" mb="md">
                    {t("portal-branding-description")}
                  </Text>

                  {loadingBilling || loadingTenant ? (
                    <Loader size="sm" />
                  ) : !hasActiveSubscription ? (
                    <Text size="sm" c="dimmed">
                      {t("portal-branding-requires-subscription")}
                    </Text>
                  ) : (
                    <Stack gap="md">
                      <TextInput
                        label={t("portal-branding-app-name")}
                        value={portalAppName}
                        onChange={(e) => {
                          const val = e.currentTarget.value;
                          setPortalAppName(val);
                        }}
                        placeholder={org.name}
                        description={t("portal-branding-app-name-hint")}
                      />
                      <ColorInput
                        label={t("portal-branding-primary-color")}
                        description={t("portal-branding-primary-color-description")}
                        placeholder="#6e5bff"
                        value={portalPrimaryColor}
                        format="hex"
                        withPicker
                        swatches={[
                          "#6e5bff",
                          "#667eea",
                          "#7c3aed",
                          "#0ea5e9",
                          "#10b981",
                          "#f59e0b",
                          "#ef4444",
                          "#ec4899",
                          "#111827",
                        ]}
                        onChange={setPortalPrimaryColor}
                        __clearable
                      />
                      <Switch
                        label={t("portal-branding-hide-powered-by")}
                        checked={portalHidePoweredBy}
                        onChange={(e) => {
                          setPortalHidePoweredBy(e.currentTarget.checked);
                        }}
                      />
                      {(tenant?.favicon_url || org.logo_url) && (
                        <Group gap="sm" align="center">
                          <Text size="sm" c="dimmed">
                            {t("portal-branding-favicon-preview")}
                          </Text>
                          <Image
                            src={`${API_URL}${tenant?.favicon_url || org.logo_url}?v=${logoCacheKey}`}
                            alt={t("portal-branding-favicon-preview")}
                            w={32}
                            h={32}
                            fit="contain"
                          />
                        </Group>
                      )}
                      <Button
                        onClick={handleSavePortalBranding}
                        loading={savingPortalBranding}
                        w="fit-content"
                      >
                        {t("portal-branding-save")}
                      </Button>
                    </Stack>
                  )}
                </Card>
                </Stack>
              </Tabs.Panel>

              {}
              <Tabs.Panel value="roles">
                <Card withBorder p="lg">
                  <Group justify="space-between" mb="md">
                    <Title order={4}>{t("roles")}</Title>
                    <Button
                      variant="default"
                      size="xs"
                      leftSection={<IconPlus size={14} />}
                      onClick={openCreateRole}
                    >
                      {t("create-role")}
                    </Button>
                  </Group>

                  {loadingRoles ? (
                    <Stack align="center" py="xl">
                      <Loader color="violet" size="sm" />
                    </Stack>
                  ) : roles.length === 0 ? (
                    <Text c="dimmed" ta="center" py="xl">
                      {t("no-roles-yet")}
                    </Text>
                  ) : (
                    <Stack gap="sm">
                      {roles.map((role) => (
                        <Card
                          key={role.id}
                          withBorder
                          p="sm"
                          style={{ background: "rgba(255,255,255,0.02)" }}
                        >
                          <Group justify="space-between" wrap="nowrap">
                            <Stack gap={2} style={{ minWidth: 0, flex: 1 }}>
                              <Text fw={500}>{role.name}</Text>
                              {role.description && (
                                <Text size="sm" c="dimmed">
                                  {role.description}
                                </Text>
                              )}
                              {role.capabilities?.length > 0 && (
                                <Group gap={4} mt={4}>
                                  {role.capabilities.map((c) => (
                                    <Tooltip
                                      key={c}
                                      label={t(`ff-${c}-desc`)}
                                      multiline
                                      w={250}
                                      withArrow
                                    >
                                      <Badge
                                        size="xs"
                                        variant="default"
                                        style={{ cursor: "help" }}
                                      >
                                        {t(`ff-${c}`)}
                                      </Badge>
                                    </Tooltip>
                                  ))}
                                </Group>
                              )}
                            </Stack>
                            <Group gap="xs" wrap="nowrap">
                              <Button
                                variant="default"
                                size="xs"
                                onClick={() => openEditRole(role)}
                              >
                                {t("edit")}
                              </Button>
                              <Button
                                variant="light"
                                color="red"
                                size="xs"
                                onClick={() => handleDeleteRole(role)}
                              >
                                {t("delete")}
                              </Button>
                            </Group>
                          </Group>
                        </Card>
                      ))}
                    </Stack>
                  )}
                </Card>
              </Tabs.Panel>

              {}
              <Tabs.Panel value="members">
                <Stack gap="md">
                  {}
                  <Card withBorder p="lg">
                    <Group justify="space-between" mb={showInviteLink ? "md" : 0}>
                      <Title order={4}>{t("invite-link")}</Title>
                      <Button
                        variant="default"
                        size="xs"
                        leftSection={<IconLink size={14} />}
                        onClick={() => setShowInviteLink(!showInviteLink)}
                      >
                        {showInviteLink
                          ? t("hide")
                          : t("generate-invite-link")}
                      </Button>
                    </Group>

                    {showInviteLink && (
                      <Stack gap="md">
                        <Text size="sm" c="dimmed">
                          {t("invite-link-description")}
                        </Text>
                        <Group gap="sm" align="end">
                          <TextInput
                            readOnly
                            value={inviteUrl}
                            style={{ flex: 1 }}
                            styles={{
                              input: { cursor: "text" },
                            }}
                          />
                          <Button
                            variant="default"
                            leftSection={<IconCopy size={16} />}
                            onClick={copyInviteLink}
                          >
                            {t("copy")}
                          </Button>
                        </Group>
                        <Divider />
                        <Group justify="center">
                          <QRCodeDisplay url={inviteUrl} size={180} />
                        </Group>
                      </Stack>
                    )}
                  </Card>

                  {}
                  <Card withBorder p="lg">
                    <Group justify="space-between" mb="md">
                      <Title order={4}>{t("pending-invitations")}</Title>
                    </Group>
                    {loadingInvites ? (
                      <Stack align="center" py="sm">
                        <Loader color="violet" size="sm" />
                      </Stack>
                    ) : invites.filter((i) => i.status === "pending").length === 0 ? (
                      <Text size="sm" c="dimmed">
                        {t("no-pending-invitations")}
                      </Text>
                    ) : (
                      <Stack gap="sm">
                        {invites
                          .filter((i) => i.status === "pending")
                          .map((inv) => (
                            <Card key={inv.id} withBorder p="sm" style={{ background: "rgba(255,255,255,0.02)" }}>
                              <Group justify="space-between" wrap="nowrap" gap="sm">
                                <Stack gap={2} style={{ minWidth: 0, flex: 1 }}>
                                  <Text fw={500} truncate>
                                    {inv.email}
                                  </Text>
                                  <Text size="xs" c="dimmed">
                                    {`${t("invite-expires")}: ${new Date(inv.invite_expires_at).toLocaleString()}`}
                                    {inv.role_name ? ` · ${t("role")}: ${inv.role_name}` : ""}
                                  </Text>
                                </Stack>
                                <Group gap="xs" wrap="nowrap">
                                  <Button
                                    variant="default"
                                    size="xs"
                                    onClick={() => openManualAccept(inv)}
                                  >
                                    {t("accept-invite-manually")}
                                  </Button>
                                  <Button
                                    variant="light"
                                    color="red"
                                    size="xs"
                                    onClick={() => handleRevokeInvite(inv)}
                                  >
                                    {t("cancel-invite")}
                                  </Button>
                                </Group>
                              </Group>
                            </Card>
                          ))}
                      </Stack>
                    )}
                  </Card>

                  {}
                  <Card withBorder p="lg">
                    <Group justify="space-between" mb="md">
                      <Title order={4}>{t("members")}</Title>
                      <Button
                        size="xs"
                        leftSection={<IconPlus size={14} />}
                        onClick={() => setCreateMemberOpened(true)}
                      >
                        {t("invite-member")}
                      </Button>
                    </Group>

                    <Tabs value={memberTab} onChange={(v) => setMemberTab(v as typeof memberTab)} mb="sm">
                      <Tabs.List>
                        <Tabs.Tab value="active">{t("members-tab-active")}</Tabs.Tab>
                        <Tabs.Tab value="inactive">{t("members-tab-inactive")}</Tabs.Tab>
                        <Tabs.Tab value="expired">{t("members-tab-expired")}</Tabs.Tab>
                      </Tabs.List>
                    </Tabs>

                    {loadingMembers ? (
                      <Stack align="center" py="xl">
                        <Loader color="violet" size="sm" />
                      </Stack>
                    ) : members.filter((m) => {
                        if (memberTab === "expired") return isExpired(m);
                        if (memberTab === "inactive") return !isExpired(m) && m.is_active === false;
                        return !isExpired(m) && m.is_active !== false;
                      }).length === 0 ? (
                      <Text c="dimmed" ta="center" py="xl">
                        {t("no-members-yet")}
                      </Text>
                    ) : (
                      <Stack gap="sm">
                        {members
                          .filter((m) => {
                            if (memberTab === "expired") return isExpired(m);
                            if (memberTab === "inactive") return !isExpired(m) && m.is_active === false;
                            return !isExpired(m) && m.is_active !== false;
                          })
                          .map((m) => (
                          <Card
                            key={m.id}
                            withBorder
                            p="sm"
                            style={{
                              background: "rgba(255,255,255,0.02)",
                              opacity: m.is_active === false || isExpired(m) ? 0.55 : 1,
                            }}
                          >
                            <Group
                              justify="space-between"
                              wrap="nowrap"
                              gap="sm"
                            >
                              <Stack gap={2} style={{ minWidth: 0, flex: 1 }}>
                                <Group gap="xs">
                                  <Text fw={500} truncate>
                                    {m.profile_name ||
                                      m.username ||
                                      m.email ||
                                      String(m.id)}
                                  </Text>
                                  {m.is_active === false && (
                                    <Badge color="gray" size="xs" variant="outline">
                                      {t("deactivated")}
                                    </Badge>
                                  )}
                                  {isExpired(m) && (
                                    <Badge color="red" size="xs" variant="outline">
                                      {t("expired")}
                                    </Badge>
                                  )}
                                  {!isExpired(m) && m.expires_at && (() => {
                                    const hoursLeft = (new Date(m.expires_at).getTime() - Date.now()) / 3600000;
                                    return hoursLeft < 24 ? (
                                      <Badge color="yellow" size="xs" variant="outline">
                                        {t("expires-soon")}
                                      </Badge>
                                    ) : null;
                                  })()}
                                </Group>
                                <Text size="sm" c="dimmed" truncate>
                                  {m.email}
                                </Text>
                                {!!m.phone_numbers?.length && (
                                  <Text size="xs" c="dimmed" truncate>
                                    {m.phone_numbers
                                      .map(
                                        (phone) =>
                                          `+${phone.country_code} ${phone.number}`
                                      )
                                      .join(", ")}
                                  </Text>
                                )}
                                {m.expires_at && (
                                  <Text size="xs" c="dimmed">
                                    {isExpired(m) ? t("expired") : t("expires")}: {new Date(m.expires_at).toLocaleString()}
                                  </Text>
                                )}
                              </Stack>
                              <Group gap="xs" wrap="nowrap" align="center">
                                {m.is_owner && (
                                  <Badge color="violet" size="sm">
                                    {t("owner")}
                                  </Badge>
                                )}
                                {!m.is_owner && (
                                  <>
                                    <NativeSelect
                                      size="xs"
                                      value={m.current_role?.id ?? ""}
                                      onChange={(e) => {
                                        const v = e.currentTarget.value;
                                        handleAssignRole(m.id, v || null);
                                      }}
                                      disabled={
                                        assigningUserId === m.id ||
                                        m.is_active === false
                                      }
                                      data={[
                                        {
                                          value: "",
                                          label: `— ${t("no-role")} —`,
                                        },
                                        ...roles.map((r) => ({
                                          value: r.id,
                                          label: r.name,
                                        })),
                                      ]}
                                      style={{ minWidth: 130 }}
                                    />
                                    <ActionIcon
                                      variant="subtle"
                                      color="blue"
                                      size="sm"
                                      title={t("edit-member")}
                                      onClick={() => openEditMember(m)}
                                    >
                                      <IconEdit size={16} />
                                    </ActionIcon>
                                    <ActionIcon
                                      variant="subtle"
                                      color={
                                        m.is_active === false
                                          ? "green"
                                          : "yellow"
                                      }
                                      size="sm"
                                      title={
                                        m.is_active === false
                                          ? t("reactivate")
                                          : t("deactivate")
                                      }
                                      onClick={() =>
                                        openMemberAction(
                                          m,
                                          m.is_active === false
                                            ? "reactivate"
                                            : "deactivate"
                                        )
                                      }
                                    >
                                      {m.is_active === false ? (
                                        <IconPlayerPlay size={16} />
                                      ) : (
                                        <IconPlayerPause size={16} />
                                      )}
                                    </ActionIcon>
                                    <ActionIcon
                                      variant="subtle"
                                      color="red"
                                      size="sm"
                                      title={t("remove-member")}
                                      onClick={() =>
                                        openMemberAction(m, "remove")
                                      }
                                    >
                                      <IconTrash size={16} />
                                    </ActionIcon>
                                  </>
                                )}
                              </Group>
                            </Group>
                          </Card>
                        ))}
                      </Stack>
                    )}
                  </Card>
                </Stack>
              </Tabs.Panel>

              {}
              <Tabs.Panel value="billing">
                <Stack gap="md">
                  {loadingBilling ? (
                    <Loader size="sm" />
                  ) : !billing ? (
                    <Text c="dimmed" size="sm">{t("no-billing-info")}</Text>
                  ) : (
                    <>
                      {}
                      <Card withBorder p="lg">
                        <Group justify="space-between" mb="md">
                          <Title order={4}>{t("subscription")}</Title>
                          {billing.subscription && (
                            <Badge
                              color={
                                billing.subscription.status === "active" ? "green"
                                : billing.subscription.status === "trial" ? "blue"
                                : billing.subscription.status === "expired" ? "red"
                                : billing.subscription.status === "pending_payment" ? "orange"
                                : "gray"
                              }
                              variant="light"
                              size="lg"
                            >
                              {billing.subscription.status.replace("_", " ")}
                            </Badge>
                          )}
                        </Group>

                        {!billing.subscription ? (
                          <Text c="dimmed" size="sm">{t("no-subscription")}</Text>
                        ) : (
                          <Stack gap="xs">
                            <Group gap="xs">
                              <Text size="sm" fw={600} w={160}>{t("plan")}</Text>
                              <Text size="sm">{billing.subscription.plan.display_name}</Text>
                            </Group>
                            <Group gap="xs">
                              <Text size="sm" fw={600} w={160}>{t("payment-method")}</Text>
                              <Badge variant="outline" size="sm">
                                {billing.subscription.payment_method}
                              </Badge>
                            </Group>
                            <Group gap="xs">
                              <Text size="sm" fw={600} w={160}>{t("price")}</Text>
                              <Text size="sm">{renderSubscriptionPrice(billing.subscription)}</Text>
                            </Group>
                            {billing.subscription.end_date && (
                              <Group gap="xs">
                                <Text size="sm" fw={600} w={160}>{t("expires")}</Text>
                                <Text size="sm">
                                  {new Date(billing.subscription.end_date).toLocaleDateString()}
                                </Text>
                              </Group>
                            )}
                            {billing.subscription.cancel_at_period_end && (
                              <Group gap="xs" align="center" mt={4}>
                                <Badge color="yellow" variant="light">
                                  {t("subscription-cancel-scheduled")}
                                </Badge>
                                <Text size="sm" c="dimmed">
                                  {t("subscription-cancel-scheduled-desc", {
                                    date: billing.subscription.cancel_at
                                      ? new Date(billing.subscription.cancel_at).toLocaleDateString()
                                      : (billing.subscription.end_date
                                          ? new Date(billing.subscription.end_date).toLocaleDateString()
                                          : "-"),
                                  })}
                                </Text>
                              </Group>
                            )}
                            {billing.subscription.payment_method === "stripe" && billing.subscription.is_active && (
                              <Group mt="sm">
                                <Button
                                  variant="default"
                                  onClick={handleManageSubscription}
                                  loading={billingPortalLoading}
                                >
                                  {billingPortalLoading
                                    ? t("redirecting-to-stripe")
                                    : t("manage-subscription")}
                                </Button>
                                {billing.subscription.cancel_at_period_end && (
                                  <Button
                                    variant="light"
                                    color="green"
                                    onClick={handleReactivateSubscription}
                                    loading={reactivatingSubscription}
                                  >
                                    {t("reactivate-subscription")}
                                  </Button>
                                )}
                              </Group>
                            )}
                          </Stack>
                        )}
                      </Card>

                      {}
                      <Card withBorder p="lg">
                        <Title order={4} mb="md">{t("credits")}</Title>

                        {!billing.wallet ? (
                          <Text c="dimmed" size="sm">{t("no-wallet")}</Text>
                        ) : (
                          <Stack gap="sm">
                            <Group justify="space-between" align="flex-end">
                              <Stack gap={2}>
                                <Text size="xs" c="dimmed">{t("available-balance")}</Text>
                                <Text size="xl" fw={700}>
                                  ${billing.wallet.balance_usd} USD
                                </Text>
                                <Text size="xs" c="dimmed">
                                  {parseFloat(billing.wallet.balance).toLocaleString(undefined, { maximumFractionDigits: 2 })} {billing.wallet.unit_name}
                                  {" · "}1 USD = {billing.wallet.one_usd_is.toLocaleString()} {billing.wallet.unit_name}
                                </Text>
                                <Text size="xs" c="dimmed">
                                  {t("wallet-breakdown-subscription")}: ${billing.wallet.subscription_balance_usd} USD
                                  {" · "}
                                  {t("wallet-breakdown-purchased")}: ${billing.wallet.purchased_balance_usd} USD
                                </Text>
                              </Stack>
                              {billing.subscription?.plan.credits_limit_usd && (
                                <Text size="sm" c="dimmed">
                                  / ${billing.subscription.plan.credits_limit_usd} USD {t("included")}
                                </Text>
                              )}
                            </Group>

                            {!billing.subscription?.is_active
                              && parseFloat(billing.wallet.purchased_balance_usd) > 0 && (
                              <Text size="sm" c="orange">
                                {t("purchased-locked-after-expiry", {
                                  usd: billing.wallet.purchased_balance_usd,
                                })}
                              </Text>
                            )}

                            {}
                            {billing.subscription?.plan.credits_limit_usd && (
                              <Box
                                style={{
                                  height: 8,
                                  borderRadius: 4,
                                  background: "var(--mantine-color-dark-4)",
                                  overflow: "hidden",
                                }}
                              >
                                <Box
                                  style={{
                                    height: "100%",
                                    borderRadius: 4,
                                    width: `${Math.min(
                                      100,
                                      (parseFloat(billing.wallet.subscription_balance_usd) /
                                        parseFloat(billing.subscription.plan.credits_limit_usd)) * 100
                                    )}%`,
                                    background: parseFloat(billing.wallet.subscription_balance_usd) /
                                      parseFloat(billing.subscription.plan.credits_limit_usd) < 0.2
                                      ? "var(--mantine-color-red-5)"
                                      : "var(--mantine-color-blue-5)",
                                    transition: "width 0.3s ease",
                                  }}
                                />
                              </Box>
                            )}
                          </Stack>
                        )}
                      </Card>

                      {}
                      {canSubscribeToStripePlan ? (
                        <>
                          <Title order={5} mt="sm">{t("choose-a-plan")}</Title>
                          <Group grow align="stretch">
                            {}
                            <Card withBorder p="lg" style={{ position: "relative" }}>
                              <Stack gap="xs">
                                <Group gap="xs">
                                  <IconCreditCard size={20} />
                                  <Text fw={700}>Organization</Text>
                                </Group>
                                <Text size="sm" c="dimmed">{t("plan-organization-desc")}</Text>
                                <Button
                                  mt="sm"
                                  fullWidth
                                  loading={checkoutLoading === "organization"}
                                  onClick={() => handleSubscribe("organization")}
                                >
                                  {checkoutLoading === "organization"
                                    ? t("redirecting-to-stripe")
                                    : t("subscribe-organization")}
                                </Button>
                              </Stack>
                            </Card>
                          </Group>
                        </>
                      ) : (
                        hasCustomSubscription && (
                          <Text size="sm" c="dimmed" mt="sm">
                            {t("choose-a-plan-disabled-custom-subscription")}
                          </Text>
                        )
                      )}

                      {}
                      <Card withBorder p="lg" mt="sm">
                        <Stack gap="sm">
                          <Title order={5}>{t("buy-credits-title")}</Title>
                          <Text size="sm" c="dimmed">
                            {canBuyCredits
                              ? t("buy-credits-desc")
                              : hasCustomSubscription
                                ? t("buy-credits-disabled-custom-subscription")
                                : t("buy-credits-disabled-no-subscription")}
                          </Text>

                          {}
                          <Group gap="xs">
                            {availableCreditPackages.map(({ amountUsd, creditsUsd }) => (
                              <Button
                                key={amountUsd}
                                size="xs"
                                variant={creditAmount === amountUsd ? "filled" : "outline"}
                                onClick={() => setCreditAmount(amountUsd)}
                                disabled={!canBuyCredits}
                              >
                                ${amountUsd}
                                {" · "}
                                ${creditsUsd} {t("credits")}
                              </Button>
                            ))}
                          </Group>

                          {canBuyCredits && billing?.wallet && (
                            <Text size="xs" c="dimmed">
                              {t("credits-after-purchase", {
                                units: (
                                  parseFloat(billing.wallet.purchased_balance) +
                                  (availableCreditPackages.find((pkg) => pkg.amountUsd === creditAmount)?.creditsUsd ?? 0) *
                                  billing.wallet.one_usd_is
                                ).toLocaleString(undefined, { maximumFractionDigits: 0 }),
                              })}
                            </Text>
                          )}

                          <Button
                            loading={buyingCredits}
                            onClick={handleBuyCredits}
                            leftSection={<IconCreditCard size={16} />}
                            disabled={!canBuyCredits}
                          >
                            {buyingCredits ? t("buy-credits-loading") : t("buy-credits-submit")}
                          </Button>
                        </Stack>
                      </Card>
                    </>
                  )}
                </Stack>
              </Tabs.Panel>

              <Tabs.Panel value="data">
                {org?.id ? (
                  <DataGovernanceTab organizationId={org.id} />
                ) : null}
              </Tabs.Panel>

              {canManageTags && (
                <Tabs.Panel value="tags">
                  <TagsTab />
                </Tabs.Panel>
              )}
            </Tabs>
          )}
        </Box>

      <Modal
        opened={roleModalOpened}
        onClose={() => {
          setRoleModalOpened(false);
          setEditingRole(null);
          setRoleForm({ name: "", description: "", capabilities: [] });
        }}
        title={editingRole ? t("edit-role") : t("create-role")}
        centered
      >
        <Stack gap="md">
          <TextInput
            label={t("role-name-placeholder")}
            value={roleForm.name}
            onChange={(e) =>
              setRoleForm({ ...roleForm, name: e.currentTarget.value })
            }
          />
          <Textarea
            label={t("role-description-placeholder")}
            value={roleForm.description}
            onChange={(e) =>
              setRoleForm({
                ...roleForm,
                description: e.currentTarget.value,
              })
            }
            autosize
            minRows={2}
          />
          <Stack gap="xs">
            <Text size="sm" c="dimmed">
              {t("capabilities")}
            </Text>
            {featureFlagNames.filter((f) => !f.organization_only).length ===
            0 ? (
              <Text size="sm" c="dimmed">
                {t("no-capabilities-available")}
              </Text>
            ) : (
              <Stack gap="xs">
                {featureFlagNames
                  .filter((f) => !f.organization_only)
                  .map((flag) => (
                    <Group key={flag.name} gap={6} wrap="nowrap">
                      <Checkbox
                        label={t(`ff-${flag.name}`)}
                        checked={roleForm.capabilities.includes(flag.name)}
                        onChange={(e) => {
                          const checked = e.currentTarget.checked;
                          setRoleForm((f) => ({
                            ...f,
                            capabilities: checked
                              ? [...f.capabilities, flag.name]
                              : f.capabilities.filter((c) => c !== flag.name),
                          }));
                        }}
                        styles={{ body: { alignItems: "center" } }}
                      />
                      <Tooltip
                        label={t(`ff-${flag.name}-desc`)}
                        multiline
                        w={260}
                        withArrow
                        position="right"
                      >
                        <ActionIcon
                          variant="subtle"
                          color="gray"
                          size={18}
                          radius="xl"
                          style={{ cursor: "help" }}
                        >
                          <IconQuestionMark size={12} />
                        </ActionIcon>
                      </Tooltip>
                    </Group>
                  ))}
              </Stack>
            )}
          </Stack>
          <Group>
            <Button onClick={handleSaveRole} flex={1}>
              {editingRole ? t("update") : t("create")}
            </Button>
            <Button
              variant="default"
              onClick={() => {
                setRoleModalOpened(false);
                setEditingRole(null);
                setRoleForm({ name: "", description: "", capabilities: [] });
              }}
            >
              {t("cancel")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      {}
      <Modal
        opened={!!memberAction}
        onClose={closeMemberAction}
        title={
          memberAction?.action === "remove"
            ? t("remove-member")
            : memberAction?.action === "deactivate"
              ? t("deactivate-member")
              : t("reactivate-member")
        }
        centered
        size="sm"
      >
        {memberAction && (
          <Stack gap="md">
            <Text size="sm">
              {memberAction.action === "remove"
                ? t("confirm-remove-member-description", {
                    name:
                      memberAction.member.profile_name ||
                      memberAction.member.username ||
                      memberAction.member.email,
                  })
                : memberAction.action === "deactivate"
                  ? t("confirm-deactivate-member-description", {
                      name:
                        memberAction.member.profile_name ||
                        memberAction.member.username ||
                        memberAction.member.email,
                    })
                  : t("confirm-reactivate-member-description", {
                      name:
                        memberAction.member.profile_name ||
                        memberAction.member.username ||
                        memberAction.member.email,
                    })}
            </Text>
            <Group justify="flex-end">
              <Button variant="default" onClick={closeMemberAction}>
                {t("cancel")}
              </Button>
              <Button
                color={memberAction.action === "remove" ? "red" : memberAction.action === "deactivate" ? "yellow" : "green"}
                loading={memberActionLoading}
                onClick={confirmMemberAction}
              >
                {memberAction.action === "remove"
                  ? t("remove")
                  : memberAction.action === "deactivate"
                    ? t("deactivate")
                    : t("reactivate")}
              </Button>
            </Group>
          </Stack>
        )}
      </Modal>

      {}
      <Modal
        opened={acceptInviteOpened}
        onClose={closeManualAccept}
        title={t("accept-invite-manually-title")}
        centered
      >
        <Stack gap="md">
          <Text size="sm">
            {t("accept-invite-manually-confirm")}
          </Text>
          {acceptingInvite ? (
            <Text size="sm" fw={500}>
              {acceptingInvite.email}
            </Text>
          ) : null}
          <Group justify="flex-end">
            <Button variant="default" onClick={closeManualAccept} disabled={acceptInviteLoading}>
              {t("cancel")}
            </Button>
            <Button onClick={handleAcceptInviteManually} loading={acceptInviteLoading}>
              {t("accept-invite-manually")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      {}
      <Modal
        opened={createMemberOpened}
        onClose={() => {
          setCreateMemberOpened(false);
          setCreateMemberForm(EMPTY_INVITE_FORM);
        }}
        title={t("invite-member")}
        centered
        size="lg"
      >
        <Stack gap="md">
          <TextInput
            label={t("email")}
            type="email"
            required
            value={createMemberForm.email}
            onChange={(e) => setCreateMemberForm({ ...createMemberForm, email: e.currentTarget.value })}
          />
          <TextInput
            label={t("name-optional")}
            value={createMemberForm.name}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setCreateMemberForm((prev) => ({ ...prev, name: val }));
            }}
          />
          <NativeSelect
            label={t("invite-org-role")}
            description={t("invite-org-role-hint")}
            value={createMemberForm.role_id}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setCreateMemberForm((prev) => ({ ...prev, role_id: val }));
            }}
            data={[
              { value: "", label: `— ${t("no-role")} —` },
              ...roles
                .filter((r) => r.enabled)
                .map((r) => ({ value: r.id, label: r.name })),
            ]}
          />
          <Textarea
            label={t("notes-bio-optional")}
            description={t("notes-bio-description")}
            value={createMemberForm.bio}
            onChange={(e) => setCreateMemberForm({ ...createMemberForm, bio: e.currentTarget.value })}
            autosize
            minRows={2}
          />
          <TextInput
            label={t("expires-at-optional")}
            type="datetime-local"
            value={createMemberForm.expires_at}
            onChange={(e) => setCreateMemberForm({ ...createMemberForm, expires_at: e.currentTarget.value })}
            description={t("expires-at-description")}
          />
          {welcomeLines.length > 0 && (
            <Checkbox
              label={t("send-welcome-message")}
              description={t("send-welcome-message-hint")}
              checked={createMemberForm.send_welcome_message}
              onChange={(e) => {
                const checked = e.currentTarget.checked;
                setCreateMemberForm((prev) => ({
                  ...prev,
                  send_welcome_message: checked,
                }));
              }}
            />
          )}
          {welcomeLines.length > 0 && createMemberForm.send_welcome_message && (
            <Stack gap="sm">
              <Stack gap="xs">
                {createMemberForm.welcome_phones.map((phone, index) => {
                  const dial = getDialCodeForIso(phone.iso);
                  return (
                    <Group key={index} gap="xs" wrap="nowrap" align="flex-end">
                      <PhoneCountrySelect
                        label={index === 0 ? t("phone-country") : undefined}
                        placeholder={t("phone-country-placeholder")}
                        data={PHONE_COUNTRY_OPTIONS}
                        nothingFoundMessage={t("phone-country-not-found")}
                        comboboxProps={{ withinPortal: true }}
                        value={phone.iso || null}
                        style={{ flex: 1, minWidth: 0 }}
                        onChange={(val) => {
                          setCreateMemberForm((prev) => {
                            const next = [...prev.welcome_phones];
                            const current = next[index];
                            if (!val) {
                              next[index] = { ...current, iso: "" };
                              return { ...prev, welcome_phones: next };
                            }
                            const normalized = normalizePhoneForWhatsapp(
                              getDialCodeForIso(val),
                              current.local
                            );
                            next[index] = { iso: val, local: normalized.number };
                            return { ...prev, welcome_phones: next };
                          });
                        }}
                      />
                      <TextInput
                        label={index === 0 ? t("phone-number") : undefined}
                        placeholder="5512345678"
                        description={dial ? `+${dial}` : undefined}
                        value={phone.local}
                        style={{ flex: 1, minWidth: 0 }}
                        onChange={(e) => {
                          const val = e.currentTarget.value.replace(/\D/g, "");
                          setCreateMemberForm((prev) => {
                            const next = [...prev.welcome_phones];
                            next[index] = { ...next[index], local: val };
                            return { ...prev, welcome_phones: next };
                          });
                        }}
                        onBlur={() => {
                          setCreateMemberForm((prev) => {
                            const next = [...prev.welcome_phones];
                            const current = next[index];
                            if (!current.iso) return prev;
                            const normalized = normalizePhoneForWhatsapp(
                              getDialCodeForIso(current.iso),
                              current.local
                            );
                            next[index] = {
                              iso: current.iso,
                              local: normalized.number,
                            };
                            return { ...prev, welcome_phones: next };
                          });
                        }}
                      />
                      {createMemberForm.welcome_phones.length > 1 && (
                        <ActionIcon
                          variant="subtle"
                          color="gray"
                          onClick={() =>
                            setCreateMemberForm((prev) => ({
                              ...prev,
                              welcome_phones: prev.welcome_phones.filter(
                                (_, i) => i !== index
                              ),
                            }))
                          }
                        >
                          <IconTrash size={16} />
                        </ActionIcon>
                      )}
                    </Group>
                  );
                })}
                <Button
                  variant="subtle"
                  color="gray"
                  size="xs"
                  leftSection={<IconPlus size={14} />}
                  onClick={() =>
                    setCreateMemberForm((prev) => ({
                      ...prev,
                      welcome_phones: [
                        ...prev.welcome_phones,
                        { ...EMPTY_WELCOME_PHONE },
                      ],
                    }))
                  }
                >
                  {t("add-welcome-phone")}
                </Button>
              </Stack>
              <Select
                label={t("welcome-line")}
                data={welcomeLines.map((line) => ({
                  value: String(line.id),
                  label: `${line.name || line.number} · ${line.agent?.name || ""}`,
                }))}
                value={createMemberForm.welcome_line_id || null}
                onChange={(value) =>
                  setCreateMemberForm((prev) => ({
                    ...prev,
                    welcome_line_id: value || "",
                  }))
                }
              />
              <Textarea
                label={t("welcome-help-text")}
                description={t("welcome-help-text-hint")}
                value={createMemberForm.welcome_help_text}
                onChange={(e) => {
                  const val = e.currentTarget.value;
                  setCreateMemberForm((prev) => ({
                    ...prev,
                    welcome_help_text: val,
                  }));
                }}
                autosize
                minRows={2}
              />
              {welcomeTemplate ? (
                <Stack gap="xs">
                  <Text size="sm" fw={500}>
                    {t("welcome-template-preview")}
                  </Text>
                  <WhatsappTemplatePreview
                    template={welcomeTemplate}
                    bodyValues={[
                      createMemberForm.name.trim() || "Maria",
                      org?.name || "",
                      selectedWelcomeLine?.agent?.name || "",
                      createMemberForm.welcome_help_text.trim(),
                    ]}
                  />
                </Stack>
              ) : null}
            </Stack>
          )}
          <Text size="xs" c="dimmed">
            {t("invite-member-email-hint")}
          </Text>
          <Group>
            <Button onClick={handleCreateMember} loading={createMemberLoading} flex={1}>
              {t("send-invite")}
            </Button>
            <Button
              variant="default"
              onClick={() => {
                setCreateMemberOpened(false);
                setCreateMemberForm(EMPTY_INVITE_FORM);
              }}
            >
              {t("cancel")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      {}
      <Modal
        opened={!!editingMember}
        onClose={() => setEditingMember(null)}
        title={`${t("edit-member")}: ${editingMember?.profile_name || editingMember?.username || ""}`}
        centered
      >
        {editingMember && (
          <Stack gap="md">
            <TextInput
              label={t("name")}
              value={editMemberForm.name}
              onChange={(e) => setEditMemberForm({ ...editMemberForm, name: e.currentTarget.value })}
            />
            <Textarea
              label={t("notes-bio")}
              description={t("notes-bio-description")}
              value={editMemberForm.bio}
              onChange={(e) => setEditMemberForm({ ...editMemberForm, bio: e.currentTarget.value })}
              autosize
              minRows={2}
            />
            <TextInput
              label={t("expires-at")}
              type="datetime-local"
              value={editMemberForm.expires_at}
              onChange={(e) => setEditMemberForm({ ...editMemberForm, expires_at: e.currentTarget.value })}
              description={t("expires-at-clear-description")}
            />
            <Stack gap="xs">
              <Text size="sm" fw={500}>
                {t("phone-numbers")}
              </Text>
              <Text size="xs" c="dimmed">
                {t("member-phone-hint")}
              </Text>
              {editMemberForm.phones.map((phone, index) => {
                const dial = getDialCodeForIso(phone.iso);
                return (
                  <Group key={index} gap="xs" wrap="nowrap" align="flex-end">
                    <PhoneCountrySelect
                      label={index === 0 ? t("phone-country") : undefined}
                      placeholder={t("phone-country-placeholder")}
                      data={PHONE_COUNTRY_OPTIONS}
                      nothingFoundMessage={t("phone-country-not-found")}
                      comboboxProps={{ withinPortal: true }}
                      value={phone.iso || null}
                      style={{ flex: 1, minWidth: 0 }}
                      onChange={(val) => {
                        setEditMemberForm((prev) => {
                          const next = [...prev.phones];
                          const current = next[index];
                          if (!val) {
                            next[index] = { ...current, iso: "" };
                            return { ...prev, phones: next };
                          }
                          const normalized = normalizePhoneForWhatsapp(
                            getDialCodeForIso(val),
                            current.local
                          );
                          next[index] = { iso: val, local: normalized.number };
                          return { ...prev, phones: next };
                        });
                      }}
                    />
                    <TextInput
                      label={index === 0 ? t("phone-number") : undefined}
                      placeholder="5512345678"
                      description={dial ? `+${dial}` : undefined}
                      value={phone.local}
                      style={{ flex: 1, minWidth: 0 }}
                      onChange={(e) => {
                        const val = e.currentTarget.value.replace(/\D/g, "");
                        setEditMemberForm((prev) => {
                          const next = [...prev.phones];
                          next[index] = { ...next[index], local: val };
                          return { ...prev, phones: next };
                        });
                      }}
                      onBlur={() => {
                        setEditMemberForm((prev) => {
                          const next = [...prev.phones];
                          const current = next[index];
                          if (!current.iso) return prev;
                          const normalized = normalizePhoneForWhatsapp(
                            getDialCodeForIso(current.iso),
                            current.local
                          );
                          next[index] = {
                            iso: current.iso,
                            local: normalized.number,
                          };
                          return { ...prev, phones: next };
                        });
                      }}
                    />
                    {editMemberForm.phones.length > 1 && (
                      <ActionIcon
                        variant="subtle"
                        color="gray"
                        onClick={() =>
                          setEditMemberForm((prev) => ({
                            ...prev,
                            phones: prev.phones.filter((_, i) => i !== index),
                          }))
                        }
                      >
                        <IconTrash size={16} />
                      </ActionIcon>
                    )}
                  </Group>
                );
              })}
              <Button
                variant="subtle"
                color="gray"
                size="xs"
                leftSection={<IconPlus size={14} />}
                onClick={() =>
                  setEditMemberForm((prev) => ({
                    ...prev,
                    phones: [...prev.phones, { ...EMPTY_WELCOME_PHONE }],
                  }))
                }
              >
                {t("add-welcome-phone")}
              </Button>
            </Stack>
            <Group>
              <Button onClick={handleEditMember} loading={editMemberLoading} flex={1}>
                {t("save")}
              </Button>
              <Button variant="default" onClick={() => setEditingMember(null)}>
                {t("cancel")}
              </Button>
            </Group>
          </Stack>
        )}
      </Modal>

    </AppPage>
  );
}

const LogoPreview = ({ file }: { file: File }) => {
  const [src, setSrc] = useState<string>("");
  useEffect(() => {
    const url = URL.createObjectURL(file);
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return <Image src={src} alt="Preview" radius="sm" w={64} h={64} fit="cover" />;
};
