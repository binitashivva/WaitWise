// A fresh id for every distinct action, matching the backend's request_id contract: a retry of
// the *same* attempt reuses the id; a genuinely new action always gets a new one.
export function newRequestId(): string {
  return crypto.randomUUID();
}
