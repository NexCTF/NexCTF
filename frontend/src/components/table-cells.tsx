import { Link } from "@tanstack/react-router";
import { ArrowUpRight, ShieldCheck } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { Column } from "@/components/data-table";
import { IdCell } from "@/components/id-cell";
import { formatLastSeen } from "@/lib/session";
import { cn, shortId } from "@/lib/utils";

type TFn = ReturnType<typeof useTranslation>["t"];

const RELATION_CLS =
  "inline-flex min-w-0 max-w-48 items-center gap-1 -mx-1.5 rounded px-1.5 py-0.5 text-sm font-medium text-link underline-offset-2 hover:underline hover:bg-muted transition-colors";

type RelationProps = { id: string | null | undefined; name?: string | null };

/** Placeholder for a missing value. */
export function EmptyCell() {
  return <span className="text-muted-foreground">—</span>;
}

/** Keep a click on an interactive cell from firing the row's own handler. */
export function stopRowClick(e: React.MouseEvent) {
  e.stopPropagation();
}

function relationLabel(name: string | null | undefined, id: string) {
  return name ?? shortId(id);
}

/** A record can be named without being linkable — show the name, drop the link. */
function unlinkedRelation(name: string | null | undefined) {
  if (!name) return <EmptyCell />;
  return (
    <span className="block max-w-48 truncate" title={name}>
      {name}
    </span>
  );
}

export function TeamLink({ id, name }: RelationProps) {
  if (!id) return unlinkedRelation(name);
  return (
    <Link
      to="/admin/teams/$teamId"
      params={{ teamId: id }}
      className={RELATION_CLS}
      title={relationLabel(name, id)}
      onClick={stopRowClick}
    >
      <span className="truncate">{relationLabel(name, id)}</span>
      <ArrowUpRight className="size-3 shrink-0 opacity-60" />
    </Link>
  );
}

export function UserLink({ id, name }: RelationProps) {
  if (!id) return unlinkedRelation(name);
  return (
    <Link
      to="/admin/users/$userId"
      params={{ userId: id }}
      className={RELATION_CLS}
      title={relationLabel(name, id)}
      onClick={stopRowClick}
    >
      <span className="truncate">{relationLabel(name, id)}</span>
      <ArrowUpRight className="size-3 shrink-0 opacity-60" />
    </Link>
  );
}

export function ChallengeLink({ id, name }: RelationProps) {
  if (!id) return unlinkedRelation(name);
  return (
    <Link
      to="/admin/challenges/$challengeId"
      params={{ challengeId: id }}
      className={RELATION_CLS}
      title={relationLabel(name, id)}
      onClick={stopRowClick}
    >
      <span className="truncate">{relationLabel(name, id)}</span>
      <ArrowUpRight className="size-3 shrink-0 opacity-60" />
    </Link>
  );
}

/** Event targets carry the owning table name, so the link varies per row. */
const TARGET_LINKS: Record<string, ((props: RelationProps) => React.ReactElement) | undefined> = {
  teams: TeamLink,
  users: UserLink,
  challenges: ChallengeLink,
};

export function TargetCell({
  type,
  id,
  label,
}: {
  type: string | null;
  id: string | null;
  label?: string | null;
}) {
  if (!type) return <EmptyCell />;
  const RelationLink = TARGET_LINKS[type];
  return (
    <span className="inline-flex items-center gap-1">
      {RelationLink && id ? (
        <RelationLink id={id} name={label} />
      ) : (
        <span className="max-w-48 truncate text-muted-foreground" title={label ?? id ?? undefined}>
          {label ?? id ?? "—"}
        </span>
      )}
      <span className="shrink-0 text-xs text-muted-foreground/60">({type})</span>
    </span>
  );
}

/** Enabled/disabled state: coloured dot plus its label. */
export function StatusCell({ active, label }: { active: boolean; label?: string }) {
  const { t } = useTranslation();
  const text =
    label ??
    (active
      ? t("table.status_active", { defaultValue: "Active" })
      : t("table.status_inactive", { defaultValue: "Inactive" }));
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 text-xs",
        active ? "text-green-600 dark:text-green-400" : "text-muted-foreground",
      )}
    >
      <span
        className={cn("size-1.5 rounded-full", active ? "bg-green-500" : "bg-muted-foreground/50")}
      />
      {text}
    </span>
  );
}

/** Whether a team is ranked or disqualified. */
export function TeamStatusCell({ disqualified }: { disqualified: boolean }) {
  const { t } = useTranslation();
  return (
    <StatusCell
      active={!disqualified}
      label={
        disqualified
          ? t("admin.teams.status_disqualified", { defaultValue: "Disqualified" })
          : t("admin.teams.status_ranked", { defaultValue: "Ranked" })
      }
    />
  );
}

/** Plain yes/no attribute. */
export function BoolCell({ value }: { value: boolean }) {
  return (
    <span className={value ? "text-green-500" : "text-muted-foreground"}>{value ? "✓" : "✗"}</span>
  );
}

export const DATE_FORMAT = new Intl.DateTimeFormat(undefined, {
  dateStyle: "short",
  timeStyle: "medium",
});

export function DateCell({ value }: { value: string | null | undefined }) {
  if (!value) return <EmptyCell />;
  return (
    <span className="text-muted-foreground text-xs whitespace-nowrap">
      {DATE_FORMAT.format(new Date(value))}
    </span>
  );
}

/** How long ago a timestamp was, in the UI language. */
export function LastSeenCell({ value }: { value: string }) {
  const { i18n } = useTranslation();
  return (
    <span className="text-muted-foreground whitespace-nowrap">
      {formatLastSeen(value, i18n.language)}
    </span>
  );
}

/** Right-aligned wrapper for the trailing action column. */
export function ActionsCell({ children }: { children: React.ReactNode }) {
  return <div className="flex justify-end gap-1">{children}</div>;
}

/** Signed number, green when positive and red when negative. */
export function SignedPoints({ amount }: { amount: number }) {
  return (
    <span
      className={cn(
        "tabular-nums",
        amount > 0 ? "text-green-500" : amount < 0 ? "text-red-500" : "text-muted-foreground",
      )}
    >
      {amount > 0 ? "+" : ""}
      {amount}
    </span>
  );
}

/** Highlights the admin role. */
export function RoleBadge({ role }: { role: string }) {
  const isAdmin = role === "admin";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium",
        isAdmin ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground",
      )}
    >
      {isAdmin && <ShieldCheck className="size-3" />}
      {role}
    </span>
  );
}

/** The leading ID column every admin table opens with. */
export function idColumn<T extends { id: string }>(t: TFn): Column<T> {
  return {
    key: "id",
    header: t("table.col_id", { defaultValue: "ID" }),
    sortable: false,
    cell: (row) => <IdCell id={row.id} />,
    className: "w-32",
  };
}
