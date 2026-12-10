import { Popover } from "@base-ui/react/popover";
import type { TFunction } from "i18next";
import { Check, ChevronDown, Search, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { cn } from "@/lib/utils";

export interface FilterOption {
  value: string;
  label: string;
}

interface TableFilterProps {
  label: string;
  options: FilterOption[];
  /** Committed selection. */
  values: string[];
  /** Called once, when the popup closes, if the selection changed. */
  onChange: (values: string[]) => void;
}

const FOOTER_BUTTON_CLS =
  "rounded px-1.5 py-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50";

function sameValues(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((v) => b.includes(v));
}

/** Multi-select facet filter: ticks are held locally and committed on close. */
export function TableFilter({ label, options, values, onChange }: TableFilterProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<string[]>(values);
  const [query, setQuery] = useState("");

  const active = open ? pending : values;

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter((o) => o.label.toLowerCase().includes(q));
  }, [options, query]);

  function handleOpenChange(next: boolean) {
    if (next) {
      setPending(values);
      setQuery("");
    } else {
      // Every option ticked filters nothing, and a long param list would only bloat the URL.
      const next = pending.length === options.length ? [] : pending;
      if (!sameValues(next, values)) onChange(next);
    }
    setOpen(next);
  }

  function toggle(value: string) {
    setPending((prev) =>
      prev.includes(value) ? prev.filter((v) => v !== value) : [...prev, value],
    );
  }

  function selectVisible() {
    setPending((prev) => [...new Set([...prev, ...visible.map((o) => o.value)])]);
  }

  return (
    <div className="flex items-center">
      <Popover.Root open={open} onOpenChange={handleOpenChange}>
        <Popover.Trigger
          disabled={options.length <= 1}
          className={cn(
            "flex h-8 max-w-64 items-center gap-1.5 rounded-lg border border-input bg-transparent px-2.5 text-sm whitespace-nowrap transition-colors outline-none select-none",
            "hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50",
            "data-popup-open:ring-3 data-popup-open:ring-ring/50 data-popup-open:border-ring",
            active.length === 0 && "text-muted-foreground",
            values.length > 0 && "rounded-r-none border-r-0",
          )}
        >
          <span className="truncate">{`${label}: ${summarize(active, options, t)}`}</span>
          <ChevronDown className="size-4 shrink-0 opacity-50" />
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Positioner className="z-50" side="bottom" align="start" sideOffset={4}>
            <Popover.Popup className="flex w-72 max-w-[calc(100vw-1rem)] flex-col rounded-lg border bg-popover text-popover-foreground shadow-md outline-none data-[open]:animate-in data-[open]:fade-in-0 data-[closed]:animate-out data-[closed]:fade-out-0">
              <div className="flex items-center border-b px-2.5">
                <Search className="size-3.5 shrink-0 text-muted-foreground" />
                <input
                  // biome-ignore lint/a11y/noAutofocus: the popup exists to be searched
                  autoFocus
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={t("table.search", { defaultValue: "Search…" })}
                  aria-label={t("table.filter_search", { defaultValue: "Search options" })}
                  className="h-9 w-full bg-transparent px-2 text-sm outline-none placeholder:text-muted-foreground"
                />
              </div>

              <div className="max-h-72 overflow-y-auto py-1">
                {visible.length === 0 && (
                  <p className="px-3 py-2 text-xs text-muted-foreground">
                    {t("table.filter_no_match", { defaultValue: "No matching values" })}
                  </p>
                )}
                {visible.map((opt) => (
                  <OptionRow
                    key={opt.value}
                    option={opt}
                    checked={pending.includes(opt.value)}
                    onToggle={() => toggle(opt.value)}
                  />
                ))}
              </div>

              <div className="flex items-center justify-between border-t px-2 py-1.5 text-xs">
                <button
                  type="button"
                  onClick={selectVisible}
                  disabled={visible.length === 0}
                  className={FOOTER_BUTTON_CLS}
                >
                  {t("table.filter_select_all", { defaultValue: "Select all" })}
                </button>
                <button
                  type="button"
                  onClick={() => setPending([])}
                  disabled={pending.length === 0}
                  className={FOOTER_BUTTON_CLS}
                >
                  {t("common.clear")}
                </button>
              </div>
            </Popover.Popup>
          </Popover.Positioner>
        </Popover.Portal>
      </Popover.Root>
      {values.length > 0 && (
        <button
          type="button"
          onClick={() => onChange([])}
          className="flex h-8 items-center rounded-r-lg border border-input bg-transparent px-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          aria-label={t("table.clear_filter", { defaultValue: "Clear filter" })}
        >
          <X className="size-3.5" />
        </button>
      )}
    </div>
  );
}

function OptionRow({
  option,
  checked,
  onToggle,
}: {
  option: FilterOption;
  checked: boolean;
  onToggle: () => void;
}) {
  return (
    <label
      title={option.label}
      className="flex w-full cursor-pointer items-center gap-2 px-3 py-1.5 text-sm transition-colors hover:bg-muted/60 has-focus-visible:bg-muted/60"
    >
      <input type="checkbox" className="sr-only" checked={checked} onChange={onToggle} />
      <span
        aria-hidden
        className={cn(
          "flex size-4 shrink-0 items-center justify-center rounded-sm border border-input",
          checked && "border-primary bg-primary text-primary-foreground",
        )}
      >
        {checked && <Check className="size-3" />}
      </span>
      <span className="truncate">{option.label}</span>
    </label>
  );
}

/** "All" / "Admin" / "Admin, User" / "3 selected" */
function summarize(active: string[], options: FilterOption[], t: TFunction): string {
  if (active.length === 0) return t("table.filter_all", { defaultValue: "All" });
  if (active.length <= 2) {
    return active.map((v) => options.find((o) => o.value === v)?.label ?? v).join(", ");
  }
  return t("table.n_selected", { count: active.length, defaultValue: "{{count}} selected" });
}
