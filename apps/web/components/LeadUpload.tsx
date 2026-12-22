"use client";

import { useRef, useState } from "react";

import { FileSpreadsheet, Upload } from "lucide-react";

import { IconTile } from "@/components/IconTile";
import { buttonVariants } from "@/components/ui/button";
import { api, ApiError, type UploadResult } from "@/lib/api/client";
import { cn } from "@/lib/utils";

export function LeadUpload({ onUploaded }: { onUploaded: (result: UploadResult) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function upload(file: File) {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const uploaded = await api.uploadLeads(file);
      setResult(uploaded);
      onUploaded(uploaded);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Upload failed");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <div className="card">
      <div className="flex flex-wrap items-center gap-4">
        <IconTile icon={FileSpreadsheet} />
        <div className="min-w-0 flex-1 basis-80">
          <h3>Import leads from CSV</h3>
          <p className="small muted">
            Needs an email or LinkedIn URL per row, or a full name and company: LeadPilot then
            looks the work email up for the ones that fit. Recognised columns include first
            name, last name, title, company, website, email, LinkedIn URL, employees, industry,
            country.
          </p>
        </div>
        <label
          className={cn(
            buttonVariants({ variant: "secondary" }),
            busy ? "pointer-events-none opacity-50" : "cursor-pointer",
          )}
        >
          <Upload aria-hidden />
          {busy ? "Uploading…" : "Choose CSV"}
          <input
            ref={input}
            type="file"
            accept=".csv,text/csv"
            hidden
            disabled={busy}
            onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
          />
        </label>
      </div>
      {error && <p className="error mt-4">{error}</p>}
      {result && (
        <div className="upload-result">
          <span>
            <b>{result.created}</b> created
          </span>
          <span>
            <b>{result.duplicates}</b> duplicates skipped
          </span>
          <span>
            <b>{result.invalid}</b> invalid
          </span>
          {result.errors.length > 0 && (
            <ul className="row-errors">
              {result.errors.map((e) => (
                <li key={e.row}>
                  Row {e.row}: {e.error}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
