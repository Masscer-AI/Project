import React, { useEffect } from "react";
import { Outlet } from "react-router-dom";
import { I18nextProvider } from "react-i18next";
import i18n from "../i18next";
import { Toaster } from "react-hot-toast";
import { Themer } from "../components/Themer/Themer";
import { PermissionsCacheListener } from "../components/PermissionsCacheListener/PermissionsCacheListener";
import { InAppNotificationListener } from "../components/InAppNotificationListener/InAppNotificationListener";
import { OrganizationSubscriptionBanner } from "../components/OrganizationSubscriptionBanner/OrganizationSubscriptionBanner";
import { AssignmentsPanel } from "../components/AssignmentsPanel/AssignmentsPanel";
import { AgentTaskListener } from "../components/AgentTaskListener/AgentTaskListener";
import { LiveVoice } from "../components/LiveVoice/LiveVoice";
import { useStore } from "../modules/store";
import { getUser } from "../modules/apiCalls";
import { TUserData } from "../types/chatTypes";

const Layout: React.FC = () => {
  const { user, setUser } = useStore((s) => ({
    user: s.user,
    setUser: s.setUser,
  }));

  useEffect(() => {
    if (user) return;
    const token = localStorage.getItem("token");
    if (!token) return;
    getUser()
      .then((u) => setUser(u as TUserData))
      .catch(() => {
      });
  }, [user, setUser]);

  return (
    <I18nextProvider i18n={i18n}>
      <Toaster />
      <Themer />
      <PermissionsCacheListener />
      <InAppNotificationListener />
      <OrganizationSubscriptionBanner />
      <AgentTaskListener />
      <Outlet />
      <AssignmentsPanel floating />
      {user && <LiveVoice />}
    </I18nextProvider>
  );
};

export default Layout;
