import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link, Navigate, Outlet, useNavigate } from "@tanstack/react-router";
import {
  ArrowLeft,
  Bell,
  BookMarked,
  BookOpen,
  CalendarDays,
  ClipboardList,
  Clock,
  DatabaseBackup,
  Files,
  Flag,
  FolderSync,
  KeyRound,
  LayoutDashboard,
  Link2,
  ListChecks,
  ListTodo,
  LogOut,
  MessageSquareHeart,
  Puzzle,
  ScrollText,
  Settings,
  ShieldAlert,
  SlidersHorizontal,
  Trophy,
  Users,
  UsersRound,
} from "lucide-react";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import { AdminLinksNav } from "@/components/admin-links-nav";
import { BetaBadge } from "@/components/beta-badge";
import { LanguageSwitcher } from "@/components/language-switcher";
import { MiddleTruncate } from "@/components/middle-truncate";
import { NavSheet } from "@/components/nav-sheet";
import { NotificationToastListener } from "@/components/notification-toast-listener";
import { PluginNavLinks, usePluginPages } from "@/components/plugin-nav";
import { ThemeToggle } from "@/components/theme-toggle";
import { type AdminStats, getAdminStats } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useBranding, useWithoutCustomCss } from "@/lib/branding";
import { bootstrapPlugins } from "@/lib/plugins";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/admin/_admin")({
  beforeLoad: () => {
    void bootstrapPlugins("admin");
  },
  component: AdminLayout,
});

type NavItem = {
  to: string;
  label: string;
  icon: React.ElementType;
  exact?: boolean;
  beta?: boolean;
};
type NavSection = {
  id: "overview" | "audit" | "manage" | "system" | "plugins";
  items: NavItem[];
};

const NAV_SECTIONS: NavSection[] = [
  {
    id: "overview",
    items: [
      {
        to: "/admin",
        label: "admin.nav.dashboard",
        icon: LayoutDashboard,
        exact: true,
      },
      { to: "/admin/scoreboard", label: "admin.nav.scoreboard", icon: Trophy },
      {
        to: "/admin/score-adjustments",
        label: "admin.nav.score_adjustments",
        icon: SlidersHorizontal,
      },
      {
        to: "/admin/submissions",
        label: "admin.nav.submissions",
        icon: ClipboardList,
      },
      {
        to: "/admin/feedback",
        label: "admin.nav.feedback",
        icon: MessageSquareHeart,
      },
    ],
  },
  {
    id: "audit",
    items: [
      { to: "/admin/events", label: "admin.nav.events", icon: CalendarDays },
      {
        to: "/admin/security",
        label: "admin.nav.security",
        icon: ShieldAlert,
        beta: true,
      },
    ],
  },
  {
    id: "manage",
    items: [
      { to: "/admin/challenges", label: "admin.nav.challenges", icon: Flag },
      { to: "/admin/users", label: "admin.nav.users", icon: Users },
      { to: "/admin/teams", label: "admin.nav.teams", icon: UsersRound },
      {
        to: "/admin/custom-fields",
        label: "admin.nav.custom_fields",
        icon: ListChecks,
      },
      { to: "/admin/files", label: "admin.nav.files", icon: Files },
      { to: "/admin/pages", label: "admin.nav.pages", icon: ScrollText },
      { to: "/admin/links", label: "admin.nav.links", icon: Link2 },
      { to: "/admin/scheduler", label: "admin.nav.scheduler", icon: Clock },
      {
        to: "/admin/notifications",
        label: "admin.nav.notifications",
        icon: Bell,
      },
    ],
  },
  {
    id: "system",
    items: [
      { to: "/admin/plugins", label: "admin.nav.plugins", icon: Puzzle, exact: true },
      { to: "/admin/tasks", label: "admin.nav.tasks", icon: ListTodo },
      { to: "/admin/backups", label: "admin.nav.backups", icon: DatabaseBackup, beta: true },
      { to: "/admin/bundle", label: "admin.nav.bundle", icon: FolderSync, beta: true },
      {
        to: "/admin/oauth-providers",
        label: "admin.nav.oauth_providers",
        icon: KeyRound,
      },
      {
        to: "/admin/oauth-clients",
        label: "admin.nav.oauth_clients",
        icon: KeyRound,
      },
      { to: "/admin/settings", label: "admin.nav.settings", icon: Settings },
    ],
  },
  { id: "plugins", items: [] },
];

const ACTIVE_CLS = "bg-background font-medium shadow-sm text-foreground";
const INACTIVE_CLS = "text-muted-foreground hover:bg-background/60 hover:text-foreground";
const BASE_CLS = "flex items-center gap-2 rounded-md px-2 py-1.5 text-sm transition-colors";

