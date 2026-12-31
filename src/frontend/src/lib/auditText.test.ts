import { describe, expect, it } from "vitest";
import { actionText, changeText, withoutLinks } from "./auditText";
import type { AuditAction, AuditChange } from "../api/types";

const CODE = "Ab3_dEf-".repeat(5) + "xyz"; // 43 characters, the shape of a link code

const ACTION: AuditAction = {
  id: 1, at: "2026-12-29T09:05:00", doctor_id: "D-CAR-01", date: "2026-12-29",
  action: "call_next", username: "n1", role: "Nurse", reason: null, token_number: 3,
  no_show_flagged: [], booked_time: null, hours: null,
};
const CHANGE: AuditChange = {
  id: 1, at: "2026-12-29T09:05:00", username: "a1", action: "update_user", target: "r1",
  details: {}, token_number: null, doctor_id: null, date: null,
};

describe("history wording", () => {
  it("says who did what to which token", () => {
    expect(actionText(ACTION)).toBe("D-CAR-01, Tue 29 Dec 2026: n1 (Nurse) called token 3 in.");
    expect(actionText({ ...ACTION, action: "advance_to", username: null, token_number: null,
      no_show_flagged: [2, 5] })).toContain(
      "The system automatically flagged token 2, 5 as a possible no-show.");
  });

  it("never shows a password, a link, a code or raw JSON", () => {
    const lines = [
      actionText({ ...ACTION, action: "call_out_of_order",
        reason: `sent http://127.0.0.1:8000/patient/${CODE} and /p/short1 and ${CODE}` }),
      changeText({ ...CHANGE, details: { password_changed: true, password: "hunter2hunter2",
        request_id: "abc-request", link_hash: "feedbeef" } }),
      changeText({ ...CHANGE, action: "new_link", target: "V-D-CAR-01-20261229-003",
        details: { code: CODE, patient_link: `/p/${CODE}` }, token_number: 3,
        doctor_id: "D-CAR-01", date: "2026-12-29" }),
      changeText({ ...CHANGE, action: "something_else", target: CODE,
        details: { nested: { code: CODE } } }),
      actionText({ ...ACTION, action: "brand_new_thing" }),
    ];
    for (const line of lines) {
      expect(line).not.toContain(CODE);
      expect(line).not.toMatch(/hunter2|feedbeef|abc-request|short1|\/p\/|\/patient\/|[{}]|V-D-CAR/);
    }
    expect(lines[1]).toBe("a1 changed the account r1: password changed.");
    expect(lines[2]).toContain("replaced the patient link for token 3");
  });

  it("still gives an unknown kind of action or change a readable line", () => {
    expect(actionText({ ...ACTION, action: "brand_new_thing" })).toContain(
      "did something else (brand new thing).");
    expect(actionText({ ...ACTION, action: "constructor" })).toContain("did something else");
    expect(changeText({ ...CHANGE, action: "brand_new_change" })).toBe(
      "a1 made another kind of change (brand new change).");
  });

  it("words changed hours, and keeps an ordinary reason", () => {
    const hours = { shift_start: "09:00", shift_end: "17:00",
      breaks: [["13:00", "14:00"]] as [string, string][] };
    expect(changeText({ ...CHANGE, action: "set_weekly_hours", target: "D-CAR-01 weekday 0",
      details: { hours } })).toBe(
      "a1 set D-CAR-01's usual Monday hours: 09:00–17:00, breaks 13:00–14:00.");
    expect(changeText({ ...CHANGE, action: "set_schedule", target: "D-CAR-01 2026-12-31",
      details: { hours: null } })).toBe("a1 set D-CAR-01's hours on Thu 31 Dec 2026: day off.");
    expect(withoutLinks("doctor's request, token 4")).toBe("doctor's request, token 4");
  });
});
