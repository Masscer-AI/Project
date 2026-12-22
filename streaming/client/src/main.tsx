import React, { useEffect, useMemo, useState } from "react";
import ReactDOM from "react-dom/client";
import { createBrowserRouter, Navigate, redirect, RouterProvider } from "react-router-dom";
import '@mantine/core/styles.css';
import '@mantine/dates/styles.css';
import { MantineProvider } from '@mantine/core';
import { GoogleOAuthProvider } from "@react-oauth/google";
import { useStore } from "./modules/store";
import { hasGoogleOAuthClientId, VITE_GOOGLE_CLIENT_ID } from "./modules/googleEnv";
import { getTenantConfig } from "./modules/apiCalls";
import {
  applyTenantBranding,
  buildMantineTheme,
  resolveTenantBranding,
} from "./utils/tenantTheme";

import Root from "./routes/root/page.tsx";

import { chatLoader } from "./routes/chat/loader.ts";
import { homeLoader } from "./routes/home/loader.ts";
import { rootLoader } from "./routes/root/loader.ts";
import { complianceLoader } from "./routes/compliance/loader.ts";
import ComplianceHubPage from "./routes/compliance/page.tsx";
import OfficialListPage from "./routes/compliance/OfficialListPage.tsx";
import ComplianceEntityPage from "./routes/compliance/EntityPage.tsx";
import PldInviteAcceptPage from "./routes/pld/invite/page.tsx";
import MyPldExpedientePage from "./routes/pld/expediente/page.tsx";
import NoRolePage from "./routes/no-role/page.tsx";
import HomeRedirectPage from "./routes/home/page.tsx";
import "./index.css";
import Signup from "./routes/signup/page.tsx";
import ChatView from "./routes/chat/page.tsx";
import Layout from "./routes/Layout.tsx";
import Login from "./routes/login/page.tsx";
import ForgotPassword from "./routes/forgot-password/page.tsx";
import ResetPassword from "./routes/reset-password/page.tsx";
import AuthCallback from "./routes/auth/callback/page.tsx";
import AuthGoogleBridge from "./routes/auth/google/page.tsx";

import Whatsapp from "./routes/whatsapp/page.tsx";
import WhatsappLineDetail from "./routes/whatsapp/detail/page.tsx";
import WorkflowsPage from "./routes/workflows/page.tsx";
import Share from "./routes/shares/page.tsx";
import { sharesLoader } from "./routes/shares/loader.ts";
import SignaturePage from "./routes/esign/page.tsx";
import { signatureRequestLoader } from "./routes/esign/loader.ts";
import FileSharePage from "./routes/file-share/page.tsx";
import { fileShareLoader } from "./routes/file-share/loader.ts";
import { ErrorPage } from "./routes/error/Page.tsx";
import { NotFoundPage } from "./routes/not-found/Page.tsx";
import { NotificationListener } from "./components/NotificationListener/NotificationListener.tsx";
import { ConversationTakeoverListener } from "./components/ConversationTakeoverListener/ConversationTakeoverListener.tsx";
import DashboardPage from "./routes/dashboard/page.tsx";
import AlertsHubPage from "./routes/alerts/page.tsx";
import NotificationsPage from "./routes/notifications/page.tsx";
import OrganizationPage from "./routes/organization/page.tsx";
import KnowledgeBasePage from "./routes/knowledge-base/page.tsx";
import ListDetailPage from "./routes/knowledge-base/ListDetailPage.tsx";
import GenerationToolsPage from "./routes/generation-tools/page.tsx";
import ChatWidgetsPage from "./routes/chat-widgets/page.tsx";
import { ProtectedRoute } from "./components/ProtectedRoute/ProtectedRoute.tsx";
import SettingsPage from "./routes/settings/page.tsx";
import IntegrationsPage from "./routes/integrations/page.tsx";
import ScheduledTasksPage from "./routes/scheduled-tasks/page.tsx";
import GalleryPage from "./routes/gallery/page.tsx";
import ConversationsPage from "./routes/conversations/page.tsx";
import PrivacyPolicyPage from "./routes/legal/privacy/page.tsx";
import TermsOfServicePage from "./routes/legal/terms/page.tsx";
import OAuthConsentPage from "./routes/oauth/consent/page.tsx";
import { ForceDarkColorScheme } from "./components/ForceDarkColorScheme/ForceDarkColorScheme.tsx";

