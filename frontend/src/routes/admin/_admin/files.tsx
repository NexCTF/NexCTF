import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import {
  Check,
  Download,
  Eye,
  Files,
  FileText,
  Globe,
  Link2,
  Lock,
  Pencil,
  Plus,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import { ChallengeSelect } from "@/components/challenge-select";
import { ConfirmDialog, DeleteButton } from "@/components/confirm-dialog";
import { type Column, DataTable, useTableState } from "@/components/data-table";
import { FileUsageBadge, useUsageKindLabel } from "@/components/file-usage";
import { MiddleTruncate } from "@/components/middle-truncate";
import { PageHeader } from "@/components/page-header";
import { ActionsCell, EmptyCell, idColumn } from "@/components/table-cells";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  apiErrorMessage,
  deleteAdminFile,
  getAdminFile,
  getAdminFiles,
  getAdminFilesSummary,
  isTextUsage,
  markFilePublic,
  publicFileUrl,
  type StoredFile,
  type StoredFileListItem,
  updateAdminFile,
  uploadAdminFile,
} from "@/lib/api";
import { useDuplicateWarning } from "@/lib/use-file-upload";
import { copyToClipboard, formatBytes } from "@/lib/utils";

export const Route = createFileRoute("/admin/_admin/files")({
  component: FilesPage,
});

// ---------------------------------------------------------------------------
// Upload dialog
// ---------------------------------------------------------------------------

function UploadFileDialog({ onCreated }: { onCreated: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [isPublic, setIsPublic] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const warnDuplicate = useDuplicateWarning();

  const mutation = useMutation({
    // biome-ignore lint/style/noNonNullAssertion: button is disabled when file is null
    mutationFn: () => uploadAdminFile(name, file!, isPublic),
    onSuccess: (uploaded) => {
      toast.success(t("admin.files.uploaded", { defaultValue: "File uploaded" }));
      warnDuplicate(uploaded);
      setOpen(false);
      setName("");
      setFile(null);
      setIsPublic(false);
      if (fileRef.current) fileRef.current.value = "";
      onCreated();
    },
    onError: (err) =>
      toast.error(
        apiErrorMessage(err, t("admin.files.upload_error", { defaultValue: "Upload failed" })),
      ),
  });

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0] ?? null;
    setFile(f);
    if (f && !name) setName(f.name);
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger
        render={
          <Button>
            <Plus className="size-4" />
            {t("admin.files.upload", { defaultValue: "Upload file" })}
          </Button>
        }
      />
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("admin.files.upload", { defaultValue: "Upload file" })}</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!file) return;
            mutation.mutate();
          }}
          className="space-y-4"
        >
          <div className="space-y-1.5">
            <Label>{t("admin.files.field_file", { defaultValue: "File" })}</Label>
            <Input ref={fileRef} type="file" onChange={handleFileChange} required />
          </div>
          <div className="space-y-1.5">
            <Label>{t("admin.files.field_name", { defaultValue: "Name" })}</Label>
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t("admin.files.name_placeholder", {
                defaultValue: "Friendly name",
              })}
              required
            />
          </div>
          <div className="flex items-center gap-2">
            <Switch id="upload-public" checked={isPublic} onCheckedChange={setIsPublic} />
            <Label htmlFor="upload-public">
              {t("admin.files.field_public", { defaultValue: "Public (embeddable in markdown)" })}
            </Label>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>
              {t("common.cancel", { defaultValue: "Cancel" })}
            </Button>
            <Button type="submit" disabled={mutation.isPending || !file}>
              {mutation.isPending
                ? t("admin.files.uploading", { defaultValue: "Uploading…" })
                : t("admin.files.upload_btn", { defaultValue: "Upload" })}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------------------------------------------------------------------
// Edit / re-upload dialog
// ---------------------------------------------------------------------------

