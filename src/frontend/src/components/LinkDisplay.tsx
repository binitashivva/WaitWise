import { useState } from "react";

interface LinkDisplayProps {
  tokenNumber?: number;
  patientLink: string;
  onClose: () => void;
}

/** Shown right after registering or booking, and after replacing a link. */
export function LinkDisplay({ tokenNumber, patientLink, onClose }: LinkDisplayProps) {
  const [copied, setCopied] = useState(false);
  const fullUrl = `${window.location.origin}${patientLink}`;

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
      {tokenNumber != null && (
        <p>
          Token number: <strong>{tokenNumber}</strong>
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
