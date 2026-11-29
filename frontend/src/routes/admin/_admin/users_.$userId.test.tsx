import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, expect, it, vi } from "vitest";
import {
  adminClearLoginLockout,
  getAdminCustomFields,
  getAdminUser,
  getAdminUserClients,
  getAdminUserEvents,
  getAdminUserSessions,
  revokeAdminUserSession,
  updateAdminUser,
} from "@/lib/api";
import {
  adminUserDetail,
  customFieldDefinition,
  paginated,
  user,
  userClient,
  userSession,
} from "@/test/fixtures";
import { renderRoute } from "@/test/render";
import { Route } from "./users_.$userId";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  adminClearLoginLockout: vi.fn(),
  getAdminCustomFields: vi.fn(),
  getAdminUser: vi.fn(),
  getAdminUserClients: vi.fn(),
  getAdminUserEvents: vi.fn(),
  getAdminUserSessions: vi.fn(),
  revokeAdminUserSession: vi.fn(),
  updateAdminUser: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

beforeEach(() => {
  vi.mocked(getAdminUser).mockResolvedValue(adminUserDetail());
  vi.mocked(getAdminUserEvents).mockResolvedValue(paginated([]));
  vi.mocked(getAdminUserSessions).mockResolvedValue([userSession()]);
  vi.mocked(getAdminUserClients).mockResolvedValue([]);
  vi.mocked(revokeAdminUserSession).mockResolvedValue(undefined);
});

function render() {
  return renderRoute(Route, { path: "/admin/users/u1", routePath: "/admin/users/$userId" });
}

it("describes a session's device and addresses", async () => {
  render();

  const row = (await screen.findByText(/Chrome on Windows/)).closest("div");
  expect(row).not.toBeNull();
  expect(within(row as HTMLElement).getByText("203.0.113.7")).toBeTruthy();
});

it("revokes a session", async () => {
  render();

  await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: "Sign out" }));

  expect(revokeAdminUserSession).toHaveBeenCalledWith("u1", userSession().id);
});

it("does not offer to revoke the admin's own session", async () => {
  vi.mocked(getAdminUserSessions).mockResolvedValue([userSession({ current: true })]);
  render();

  await screen.findByText("Your session");
  expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
});

it("hides the unlock button while sign-in is allowed", async () => {
  render();

  await screen.findByText(/Chrome on Windows/);
  expect(screen.queryByRole("button", { name: "Unlock sign-in" })).toBeNull();
});

it("unlocks a locked sign-in", async () => {
  vi.mocked(getAdminUser).mockResolvedValue(adminUserDetail({ login_locked: true }));
  vi.mocked(adminClearLoginLockout).mockResolvedValue(undefined);
  render();

  expect(await screen.findByText("Locked: too many wrong passwords")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Unlock sign-in" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: "Confirm" }));

  expect(adminClearLoginLockout).toHaveBeenCalledWith("u1");
  expect(toast.success).toHaveBeenCalledWith("Sign-in unlocked");
});

it("lists the clients the user was seen with", async () => {
  vi.mocked(getAdminUserClients).mockResolvedValue([
    userClient({
      id: "c1",
      user_agent: "curl/8.10.1",
      category: "automation",
      source: "token",
      token_name: "solver",
    }),
    userClient({ id: "c2", user_agent: "" }),
  ]);
  render();

  expect(await screen.findByText("curl/8.10.1")).toBeTruthy();
  expect(screen.getByText("Automation")).toBeTruthy();
  expect(screen.getByText("API token: solver")).toBeTruthy();
  expect(screen.getByText("No user-agent sent")).toBeTruthy();
  expect(getAdminUserClients).toHaveBeenCalledWith("u1");
});

it("flags clients that sent agent signals", async () => {
  vi.mocked(getAdminUserClients).mockResolvedValue([
    userClient({ category: "ai", signature_agent: "chatgpt.com", platform_mismatch: true }),
  ]);
  render();

  expect(await screen.findByText("Signed by chatgpt.com")).toBeTruthy();
  expect(screen.getByText("Platform mismatch")).toBeTruthy();
});

it("says so when no client was recorded", async () => {
  render();

  expect(await screen.findByText("No client recorded yet.")).toBeTruthy();
});

it("saves custom field values with the user in one request", async () => {
  const discord = customFieldDefinition({ id: "d1" });
  const city = customFieldDefinition({ id: "d2", name: "city", label: "City" });
  vi.mocked(getAdminUser).mockResolvedValue(
    adminUserDetail({
      custom_field_values: [
        { id: "v1", definition: discord, user_id: "u1", team_id: null, value: "player#1" },
      ],
    }),
  );
  vi.mocked(getAdminCustomFields).mockResolvedValue(paginated([discord, city]));
  vi.mocked(updateAdminUser).mockResolvedValue({ ...user({ id: "u1" }), sessions_revoked: false });
  render();

  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.type(await within(dialog).findByLabelText("City"), "Paris");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

  expect(updateAdminUser).toHaveBeenCalledTimes(1);
  expect(updateAdminUser).toHaveBeenCalledWith(
    "u1",
    expect.objectContaining({ custom_fields: { d1: "player#1", d2: "Paris" } }),
  );
});

async function saveProfile(sessionsRevoked: boolean, role?: string) {
  vi.mocked(getAdminCustomFields).mockResolvedValue(paginated([]));
  vi.mocked(updateAdminUser).mockResolvedValue({
    ...user({ id: "u1" }),
    sessions_revoked: sessionsRevoked,
  });
  render();
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog");
  if (role) await userEvent.selectOptions(within(dialog).getByDisplayValue("user"), role);
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
}

it("tells the admin a promoted user was signed out", async () => {
  await saveProfile(true, "admin");

  expect(updateAdminUser).toHaveBeenCalledWith("u1", expect.objectContaining({ role: "admin" }));
  expect(toast.success).toHaveBeenCalledWith("User saved", {
    description: "player was signed out everywhere and must sign in again.",
  });
});

it("says nothing about sessions when the role is unchanged", async () => {
  await saveProfile(false);

  expect(toast.success).toHaveBeenCalledWith("User saved", { description: undefined });
});

it("only sends the username when the admin changed it", async () => {
  await saveProfile(false);

  expect(updateAdminUser).toHaveBeenCalledWith(
    "u1",
    expect.objectContaining({ username: undefined }),
  );
});
