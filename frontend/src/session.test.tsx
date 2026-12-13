import { describe, expect, it } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { SessionProvider, useSession } from "./session";
import { navFor } from "./nav";

function Probe() {
  const s = useSession();
  return (
    <div>
      <span data-testid="user">{s.user?.username ?? "none"}</span>
      <span data-testid="cache">{s.cache.size}</span>
      <button onClick={() => { s.cache.set("/overview", { secret: 1 }); s.signIn("tok", { username: "ana", role: "analyst" }); }}>in</button>
      <button onClick={() => s.signOut()}>out</button>
    </div>
  );
}

describe("session isolation", () => {
  it("drops the token and every cached response on sign-out", () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    act(() => screen.getByText("in").click());
    expect(screen.getByTestId("user")).toHaveTextContent("ana");
    expect(screen.getByTestId("cache")).toHaveTextContent("1");
    act(() => screen.getByText("out").click());
    expect(screen.getByTestId("user")).toHaveTextContent("none");
    expect(screen.getByTestId("cache")).toHaveTextContent("0");
  });
});

describe("role-based navigation", () => {
  it("hides audit from analysts and viewers, shows it to admins", () => {
    const labels = (r: "viewer" | "analyst" | "admin") => navFor(r).map((n) => n.label);
    expect(labels("viewer")).not.toContain("Audit log");
    expect(labels("analyst")).not.toContain("Audit log");
    expect(labels("admin")).toContain("Audit log");
    expect(labels("viewer")).toContain("Assistant");
  });
});
