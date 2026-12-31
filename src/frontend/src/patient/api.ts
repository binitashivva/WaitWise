// The only request the patient page makes: GET /p/{code}, without cookies. The code is never
// stored, logged or put in an error.

export type PatientStatus =
  | "booked"
  | "waiting"
  | "in_consultation"
  | "seen"
  | "cancelled"
  | "no_show";

export interface PatientVisit {
  token_number: number;
  status: PatientStatus;
  booked_time: string | null;
  waiting_range: { from: string; to: string } | null;
  patients_ahead: number | null;
  last_updated: string | null;
  rough_estimate: boolean;
}

export type VisitAnswer =
  | { kind: "ok"; visit: PatientVisit }
  | { kind: "invalid" }
  | { kind: "offline" };

export function codeFromPath(path: string): string | null {
  return /^\/patient\/([A-Za-z0-9_-]{1,64})\/?$/.exec(path)?.[1] ?? null;
}

export async function fetchVisit(code: string, signal: AbortSignal): Promise<VisitAnswer> {
  try {
    const response = await fetch(`/p/${code}`, {
      credentials: "omit",
      cache: "no-store",
      signal,
    });
    if (response.status === 404) return { kind: "invalid" };
    if (!response.ok) return { kind: "offline" };
    return { kind: "ok", visit: (await response.json()) as PatientVisit };
  } catch {
    return { kind: "offline" };
  }
}
