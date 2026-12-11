import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import {
  AlertTriangle,
  Box,
  ExternalLink,
  PowerOff,
  Puzzle,
  Settings,
  ShieldCheck,
  User,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { MiddleTruncate } from "@/components/middle-truncate";
import { PageHeader } from "@/components/page-header";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { getAdminPlugins, type Plugin } from "@/lib/api";

export const Route = createFileRoute("/admin/_admin/plugins/")({
  component: PluginsPage,
});

function VersionBadge({ version }: { version: string | null }) {
  if (!version) return null;
  return (
    <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[11px] font-mono text-muted-foreground">
      v{version}
    </span>
  );
}

function StatusBadge({ plugin }: { plugin: Plugin }) {
  const { t } = useTranslation();
  if (plugin.is_disabled) {
    return (
      <span className="inline-flex shrink-0 items-center whitespace-nowrap rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">
        {t("admin.plugins.disabled", { defaultValue: "Disabled" })}
      </span>
    );
  }
  if (plugin.is_builtin) {
    return (
      <span className="inline-flex shrink-0 items-center whitespace-nowrap rounded-full bg-blue-500/10 px-2 py-0.5 text-xs font-medium text-blue-600 dark:text-blue-400">
        {t("admin.plugins.builtin", { defaultValue: "Built-in" })}
      </span>
    );
  }
  return plugin.is_active ? (
    <span className="inline-flex shrink-0 items-center whitespace-nowrap rounded-full bg-green-500/10 px-2 py-0.5 text-xs font-medium text-green-600 dark:text-green-400">
      {t("admin.plugins.active", { defaultValue: "Active" })}
    </span>
  ) : (
    <span className="inline-flex shrink-0 items-center whitespace-nowrap rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">
      {t("admin.plugins.inactive", { defaultValue: "Inactive" })}
    </span>
  );
}

function OfficialBadge() {
  const { t } = useTranslation();
  return (
    <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full bg-amber-500/10 px-2 py-0.5 text-xs font-medium text-amber-600 dark:text-amber-400">
      <ShieldCheck className="size-3" />
      {t("admin.plugins.official", { defaultValue: "Official" })}
    </span>
  );
}

function PluginNotices({ plugin }: { plugin: Plugin }) {
  const { t } = useTranslation();
  return (
    <>
      {plugin.is_disabled && (
        <div className="flex items-start gap-1.5 rounded bg-muted px-2 py-1.5 text-xs text-muted-foreground">
          <PowerOff className="size-3 shrink-0 mt-0.5" />
          <span>
            {t("admin.plugins.disabled_hint", {
              defaultValue:
                "Installed but not loaded. Remove it from NEXCTF_DISABLED_PLUGINS and restart to enable it.",
            })}
          </span>
        </div>
      )}
      {plugin.missing_bundles.length > 0 && (
        <div className="flex items-start gap-1.5 rounded bg-amber-500/10 px-2 py-1.5 text-xs text-amber-700 dark:text-amber-400">
          <AlertTriangle className="size-3 shrink-0 mt-0.5" />
          <span>
            {t("admin.plugins.missing_bundles", {
              defaultValue: "Frontend not built, its UI is missing: {{files}}",
              files: plugin.missing_bundles.join(", "),
            })}
          </span>
        </div>
      )}
    </>
  );
}

function SettingsButton({ plugin }: { plugin: Plugin }) {
  const { t } = useTranslation();
  if (!plugin.has_config || !plugin.is_active) return null;
  return (
    <Link
      to="/admin/settings"
      search={{ category: plugin.key }}
      className={buttonVariants({ variant: "outline", size: "xs" })}
    >
      <Settings />
      {t("admin.plugins.settings", { defaultValue: "Settings" })}
    </Link>
  );
}

function PluginCard({ plugin }: { plugin: Plugin }) {
  return (
    <Card className="flex flex-col">
      <CardContent className="flex flex-col gap-3 pt-5">
        {/* Header row */}
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <Box className="size-4 shrink-0 text-muted-foreground" />
            <span className="min-w-0 break-words font-semibold">{plugin.display_name}</span>
            <VersionBadge version={plugin.version} />
            {plugin.is_official && <OfficialBadge />}
          </div>
          <StatusBadge plugin={plugin} />
        </div>

        {/* Description */}
        {plugin.description && (
          <p className="text-sm text-muted-foreground leading-relaxed">{plugin.description}</p>
        )}

        {/* Meta rows */}
        <div className="flex flex-col gap-1.5 text-xs text-muted-foreground">
          {plugin.authors.length > 0 && (
            <div className="flex items-center gap-1.5">
              <User className="size-3 shrink-0" />
              <span>{plugin.authors.join(", ")}</span>
            </div>
          )}

          {plugin.repo_url && (
            <div className="flex items-center gap-1.5">
              <ExternalLink className="size-3 shrink-0" />
              <a
                href={plugin.repo_url}
                target="_blank"
                rel="noopener noreferrer"
                className="min-w-0 hover:text-foreground hover:underline"
              >
                <MiddleTruncate text={plugin.repo_url} />
              </a>
            </div>
          )}
        </div>

        <PluginNotices plugin={plugin} />

        {/* Load error */}
        {plugin.load_error && (
          <div className="flex items-start gap-1.5 rounded bg-destructive/10 px-2 py-1.5 text-xs text-destructive">
            <AlertTriangle className="size-3 shrink-0 mt-0.5" />
            <span className="break-words font-mono">{plugin.load_error}</span>
          </div>
        )}

        {/* Key and actions */}
        <div className="mt-auto flex items-center justify-between gap-2 pt-2 border-t">
          <MiddleTruncate
            text={plugin.key}
            className="text-[11px] font-mono text-muted-foreground/60"
          />
          <SettingsButton plugin={plugin} />
        </div>
      </CardContent>
    </Card>
  );
}

function PluginSection({ title, plugins }: { title: string; plugins: Plugin[] }) {
  if (plugins.length === 0) return null;
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
        {title}
      </h2>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {plugins.map((p) => (
          <PluginCard key={p.key} plugin={p} />
        ))}
      </div>
    </section>
  );
}

function PluginsPage() {
  const { t } = useTranslation();
  const { data: plugins = [], isLoading } = useQuery({
    queryKey: ["admin", "plugins"],
    queryFn: getAdminPlugins,
  });

  const builtin = plugins.filter((p) => p.is_builtin);
  const external = plugins.filter((p) => !p.is_builtin);

  return (
    <div className="p-4 sm:p-8 space-y-8">
      <PageHeader
        icon={Puzzle}
        title={t("admin.nav.plugins", { defaultValue: "Plugins" })}
        actions={
          !isLoading && (
            <span className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
              {plugins.length}
            </span>
          )
        }
      />

      {isLoading ? (
        <div className="flex items-center justify-center py-24">
          <p className="text-muted-foreground text-sm">{t("common.loading")}</p>
        </div>
      ) : (
        <div className="space-y-10">
          <PluginSection
            title={t("admin.plugins.builtin", { defaultValue: "Built-in" })}
            plugins={builtin}
          />
          <PluginSection
            title={t("admin.plugins.external", { defaultValue: "External" })}
            plugins={external}
          />
          {plugins.length === 0 && (
            <p className="text-muted-foreground text-sm">
              {t("admin.plugins.empty", { defaultValue: "No plugins loaded." })}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
