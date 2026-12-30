import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { LinkDisplay } from "./LinkDisplay";

describe("LinkDisplay", () => {
  it("shows staff a /patient/ link, not the /p/ data endpoint the server returned", () => {
    render(<LinkDisplay doctorId="D-CAR-01" tokenNumber={5} patientLink="/p/abc123" onClose={() => {}} />);
    expect(
      screen.getByText(`${window.location.origin}/patient/abc123`),
    ).toBeInTheDocument();
    expect(screen.queryByText(/\/p\/abc123/)).not.toBeInTheDocument();
  });
});
