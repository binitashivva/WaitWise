import { describe, expect, it } from "vitest";
import { addDays, clockTime, clockTimeWithSeconds, formatDate } from "./format";

describe("clockTime", () => {
  it("slices HH:MM out of a naive hospital-local string, never re-parsing it", () => {
    expect(clockTime("2026-12-29T11:05:00")).toBe("11:05");
  });

  it("returns null for null or empty input instead of the literal string 'null'", () => {
    expect(clockTime(null)).toBeNull();
    expect(clockTime(undefined)).toBeNull();
    expect(clockTime("")).toBeNull();
  });
});

describe("clockTimeWithSeconds", () => {
  it("slices HH:MM:SS", () => {
    expect(clockTimeWithSeconds("2026-12-29T11:05:42")).toBe("11:05:42");
  });
});

describe("formatDate", () => {
  it("shows a plain calendar date as 'Mon 28 Dec 2026'", () => {
    expect(formatDate("2026-12-28")).toBe("Mon 28 Dec 2026");
  });

  it("is correct at a year boundary", () => {
    expect(formatDate("2027-01-01")).toBe("Fri 1 Jan 2027");
  });

  it("returns an empty string for null or empty input", () => {
    expect(formatDate(null)).toBe("");
    expect(formatDate(undefined)).toBe("");
    expect(formatDate("")).toBe("");
  });

  it("adds days across a month and a year", () => {
    expect(addDays("2026-12-30", 2)).toBe("2027-01-01");
    expect(addDays("2027-02-28", 1)).toBe("2027-03-01");
  });
});