function EditFileDialog({ file, onUpdated }: { file: StoredFile; onUpdated: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(file.name);
  const [upload, setUpload] = useState<File | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const mutation = useMutation({
    mutationFn: () =>
      updateAdminFile(file.id, {
        name: name !== file.name ? name : undefined,
        file: upload ?? undefined,
      }),
    onSuccess: () => {
      toast.success(t("admin.files.updated", { defaultValue: "File updated" }));
      setOpen(false);
      setUpload(null);
      if (fileRef.current) fileRef.current.value = "";
      onUpdated();
    },
    onError: (err) =>
      toast.error(
        apiErrorMessage(err, t("admin.files.update_error", { defaultValue: "Update failed" })),
      ),
  });

  const unchanged = name === file.name && upload === null;

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger
        render={
          <Button variant="ghost" size="icon" title={t("common.edit")}>
            <Pencil className="size-4" />
          </Button>
        }
      />
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("admin.files.edit", { defaultValue: "Edit file" })}</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            mutation.mutate();
          }}
          className="space-y-4"
        >
          <div className="space-y-1.5">
            <Label>{t("admin.files.field_name", { defaultValue: "Name" })}</Label>
            <Input value={name} onChange={(e) => setName(e.target.value)} required />
          </div>
          <div className="space-y-1.5">
            <Label>
              {t("admin.files.new_version", {
                defaultValue: "New version (optional)",
              })}
            </Label>
            <Input
              ref={fileRef}
              type="file"
              onChange={(e) => setUpload(e.target.files?.[0] ?? null)}
            />
            <p className="text-xs text-muted-foreground">
              {t("admin.files.new_version_hint", {
                defaultValue:
                  "Upload a new file to replace the current version without changing the ID.",
              })}
            </p>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>
              {t("common.cancel", { defaultValue: "Cancel" })}
            </Button>
            <Button type="submit" disabled={mutation.isPending || unchanged}>
              {mutation.isPending ? t("common.saving") : t("common.save", { defaultValue: "Save" })}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------------------------------------------------------------------
// Preview dialog
// ---------------------------------------------------------------------------

type PreviewKind = "image" | "pdf" | "text" | "none";

function resolveKind(mimeType: string | null): PreviewKind {
  if (!mimeType) return "none";
  if (mimeType.startsWith("image/")) return "image";
  if (mimeType === "application/pdf") return "pdf";
  if (
    mimeType.startsWith("text/") ||
    [
      "application/json",
      "application/xml",
      "application/javascript",
      "application/typescript",
      "application/yaml",
    ].includes(mimeType)
  )
    return "text";
  return "none";
}

/** Frame a local copy of the PDF, typed so the browser can only render it as a PDF. */
function PdfPreview({ url, filename }: { url: string; filename: string }) {
  const { t } = useTranslation();
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let objectUrl: string | null = null;
    let cancelled = false;
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.arrayBuffer();
      })
      .then((data) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(new Blob([data], { type: "application/pdf" }));
        setSrc(objectUrl);
      })
      .catch(() => setFailed(true));
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url]);

  if (failed)
    return (
      <p className="text-sm text-destructive">
        {t("admin.files.pdf_load_error", {
          defaultValue: "Could not load the PDF. Check the S3 CORS configuration.",
        })}
      </p>
    );
  if (src === null) return <p className="text-sm text-muted-foreground">{t("common.loading")}</p>;
  return (
    <iframe
      src={src}
      title={filename}
      className="w-full rounded border"
      style={{ height: "65vh" }}
    />
  );
}

