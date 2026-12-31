// Every word the patient sees, so another language can be added here.
import type { PatientStatus } from "./api";

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

/** "10:35" or "...T10:35:00" -> "10:35 am". The server's hospital time, never converted. */
function time(value: string): string {
  const [hour, minute] = value.slice(value.indexOf("T") + 1).split(":").map(Number);
  return `${hour % 12 || 12}:${String(minute).padStart(2, "0")} ${hour < 12 ? "am" : "pm"}`;
}

/** "2026-12-28T11:00:00" -> "Mon 28 Dec 2026, 11:00 am" */
function dateTime(value: string): string {
  const [year, month, day] = value.slice(0, 10).split("-").map(Number);
  const weekday = WEEKDAYS[new Date(Date.UTC(year, month - 1, day)).getUTCDay()];
  return `${weekday} ${day} ${MONTHS[month - 1]} ${year}, ${time(value)}`;
}

const STATUS: Record<PatientStatus, string> = {
  booked:
    "Your appointment is booked. Please arrive 5–10 minutes early and tell reception you are " +
    "here. You will see an estimated time after you arrive. If your booked time has passed, " +
    "please speak to reception.",
  waiting: "You are in the queue.",
  in_consultation: "Your consultation is in progress.",
  seen: "Your visit is complete. Thank you.",
  cancelled: "This visit has been cancelled. Please speak to reception.",
  no_show: "You are marked as not arrived. Please speak to reception.",
};

export const TEXT = {
  heading: "Your visit",
  token: "Your token",
  status: STATUS,
  estimatedStart: "Estimated start",
  range: (from: string, to: string) => `${time(from)} – ${time(to)}`,
  isEstimate: "This is an estimate and can change.",
  rough: "Rough estimate: this may be less accurate than usual.",
  noEstimate: "No estimate is available right now. Please ask reception if you need help.",
  ahead: (count: number) => `Patients ahead: ${count}`,
  booked: (value: string) => `Booked: ${dateTime(value)}`,
  updated: (value: string) => `Estimate last updated: ${dateTime(value)}`,
  loading: "Checking your visit…",
  invalid:
    "This link is not valid. It may have expired or been replaced. Please ask reception.",
  offline:
    "We cannot connect right now. We will try again. Please ask reception if you need help now.",
  tryAgain: "Try again",
};
