// The history in plain words. Only known fields are ever put into a line: never a password, a
// patient link or its code, or raw JSON.

import type { AuditAction, AuditChange, Hours } from "../api/types";
import { clockTime, formatDate, WEEKDAY_NAMES } from "./format";

/** Free text typed by staff (a reason) could hold a pasted patient link or its code. */
export function withoutLinks(text: string): string {
  return text
    .replace(/(https?:\/\/\S*?)?\/p(atient)?\/[A-Za-z0-9_-]+\/?/g, "[link removed]")
    .replace(/(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])/g, "[link removed]");
}

export function hoursText(hours: Hours | null): string {
  if (!hours) return "day off";
  const breaks = hours.breaks.map(([from, to]) => `${from}–${to}`).join(", ");
  return `${hours.shift_start}–${hours.shift_end}${breaks ? `, breaks ${breaks}` : ", no breaks"}`;
}

const token = (n: number | null) => (n === null ? "a patient" : `token ${n}`);
const readable = (name: string) => name.replace(/[^A-Za-z0-9]+/g, " ").trim().slice(0, 40);

export function actionText(entry: AuditAction): string {
  const who = entry.username ? `${entry.username} (${entry.role})` : "The system";
  const patient = token(entry.token_number);
  const flagged = entry.no_show_flagged.length
    ? `token ${entry.no_show_flagged.join(", ")} as a possible no-show`
    : null;
  const reason = entry.reason ? ` Reason: ${withoutLinks(entry.reason)}` : "";
  const what: Record<string, string> = {
    book_online: `booked ${clockTime(entry.booked_time) ?? "an online slot"} for ${patient}`,
    register_walk_in: `registered a walk-in, ${patient}`,
    mark_arrived: `marked ${patient} as arrived`,
    cancel: `cancelled ${patient}`,
    confirm_no_show: `confirmed ${patient} as a no-show`,
    restore_no_show: `restored ${patient} from no-show`,
    report_unavailable: "marked the doctor unavailable",
    report_available: "marked the doctor available",
    report_emergency: "reported an emergency",
    start_emergency: "started an emergency",
    finish_emergency: "finished an emergency",
    call_next: `called ${patient} in`,
    call_out_of_order: `called ${patient} in out of order`,
    finish_consultation: `finished the consultation with ${patient}`,
    change_schedule: `changed the day's hours${entry.hours ? ` to ${hoursText(entry.hours)}` : ""}`,
    advance_to: flagged ? `automatically flagged ${flagged}` : "automatically updated the queue",
  };
  const known = Object.hasOwn(what, entry.action);
  const line = known ? what[entry.action] : `did something else (${readable(entry.action)})`;
  const also = flagged && entry.action !== "advance_to" ? ` The system also flagged ${flagged}.` : "";
  return `${entry.doctor_id}, ${formatDate(entry.date)}: ${who} ${line}.${also}${reason}`;
}

export function changeText(entry: AuditChange): string {
  const who = entry.username ?? "The system";
  const details = entry.details;
  const hours = hoursText((details.hours ?? null) as Hours | null);
  switch (entry.action) {
    case "create_user": {
      const linked = details.doctor_id ? `, linked to ${details.doctor_id}` : "";
      return `${who} created the account ${entry.target} (${details.role}${linked}).`;
    }
    case "update_user": {
      const parts: string[] = [];
      if (details.role) parts.push(`role is now ${details.role}`);
      if ("doctor_id" in details) {
        parts.push(details.doctor_id ? `linked to ${details.doctor_id}` : "no linked doctor");
      }
      if ("active" in details) parts.push(details.active ? "activated" : "deactivated");
      if (details.password_changed) parts.push("password changed");
      return `${who} changed the account ${entry.target}: ${parts.join(", ") || "nothing new"}.`;
    }
    case "create_doctor":
      return `${who} added the doctor ${entry.target} (${details.specialization}).`;
    case "update_doctor":
      return `${who} ${details.active ? "activated" : "deactivated"} the doctor ${entry.target}.`;
    case "set_schedule": {
      const [doctor, day] = entry.target.split(" ");
      return `${who} set ${doctor}'s hours on ${formatDate(day)}: ${hours}.`;
    }
    case "set_weekly_hours": {
      const [doctor, , weekday] = entry.target.split(" ");
      return `${who} set ${doctor}'s usual ${WEEKDAY_NAMES[Number(weekday)]} hours: ${hours}.`;
    }
    case "new_link": {
      // The target is a visit ID: show the token number instead.
      const visit =
        entry.token_number === null
          ? "a visit"
          : `token ${entry.token_number} (${entry.doctor_id}, ${formatDate(entry.date)})`;
      return `${who} replaced the patient link for ${visit}.`;
    }
    default:
      return `${who} made another kind of change (${readable(entry.action)}).`;
  }
}