const router = createBrowserRouter([
  {
    path: "/",
    element: <Layout />,
    errorElement: <ErrorPage />,
    children: [
      {
        element: <ForceDarkColorScheme />,
        children: [
          {
            path: "/",
            element: <Root />,
            loader: rootLoader,
          },
          {
            path: "/signup",
            element: <Signup />,
          },
          {
            path: "/login",
            element: <Login />,
          },
          {
            path: "/forgot-password",
            element: <ForgotPassword />,
          },
          {
            path: "/reset-password",
            element: <ResetPassword />,
          },
          {
            path: "/auth/callback",
            element: <AuthCallback />,
          },
          {
            path: "/auth/google",
            element: <AuthGoogleBridge />,
          },
        ],
      },
      {
        path: "/home",
        element: <HomeRedirectPage />,
        loader: homeLoader,
      },
      {
        path: "/chat",
        element: (
          <ProtectedRoute featureFlag="can-use-chat" deniedRedirect="/home">
            <>
              <ChatView />
              <NotificationListener />
              <ConversationTakeoverListener />
            </>
          </ProtectedRoute>
        ),
        loader: chatLoader,
      },
      {
        path: "/compliance",
        element: (
          <ProtectedRoute featureFlag="organization-compliance-access" deniedRedirect="/home">
            <ComplianceHubPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/compliance/entities/:entityId",
        element: (
          <ProtectedRoute featureFlag="organization-compliance-access" deniedRedirect="/home">
            <ComplianceEntityPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/compliance/lists/:listSlug",
        element: (
          <ProtectedRoute featureFlag="organization-compliance-access" deniedRedirect="/home">
            <OfficialListPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/compliance/chat",
        element: (
          <ProtectedRoute featureFlag="organization-compliance-access" deniedRedirect="/home">
            <>
              <ChatView />
              <NotificationListener />
              <ConversationTakeoverListener />
            </>
          </ProtectedRoute>
        ),
        loader: complianceLoader,
      },
      {
        path: "/no-role",
        element: (
          <ProtectedRoute>
            <NoRolePage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/pld/invite",
        element: <PldInviteAcceptPage />,
      },
      {
        path: "/pld/expediente",
        element: (
          <ProtectedRoute deniedRedirect="/pld/expediente">
            <MyPldExpedientePage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/whatsapp",
        element: (
          <ProtectedRoute featureFlag="whatsapp-numbers-management">
            <Whatsapp />
          </ProtectedRoute>
        ),
      },
      {
        path: "/whatsapp/:wsNumberId",
        element: (
          <ProtectedRoute featureFlag="whatsapp-numbers-management">
            <WhatsappLineDetail />
          </ProtectedRoute>
        ),
      },
      {
        path: "/workflows",
        element: (
          <ProtectedRoute>
            <WorkflowsPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/s",
        element: <Share />,
        loader: sharesLoader,
      },
      {
        path: "/esign/sign/:signatureRequestId",
        element: <SignaturePage />,
        loader: signatureRequestLoader,
      },
      {
        path: "/d/:shareId",
        element: <FileSharePage />,
        loader: fileShareLoader,
      },
      {
        path: "/dashboard",
        element: (
          <ProtectedRoute>
            <DashboardPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/dashboard/alerts",
        loader: ({ request }) => redirect(`/alerts${new URL(request.url).search}`),
      },
      {
        path: "/alerts",
        element: (
          <ProtectedRoute>
            <AlertsHubPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/notifications",
        element: (
          <ProtectedRoute>
            <NotificationsPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/organization",
        element: (
          <ProtectedRoute>
            <OrganizationPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/knowledge-base",
        element: (
          <ProtectedRoute featureFlag="train-agents">
            <KnowledgeBasePage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/knowledge-base/lists/:listId",
        element: (
          <ProtectedRoute featureFlag="train-agents">
            <ListDetailPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/generation-tools",
        element: (
          <ProtectedRoute featureFlag="audio-tools">
            <GenerationToolsPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/chat-widgets",
        element: (
          <ProtectedRoute featureFlag="chat-widgets-management">
            <ChatWidgetsPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/settings",
        element: (
          <ProtectedRoute featureFlag="can-edit-preferences">
            <SettingsPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/privacy",
        element: <PrivacyPolicyPage />,
      },
      {
        path: "/terms",
        element: <TermsOfServicePage />,
      },
      {
        path: "/oauth/consent",
        element: <OAuthConsentPage />,
      },
      {
        path: "/integrations",
        element: (
          <ProtectedRoute featureFlag="can-manage-integrations">
            <IntegrationsPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/scheduled-tasks",
        element: (
          <ProtectedRoute featureFlag="can-use-chat" deniedRedirect="/home">
            <ScheduledTasksPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/gallery",
        element: (
          <ProtectedRoute featureFlag="can-use-chat" deniedRedirect="/home">
            <GalleryPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/conversations",
        element: (
          <ProtectedRoute featureFlag="can-use-chat" deniedRedirect="/home">
            <ConversationsPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "/settings/integrations",
        element: <Navigate to="/integrations" replace />,
      },
      {
        path: "*",
        element: <NotFoundPage />,
      },
    ],
  },
]);

function App() {
  const { userTheme, tenantBranding, pageBranding, setTenantBranding, user } = useStore((s) => ({
    userTheme: s.userPreferences.theme,
    tenantBranding: s.tenantBranding,
    pageBranding: s.pageBranding,
    setTenantBranding: s.setTenantBranding,
    user: s.user,
  }));
  const [systemDark, setSystemDark] = useState(
    window.matchMedia("(prefers-color-scheme: dark)").matches
  );

  useEffect(() => {
    getTenantConfig()
      .then((config) => {
        setTenantBranding(resolveTenantBranding(config));
      })
      .catch(() => {
        setTenantBranding(null);
      });
  }, [setTenantBranding, user?.id]);

  const branding = pageBranding ?? tenantBranding;

  useEffect(() => {
    applyTenantBranding(branding ?? undefined);
  }, [branding]);

  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const handler = (e: MediaQueryListEvent) => setSystemDark(e.matches);
    mq.addEventListener("change", handler);
    return () => mq.removeEventListener("change", handler);
  }, []);

  const colorScheme: "light" | "dark" =
    userTheme === "system"
      ? systemDark
        ? "dark"
        : "light"
      : (userTheme as "light" | "dark") || "dark";

  const theme = useMemo(
    () => buildMantineTheme(branding),
    [branding]
  );

  return (
    <MantineProvider theme={theme} forceColorScheme={colorScheme}>
      <RouterProvider router={router} />
    </MantineProvider>
  );
}

const rootTree = hasGoogleOAuthClientId ? (
  <GoogleOAuthProvider clientId={VITE_GOOGLE_CLIENT_ID}>
    <App />
  </GoogleOAuthProvider>
) : (
  <App />
);

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>{rootTree}</React.StrictMode>
);
