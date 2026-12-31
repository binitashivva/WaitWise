import { apiFetch } from "./client";
import { newRequestId } from "../lib/requestId";
import type {
  AdminUser,
  AuditAction,
  AuditChange,
  Doctor,
  Hours,
  Role,
  Schedule,
  UserChanges,
  Identity,
  NewLinkResult,
  Predictions,
  QueueView,
  VisitCreated,
} from "./types";

export function login(username: string, password: string): Promise<Identity> {
  return apiFetch<Identity>("/auth/login", { method: "POST", body: { username, password } });
}

export function logout(): Promise<void> {
  return apiFetch<void>("/auth/logout", { method: "POST" });
}

export function me(auto: boolean): Promise<Identity> {
  return apiFetch<Identity>("/auth/me", { auto });
}

export function doctors(auto: boolean): Promise<Doctor[]> {
  return apiFetch<Doctor[]>("/doctors", { auto });
}

export function queue(doctorId: string, day: string, auto: boolean): Promise<QueueView> {
  return apiFetch<QueueView>(`/queues/${doctorId}/${day}`, { auto });
}

export function predictions(doctorId: string, day: string, auto: boolean): Promise<Predictions> {
  return apiFetch<Predictions>(`/predictions/${doctorId}/${day}`, { auto });
}

export function registerWalkIn(
  doctorId: string,
  patientType: string | null,
  requestId: string = newRequestId(),
): Promise<VisitCreated> {
  return apiFetch<VisitCreated>("/visits/walk-ins", {
    method: "POST",
    body: { request_id: requestId, doctor_id: doctorId, patient_type: patientType },
  });
}

export function bookOnline(
  doctorId: string,
  patientType: string | null,
  slot: string,
  requestId: string = newRequestId(),
): Promise<VisitCreated> {
  return apiFetch<VisitCreated>("/visits/bookings", {
    method: "POST",
    body: { request_id: requestId, doctor_id: doctorId, patient_type: patientType, slot },
  });
}

function onVisit(path: string) {
  return (visitId: string, requestId: string = newRequestId()): Promise<unknown> =>
    apiFetch(`/visits/${visitId}/${path}`, { method: "POST", body: { request_id: requestId } });
}

export const markArrived = onVisit("arrive");
export const cancelVisit = onVisit("cancel");
export const confirmNoShow = onVisit("confirm-no-show");
export const restoreNoShow = onVisit("restore-no-show");

export function replaceLink(
  visitId: string,
  requestId: string = newRequestId(),
): Promise<NewLinkResult> {
  return apiFetch<NewLinkResult>(`/visits/${visitId}/new-link`, {
    method: "POST",
    body: { request_id: requestId },
  });
}

function onQueue(path: string) {
  return (
    doctorId: string,
    args: Record<string, unknown> = {},
    requestId: string = newRequestId(),
  ): Promise<unknown> =>
    apiFetch(`/queues/${doctorId}/${path}`, {
      method: "POST",
      body: { request_id: requestId, ...args },
    });
}

export const callNext = onQueue("call-next");
export const callOutOfOrder = onQueue("call-out-of-order");
export const finishConsultation = onQueue("finish-consultation");
export const reportEmergency = onQueue("emergencies/report");
export const startEmergency = onQueue("emergencies/start");
export const finishEmergency = onQueue("emergencies/finish");
export const reportUnavailable = onQueue("availability/unavailable");
export const reportAvailable = onQueue("availability/available");

// ----- admin ---------------------------------------------------------------------------------
// Creating and changing users and doctors carries no request_id, so it is never retried.

export function adminUsers(auto: boolean): Promise<AdminUser[]> {
  return apiFetch<AdminUser[]>("/admin/users", { auto });
}

export function createUser(body: {
  username: string;
  password: string;
  role: Role;
  doctor_id: string | null;
}): Promise<AdminUser> {
  return apiFetch<AdminUser>("/admin/users", { method: "POST", body });
}

export function updateUser(userId: number, changes: UserChanges): Promise<AdminUser> {
  return apiFetch<AdminUser>(`/admin/users/${userId}`, { method: "PATCH", body: changes });
}

export function adminDoctors(auto: boolean): Promise<Doctor[]> {
  return apiFetch<Doctor[]>("/admin/doctors", { auto });
}

export function specialties(auto: boolean): Promise<string[]> {
  return apiFetch<string[]>("/admin/specialties", { auto });
}

export function createDoctor(doctorId: string, specialization: string): Promise<Doctor> {
  return apiFetch<Doctor>("/admin/doctors", {
    method: "POST",
    body: { doctor_id: doctorId, specialization },
  });
}

export function setDoctorActive(doctorId: string, active: boolean): Promise<Doctor> {
  return apiFetch<Doctor>(`/admin/doctors/${doctorId}`, { method: "PATCH", body: { active } });
}

export function schedule(doctorId: string, auto: boolean): Promise<Schedule> {
  return apiFetch<Schedule>(`/admin/schedules/${doctorId}`, { auto });
}

export function setWeeklyHours(
  doctorId: string,
  weekday: number,
  hours: Hours | null,
  requestId: string,
): Promise<{ dates_with_a_queue: string[] }> {
  return apiFetch(`/admin/schedules/${doctorId}/weekly/${weekday}`, {
    method: "PUT",
    body: { request_id: requestId, hours },
  });
}

export function setDateHours(
  doctorId: string,
  day: string,
  hours: Hours | null,
  requestId: string,
): Promise<unknown> {
  return apiFetch(`/admin/schedules/${doctorId}/dates/${day}`, {
    method: "PUT",
    body: { request_id: requestId, hours },
  });
}

function history<T>(path: string) {
  return (beforeId: number | null, limit: number, auto: boolean): Promise<T[]> => {
    const before = beforeId === null ? "" : `&before_id=${beforeId}`;
    return apiFetch<T[]>(`${path}?limit=${limit}${before}`, { auto });
  };
}

export const auditActions = history<AuditAction>("/admin/audit/actions");
export const auditChanges = history<AuditChange>("/admin/audit/changes");
