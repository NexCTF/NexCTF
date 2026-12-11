import type { ReactNode } from "react";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";

/** A labelled option. The Switch is not a native input, so it carries the name. */
export function SwitchRow({
  checked,
  onCheckedChange,
  label,
  hint,
  className,
}: {
  checked: boolean;
  onCheckedChange: (value: boolean) => void;
  label: string;
  hint?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex items-start gap-3 text-sm", className)}>
      <Switch
        className="mt-0.5"
        checked={checked}
        onCheckedChange={onCheckedChange}
        aria-label={label}
      />
      <div className="space-y-1">
        <span>{label}</span>
        {hint}
      </div>
    </div>
  );
}
