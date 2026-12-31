import { useState } from "react";
import { formatDate } from "../lib/format";

interface LinkDisplayProps {
  doctorId: string;
  tokenNumber: number;
  /** The visit's day, given when it is not today. */
  date?: string;
  patientLink: string;
  onClose: () => void;
}

/** Shown right after registering or booking, and after replacing a link. `patientLink` is the
 * server's own data endpoint (`/p/{code}`); staff are shown and given `/patient/{code}` instead
 * -- the same code, at the page meant for a person to open, not the read-only JSON endpoint. */
export function LinkDisplay({
  doctorId,
  tokenNumber,
  date,
  patientLink,
  onClose,
}: LinkDisplayProps) {
  const [copied, setCopied] = useState(false);
  const code = patientLink.replace(/^\/p\//, "");
  const fullUrl = `${window.location.origin}/patient/${code}`;

  async function copy() {
    try {
      await navigator.clipboard.writeText(fullUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="link-display">
      <p>
        Doctor: <strong data-testid="link-doctor">{doctorId}</strong> · Token number:{" "}
        <strong data-testid="link-token-number">{tokenNumber}</strong>
      </p>
      {date && (
        <p>
          Visit date: <strong data-testid="link-date">{formatDate(date)}</strong>
        </p>
      )}
      <p className="link-display-url">{fullUrl}</p>
      <div className="link-display-actions">
        <button type="button" onClick={copy}>
          {copied ? "Copied!" : "Copy link"}
        </button>
        <button type="button" onClick={onClose}>
          Done
        </button>
      </div>
    </div>
  );
}
