import { afterEach, describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const handler: Handler = (url) => {
  const path = url.replace(/^\/api/, "").split("?")[0];
  if (path === "/tasks/access") return { body: { username: "test", admin: false, locations: ["LOC-A"], supervises: [] } };
  if (path === "/tasks") return { body: { items: [], total: 0, page: 1, page_size: 25, locations: ["LOC-A"], today: "2026-02-01", data_as_of: null } };
  return undefined;
};

describe("new task form", () => {
  it("keeps the title and the note each in a field of their own, and ties a validation message to the field it is about", async () => {
    const { user } = await signInAs("viewer", "/tasks", handler);
    await user.click(await screen.findByRole("button", { name: "New task" }));
    const title = screen.getByLabelText("Title"), note = screen.getByLabelText("Note (optional)");
    expect(title.closest(".field")).not.toBeNull();
    expect(note.closest(".field")).not.toBeNull();
    expect(title.closest(".field")).not.toBe(note.closest(".field"));

    await user.click(screen.getByRole("button", { name: "Save task" }));
    expect(title).toHaveAttribute("aria-invalid", "true");
    expect(title).toHaveAccessibleDescription("Give the task a title of at least 3 characters.");
    expect(title).toHaveFocus();
    expect(note).not.toHaveAttribute("aria-invalid");

    await user.type(title, "Check the shelf");
    expect(title).not.toHaveAttribute("aria-invalid");      // corrected: no longer called wrong
    expect(screen.queryByRole("alert")).toBeNull();
    await user.type(note, "ab");
    await user.click(screen.getByRole("button", { name: "Save task" }));
    expect(note).toHaveAttribute("aria-invalid", "true");
    expect(note).toHaveAccessibleDescription("A note needs at least 3 characters.");
    expect(note).toHaveFocus();
    expect(title).not.toHaveAttribute("aria-invalid");
    expect(title).not.toHaveAccessibleDescription();
  });
});
