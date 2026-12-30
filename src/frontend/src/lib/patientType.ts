// "Not known" is a real choice staff can make; it sends null, never a preselected default.
export const PATIENT_TYPE_OPTIONS = ["New", "Follow-up", "Report review", "Not known"] as const;
export type PatientTypeOption = (typeof PATIENT_TYPE_OPTIONS)[number];

export function toPatientType(option: PatientTypeOption | ""): string | null {
  return option === "Not known" || option === "" ? null : option;
}
