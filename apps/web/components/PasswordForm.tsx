"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { api, ApiError, type Me } from "@/lib/api/client";

export function PasswordForm() {
  const [me, setMe] = useState<Me | null>(null);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.me().then(setMe).catch(() => setError("Could not load your account"));
  }, []);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setMessage(null);
    setError(null);
    if (next !== repeat) return setError("The new passwords differ");
    setBusy(true);
    try {
      await api.changePassword(next, me?.has_password ? current : undefined);
      setMessage("Password saved.");
      setCurrent("");
      setNext("");
      setRepeat("");
      setMe(await api.me());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Saving failed");
    } finally {
      setBusy(false);
    }
  }

  if (!me) return error ? <p className="error">{error}</p> : null;
  return (
    <section className="card section">
      <h2>Your account</h2>
      <p className="small">
        {me.email} · {me.role.replace("_", " ")} at {me.client_name}
        {me.google_linked && " · Google sign-in linked"}
      </p>
      <form onSubmit={save} className="login-form narrow-form">
        {me.has_password && (
          <label>
            Current password
            <input
              type="password"
              autoComplete="current-password"
              value={current}
              onChange={(e) => setCurrent(e.target.value)}
              required
            />
          </label>
        )}
        <label>
          {me.has_password ? "New password" : "Set a password"}{" "}
          <span className="hint">at least 10 characters</span>
          <input
            type="password"
            autoComplete="new-password"
            minLength={10}
            value={next}
            onChange={(e) => setNext(e.target.value)}
            required
          />
        </label>
        <label>
          Repeat new password
          <input
            type="password"
            autoComplete="new-password"
            value={repeat}
            onChange={(e) => setRepeat(e.target.value)}
            required
          />
        </label>
        <div className="actions">
          <Button type="submit" disabled={busy}>
            {busy ? "Saving…" : "Save password"}
          </Button>
          {message && <span className="ok">{message}</span>}
          {error && <span className="error">{error}</span>}
        </div>
      </form>
    </section>
  );
}