function PreviewContent({
  kind,
  url,
  filename,
}: {
  kind: PreviewKind;
  url: string;
  filename: string;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState<string | null>(null);
  const [textError, setTextError] = useState(false);

  useEffect(() => {
    if (kind !== "text") return;
    fetch(url)
      .then((r) => r.text())
      .then(setText)
      .catch(() => setTextError(true));
  }, [kind, url]);

  if (kind === "image") {
    return (
      <div className="flex items-center justify-center p-2 bg-muted/40 rounded-md min-h-48">
        <img src={url} alt={filename} className="max-h-[60vh] max-w-full object-contain rounded" />
      </div>
    );
  }

  if (kind === "pdf") return <PdfPreview url={url} filename={filename} />;

  if (kind === "text") {
    if (textError)
      return (
        <p className="text-sm text-destructive">
          {t("admin.files.text_load_error", {
            defaultValue: "Could not load text — check S3 CORS configuration.",
          })}
        </p>
      );
    if (text === null)
      return <p className="text-sm text-muted-foreground">{t("common.loading")}</p>;
    return (
      <pre className="overflow-auto rounded border bg-muted/40 p-3 text-xs max-h-[60vh] whitespace-pre-wrap break-all">
        {text}
      </pre>
    );
  }

  return (
    <div className="flex flex-col items-center gap-3 py-8 text-muted-foreground">
      <FileText className="size-12 opacity-40" />
      <p className="text-sm">
        {t("admin.files.no_preview", { defaultValue: "No preview available for this file type." })}
      </p>
    </div>
  );
}

function PreviewButton({ file }: { file: StoredFile }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const kind = resolveKind(file.mime_type);

  const { data: detail, isLoading } = useQuery({
    queryKey: ["admin", "file-detail", file.id],
    queryFn: () => getAdminFile(file.id),
    enabled: open,
    staleTime: 50 * 60 * 1000, // slightly under 1h presigned URL expiry
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger
        render={
          <Button
            variant="ghost"
            size="icon"
            title={t("admin.files.preview", { defaultValue: "Preview" })}
          >
            <Eye className="size-4" />
          </Button>
        }
      />
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle className="flex min-w-0 items-baseline gap-2 font-mono text-sm font-normal">
            <MiddleTruncate text={file.name} />
            <MiddleTruncate
              text={`(${file.original_filename})`}
              className="text-muted-foreground text-xs"
            />
          </DialogTitle>
        </DialogHeader>

        {isLoading || !detail ? (
          <p className="text-sm text-muted-foreground py-8 text-center">
            {t("common.loading", { defaultValue: "Loading…" })}
          </p>
        ) : (
          <PreviewContent kind={kind} url={detail.view_url} filename={file.original_filename} />
        )}

        <div className="flex items-center justify-between gap-3 pt-1">
          {file.sha256 ? (
            <MiddleTruncate
              text={`SHA-256 ${file.sha256}`}
              className="font-mono text-xs text-muted-foreground"
            />
          ) : (
            <span />
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={() => detail && window.open(detail.download_url, "_blank")}
            disabled={!detail}
          >
            <Download className="size-3.5 mr-1.5" />
            {t("admin.files.download", { defaultValue: "Download" })}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ---------------------------------------------------------------------------
// Public toggle
// ---------------------------------------------------------------------------

function PublicToggle({ file, onUpdated }: { file: StoredFileListItem; onUpdated: () => void }) {
  const { t } = useTranslation();

  const mutation = useMutation({
    mutationFn: () => markFilePublic(file.id, !file.is_public),
    onSuccess: () => onUpdated(),
    onError: (err) =>
      toast.error(
        apiErrorMessage(err, t("admin.files.update_error", { defaultValue: "Update failed" })),
      ),
  });

  const toggleButton = (onClick?: () => void) => (
    <Button
      variant="ghost"
      size="icon"
      title={
        file.is_public
          ? t("admin.files.make_private", { defaultValue: "Make private" })
          : t("admin.files.make_public", { defaultValue: "Make public" })
      }
      onClick={onClick}
      disabled={mutation.isPending}
      className={file.is_public ? "text-green-600 hover:text-green-700" : "text-muted-foreground"}
    >
      {file.is_public ? <Globe className="size-4" /> : <Lock className="size-4" />}
    </Button>
  );

  const embedded = file.usages.filter(isTextUsage);
  if (!file.is_public || embedded.length === 0) return toggleButton(() => mutation.mutate());
  return (
    <ConfirmDialog
      trigger={toggleButton()}
      description={t("files.private_breaks_links", {
        n: embedded.length,
        defaultValue:
          "This file is embedded in {{n}} text(s). Making it private breaks those images and links.",
      })}
      confirmLabel={t("admin.files.make_private", { defaultValue: "Make private" })}
      onConfirm={() => mutation.mutate()}
    />
  );
}

// ---------------------------------------------------------------------------
// Public link button
// ---------------------------------------------------------------------------

function PublicLinkButton({ file }: { file: StoredFile }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);

  function copy() {
    copyToClipboard(`${window.location.origin}${publicFileUrl(file.id)}`);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
    toast.success(t("admin.files.link_copied", { defaultValue: "Public link copied" }));
  }

  return (
    <Button
      variant="ghost"
      size="icon"
      title={t("admin.files.copy_link", { defaultValue: "Copy public link" })}
      onClick={copy}
    >
      {copied ? <Check className="size-4 text-green-600" /> : <Link2 className="size-4" />}
    </Button>
  );
}

// ---------------------------------------------------------------------------
// Delete button
// ---------------------------------------------------------------------------

function DeleteFileButton({
  file,
  onDeleted,
}: {
  file: StoredFileListItem;
  onDeleted: () => void;
}) {
  const { t } = useTranslation();
  const kindLabel = useUsageKindLabel();
  const inUse = file.usages.length > 0;

  const mutation = useMutation({
    mutationFn: () => deleteAdminFile(file.id, inUse),
    onSuccess: () => {
      toast.success(t("admin.files.deleted", { defaultValue: "File deleted" }));
      onDeleted();
    },
    onError: (err) =>
      toast.error(
        apiErrorMessage(err, t("admin.files.delete_error", { defaultValue: "Delete failed" })),
      ),
  });

  const description = inUse ? (
    <>
      {t("files.delete_in_use", {
        name: file.name,
        defaultValue: 'Delete "{{name}}"? It is still used by:',
      })}
      <ul className="my-2 list-disc pl-5">
        {file.usages.map((u) => (
          <li key={`${u.kind}:${u.target_id ?? u.label}`}>
            {kindLabel(u.kind)}: {u.label}
          </li>
        ))}
      </ul>
      {t("files.delete_in_use_effect", {
        defaultValue: "Its attachments will be removed and text references will break.",
      })}
    </>
  ) : (
    t("admin.files.delete_confirm", {
      name: file.name,
      defaultValue: 'Delete file "{{name}}"?',
    })
  );

  return (
    <DeleteButton
      description={description}
      confirmLabel={
        inUse ? t("files.unlink_and_delete", { defaultValue: "Unlink and delete" }) : undefined
      }
      disabled={mutation.isPending}
      onConfirm={() => mutation.mutate()}
    />
  );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

function FilesPage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();

  const table = useTableState();

  const {
    data: response,
    isLoading,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ["admin", "files", table.queryString],
    queryFn: () => getAdminFiles(table.queryString),
    placeholderData: (prev) => prev,
  });
  const { data: summary } = useQuery({
    queryKey: ["admin", "files", "summary"],
    queryFn: getAdminFilesSummary,
  });

  function invalidate() {
    void queryClient.invalidateQueries({ queryKey: ["admin", "files"] });
  }

  const columns: Column<StoredFileListItem>[] = [
    idColumn<StoredFileListItem>(t),
    {
      key: "name",
      header: t("table.col_name", { defaultValue: "Name" }),
      cell: (f) => <MiddleTruncate text={f.name} className="font-medium max-w-48" />,
    },
    {
      key: "original_filename",
      header: t("admin.files.col_filename", { defaultValue: "Filename" }),
      cell: (f) => (
        <MiddleTruncate
          text={f.original_filename}
          className="text-muted-foreground text-xs font-mono max-w-64"
        />
      ),
    },
    {
      key: "mime_type",
      header: t("table.col_type", { defaultValue: "Type" }),
      cell: (f) =>
        f.mime_type ? (
          <MiddleTruncate text={f.mime_type} className="text-muted-foreground text-xs max-w-48" />
        ) : (
          <EmptyCell />
        ),
    },
    {
      key: "file_size",
      header: t("admin.files.col_size", { defaultValue: "Size" }),
      cell: (f) => (
        <span className="text-muted-foreground text-xs">{formatBytes(f.file_size)}</span>
      ),
    },
    {
      key: "usage" as keyof StoredFileListItem,
      header: t("files.col_usage", { defaultValue: "Usage" }),
      sortable: false,
      filterOptions: {
        used: t("files.usage.used", { defaultValue: "Used" }),
        unused: t("files.usage.unused", { defaultValue: "Unused" }),
      },
      cell: (f) => <FileUsageBadge usages={f.usages} />,
    },
    {
      key: "is_public",
      header: t("table.col_public", { defaultValue: "Public" }),
      sortable: false,
      cell: (f) => <PublicToggle file={f} onUpdated={invalidate} />,
      className: "w-16 text-center",
    },
    {
      key: "actions" as keyof StoredFileListItem,
      header: "",
      sortable: false,
      cell: (f) => (
        <ActionsCell>
          {f.is_public && <PublicLinkButton file={f} />}
          <PreviewButton file={f} />
          <EditFileDialog file={f} onUpdated={invalidate} />
          <DeleteFileButton file={f} onDeleted={invalidate} />
        </ActionsCell>
      ),
      className: "w-40 text-right",
    },
  ];

  return (
    <div className="p-4 sm:p-8 space-y-6">
      <PageHeader
        icon={Files}
        title={t("admin.nav.files", { defaultValue: "Files" })}
        actions={<UploadFileDialog onCreated={invalidate} />}
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          {summary &&
            t("files.summary", {
              files: summary.count,
              size: formatBytes(summary.total_size),
              unused: summary.unused_count,
              defaultValue: "{{files}} files · {{size}} · {{unused}} unused",
            })}
        </p>
        <div className="flex w-full items-center gap-2 sm:w-72">
          <span className="shrink-0 text-sm text-muted-foreground">
            {t("files.filter_challenge", { defaultValue: "Challenge" })}
          </span>
          <ChallengeSelect
            value={table.state.filters.challenge_id?.[0] ?? null}
            onChange={(id) => table.setFilterValues("challenge_id", id ? [id] : [])}
          />
        </div>
      </div>

      <DataTable
        columns={columns}
        response={response}
        table={table}
        isLoading={isLoading}
        isFetching={isFetching}
        rowKey={(f) => f.id}
        onRefresh={() => void refetch()}
      />
    </div>
  );
}