function AdminLayout() {
  const { t } = useTranslation();
  const { user, isLoading: authLoading } = useAuth();
  const isAdmin = user?.role === "admin";
  useWithoutCustomCss();

  const { data: stats } = useQuery<AdminStats>({
    queryKey: ["admin", "stats", "global"],
    queryFn: getAdminStats,
    staleTime: 30 * 60 * 1000,
    enabled: isAdmin,
  });
  const version = stats?.version;

  useEffect(() => {
    if (!version?.update_available) return;
    toast.info(t("admin.version.update_available"), {
      description: t("admin.version.update_message", { version: version.latest }),
      action: version.release_url
        ? {
            label: t("admin.version.view_release"),
            onClick: () => window.open(version.release_url ?? undefined, "_blank"),
          }
        : undefined,
      duration: Infinity,
    });
  }, [version, t]);

  if (authLoading) return null;
  if (!user) return <Navigate to="/login" />;
  if (!isAdmin) return <Navigate to="/" replace />;

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col overflow-hidden border-r bg-muted/40 lg:flex">
        <AdminSidebar version={version} />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <MobileTopBar version={version} />
        <Outlet />
      </div>

      <NotificationToastListener />
    </div>
  );
}

/** Brand row shared by the sidebar and the mobile top bar. */
function AdminBrand({ className }: { className?: string }) {
  const { t } = useTranslation();
  const { name, logoUrl } = useBranding();
  return (
    <div className={cn("flex h-14 items-center gap-2 border-b px-4", className)}>
      {logoUrl ? (
        <img src={logoUrl} alt={name} className="h-6 max-w-28 object-contain shrink-0" />
      ) : (
        <MiddleTruncate text={name} className="font-bold tracking-tight" />
      )}
      <span className="ml-auto rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold text-primary uppercase tracking-wider shrink-0">
        {t("admin.nav.badge", { defaultValue: "Admin" })}
      </span>
    </div>
  );
}

/** Sticky bar with the drawer trigger, shown below the `lg` breakpoint. */
function MobileTopBar({ version }: { version?: AdminStats["version"] }) {
  return (
    <div className="sticky top-0 z-40 flex items-center border-b bg-background/95 pl-2 backdrop-blur lg:hidden">
      <NavSheet side="left" className="w-64 overflow-hidden bg-muted" titleClassName="sr-only">
        <AdminSidebar version={version} brandClassName="pr-10" />
      </NavSheet>
      <AdminBrand className="flex-1 border-b-0 pl-2" />
    </div>
  );
}

/** Brand, navigation sections and account footer of the admin panel. */
function AdminSidebar({
  version,
  brandClassName,
}: {
  version?: AdminStats["version"];
  brandClassName?: string;
}) {
  const { t } = useTranslation();
  const { logout } = useAuth();
  const navigate = useNavigate();
  const pluginPages = usePluginPages("admin");

  return (
    <>
      <AdminBrand className={brandClassName} />

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-4">
        {NAV_SECTIONS.map(({ id, items }) => {
          const pages = pluginPages.filter((p) => p.section === id);
          if (items.length === 0 && pages.length === 0) return null;
          return (
            <div key={id}>
              <p className="mb-1 px-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground/60">
                {t(`admin.nav.section.${id}`)}
              </p>
              <div className="space-y-0.5">
                {items.map(({ to, label, icon: Icon, exact, beta }) => (
                  <Link
                    key={to}
                    to={to}
                    activeOptions={{ exact }}
                    activeProps={{ className: `${BASE_CLS} ${ACTIVE_CLS}` }}
                    inactiveProps={{ className: `${BASE_CLS} ${INACTIVE_CLS}` }}
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    {t(label)}
                    {beta && <BetaBadge />}
                  </Link>
                ))}
                <PluginNavLinks
                  pages={pages}
                  activeClassName={`${BASE_CLS} ${ACTIVE_CLS}`}
                  inactiveClassName={`${BASE_CLS} ${INACTIVE_CLS}`}
                />
              </div>
            </div>
          );
        })}

        <AdminLinksNav itemClassName={`${BASE_CLS} ${INACTIVE_CLS}`} />
      </nav>

      {/* Bottom */}
      <div className="border-t px-3 py-3 space-y-1">
        <Link to="/" className={`${BASE_CLS} ${INACTIVE_CLS}`}>
          <ArrowLeft className="h-4 w-4" />
          {t("admin.nav.back_to_site")}
        </Link>

        <a
          href="https://nexctf.dev/documentation"
          target="_blank"
          rel="noopener noreferrer"
          className={`${BASE_CLS} ${INACTIVE_CLS}`}
        >
          <BookMarked className="h-4 w-4" />
          {t("admin.nav.documentation", { defaultValue: "Documentation" })}
        </a>

        <a
          href="/api/admin/docs"
          target="_blank"
          rel="noopener noreferrer"
          className={`${BASE_CLS} ${INACTIVE_CLS}`}
        >
          <BookOpen className="h-4 w-4" />
          {t("admin.nav.api_docs", { defaultValue: "API docs" })}
        </a>

        <button
          type="button"
          onClick={async () => {
            await logout();
            navigate({ to: "/login" });
          }}
          className={`w-full ${BASE_CLS} ${INACTIVE_CLS}`}
        >
          <LogOut className="h-4 w-4" />
          {t("common.sign_out")}
        </button>

        <div className="flex items-center gap-1 pt-1">
          <LanguageSwitcher />
          <ThemeToggle />
        </div>

        {version && (
          <div className="flex items-center justify-center gap-1.5 pt-1 text-[11px] text-muted-foreground/60">
            <span>v{version.current}</span>
            {version.update_available && version.release_url && (
              <a
                href={version.release_url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-1 text-link hover:underline"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                {t("admin.version.update_available")}
              </a>
            )}
          </div>
        )}
      </div>
    </>
  );
}
