import { http, HttpResponse } from "msw";
import {
  DOCTORS,
  EMPTY_PREDICTIONS,
  IDENTITY_RECEPTION,
  QUEUE_WITH_PATIENTS,
} from "./fixtures";

export function errorBody(code: string, message: string) {
  return { error: { code, message } };
}

export const handlers = [
  http.post("/auth/login", () => HttpResponse.json(IDENTITY_RECEPTION)),
  http.post("/auth/logout", () => new HttpResponse(null, { status: 204 })),
  http.get("/auth/me", () => HttpResponse.json(IDENTITY_RECEPTION)),
  http.get("/doctors", () => HttpResponse.json(DOCTORS)),
  http.get("/queues/:doctorId/:day", () => HttpResponse.json(QUEUE_WITH_PATIENTS)),
  http.get("/predictions/:doctorId/:day", () => HttpResponse.json(EMPTY_PREDICTIONS)),
  http.post("/visits/walk-ins", () =>
    HttpResponse.json({ visit_id: "V-9", token_number: 9, patient_link: "/p/abc" }),
  ),
  http.post("/visits/bookings", () =>
    HttpResponse.json({ visit_id: "V-10", token_number: 10, patient_link: "/p/def" }),
  ),
  http.post("/visits/:visitId/arrive", () => HttpResponse.json({})),
  http.post("/visits/:visitId/cancel", () => HttpResponse.json({})),
  http.post("/visits/:visitId/confirm-no-show", () => HttpResponse.json({})),
  http.post("/visits/:visitId/restore-no-show", () => HttpResponse.json({})),
  http.post("/visits/:visitId/new-link", () => HttpResponse.json({ visit_id: "V-1", patient_link: "/p/new" })),
  http.post("/queues/:doctorId/call-next", () => HttpResponse.json({})),
  http.post("/queues/:doctorId/call-out-of-order", () => HttpResponse.json({})),
  http.post("/queues/:doctorId/finish-consultation", () => HttpResponse.json({})),
  http.post("/queues/:doctorId/emergencies/report", () => HttpResponse.json({})),
  http.post("/queues/:doctorId/emergencies/start", () => HttpResponse.json({})),
  http.post("/queues/:doctorId/emergencies/finish", () => HttpResponse.json({})),
  http.post("/queues/:doctorId/availability/unavailable", () => HttpResponse.json({})),
  http.post("/queues/:doctorId/availability/available", () => HttpResponse.json({})),
];
