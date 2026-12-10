import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import { StatusBadge } from "@/components/status-badge";
import { SwitchRow } from "@/components/switch-row";
import { Button } from "@/components/ui/button";
import {
  apiErrorMessage,
  getQuestionRejudge,
  type RejudgeStatus,
  startQuestionRejudge,
} from "@/lib/api";

const POLL_MS = 2000;

/** Query key of a question's re-judge status; invalidate it after a save. */
export function rejudgeQueryKey(questionId: string): string[] {
  return ["admin", "rejudge", questionId];
}

/** A question's re-judge status, polled while one is pending. */
export function useRejudgeStatus(questionId: string): RejudgeStatus | undefined {
  const { data } = useQuery({
    queryKey: rejudgeQueryKey(questionId),
    queryFn: () => getQuestionRejudge(questionId),
    refetchInterval: (query) => (query.state.data?.pending ? POLL_MS : false),
  });
  return data;
}

/** Badge shown while a question's submissions are being re-judged. */
export function RejudgeBadge({ questionId }: { questionId: string }) {
  const { t } = useTranslation();
  const status = useRejudgeStatus(questionId);
  if (status?.failed) {
    return (
      <StatusBadge
        tone="red"
        icon={AlertTriangle}
        title={t("admin.challenge.rejudge.failed_help", {
          defaultValue: "The last re-judge failed; see the worker logs. Scores were not updated.",
        })}
      >
        {t("admin.challenge.rejudge.failed", { defaultValue: "Re-judge failed" })}
      </StatusBadge>
    );
  }
  if (!status?.pending) return null;
  const progress =
    status.total !== null && status.done !== null ? ` ${status.done}/${status.total}` : "";
  return (
    <StatusBadge
      tone="amber"
      icon={RefreshCw}
      title={t("admin.challenge.rejudge.running_help", {
        defaultValue:
          "Submissions are being re-judged in the background. Scores update when it ends.",
      })}
    >
      {t("admin.challenge.rejudge.running", { defaultValue: "Re-judging" })}
      {progress}
    </StatusBadge>
  );
}

/** Button that queues a re-judge of every submission to the question. */
export function RejudgeButton({ questionId }: { questionId: string }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const status = useRejudgeStatus(questionId);
  const mutation = useMutation({
    mutationFn: () => startQuestionRejudge(questionId),
    onSuccess: (data) => {
      queryClient.setQueryData(rejudgeQueryKey(questionId), data);
      toast.success(t("admin.challenge.rejudge.queued", { defaultValue: "Re-judge queued" }));
    },
    onError: (err) =>
      toast.error(
        apiErrorMessage(
          err,
          t("admin.challenge.rejudge.error", { defaultValue: "Could not queue the re-judge" }),
        ),
      ),
  });
  return (
    <Button
      variant="outline"
      size="sm"
      className="h-7 text-xs"
      disabled={mutation.isPending || status?.pending}
      onClick={() => mutation.mutate()}
    >
      <RefreshCw className="size-3" />
      {t("admin.challenge.rejudge.now", { defaultValue: "Re-judge now" })}
    </Button>
  );
}

/** Switch choosing whether saving a solution re-judges past submissions. */
export function RejudgeSwitch({
  checked,
  onCheckedChange,
}: {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
}) {
  const { t } = useTranslation();
  return (
    <SwitchRow
      className="rounded-lg border px-3 py-2.5"
      checked={checked}
      onCheckedChange={onCheckedChange}
      label={t("admin.challenge.rejudge.on_save", {
        defaultValue: "Re-judge existing submissions",
      })}
      hint={
        <p className="text-xs text-muted-foreground">
          {t("admin.challenge.rejudge.on_save_help", {
            defaultValue:
              "Runs in the background. Turn off to save now and re-judge later with “Re-judge now”.",
          })}
        </p>
      }
    />
  );
}
