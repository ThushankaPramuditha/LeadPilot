"use client";

import { useRef, useState } from "react";

import { api, ApiError, type UploadResult } from "@/lib/api/client";

export function LeadUpload({ onUploaded }: { onUploaded: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function upload(file: File) {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api.uploadLeads(file));
      onUploaded();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Upload failed");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <div className="card upload">
      <div className="upload-row">
        <div>
          <strong>Import leads from CSV</strong>
          <p className="muted">
            Needs an email or LinkedIn URL per row. Recognised columns include first name, last
            name, title, company, website, email, LinkedIn URL, employees, industry, country.
          </p>
        </div>
        <label className={busy ? "button disabled" : "button"}>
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
      {error && <p className="error">{error}</p>}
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
