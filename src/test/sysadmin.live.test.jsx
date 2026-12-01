/* Live check of the System Administration console against a real backend loaded with the sample family, where
   mary@example.com is the platform owner. Skipped unless FR_LIVE_API is set. Run from backend/:
       .venv\Scripts\python scripts/live_sync_check.py src/test/sysadmin.live.test.jsx
   Every figure and change below goes through the real API and database; nothing is a test double. */
import { configure, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeAll, describe, expect, it, vi } from "vitest";
import App from "../App.jsx";
import { ModalProvider } from "../components/Modal";
import { ToastProvider } from "../components/Toasts";
import { api, setToken } from "../lib/api";
import { PlatformProvider } from "../lib/PlatformProvider";
import { SessionProvider } from "../lib/SessionProvider";
import { StoreProvider } from "../lib/StoreProvider";

const LIVE = !!process.env.FR_LIVE_API;
configure({ asyncUtilTimeout: 10000 });
vi.setConfig({ testTimeout: 60_000 });  // each flow is several real requests and screens

async function signIn(email, password = "familyroots123") {
  setToken(null);
  const { access_token } = await api("/auth/login", { body: { email, password }, auth: false });
  setToken(access_token);
}

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <StoreProvider><SessionProvider><PlatformProvider><ToastProvider><ModalProvider><App /></ModalProvider></ToastProvider></PlatformProvider></SessionProvider></StoreProvider>
    </MemoryRouter>,
  );
}

describe.skipIf(!LIVE)("System Administration (live)", () => {
  let anna;
  beforeAll(async () => {
    await signIn("mary@example.com");
    anna = (await api("/system-admin/users?q=anna%40example.com")).items[0];
  });

  it("refuses a family Admin who isn't a System Administrator, on the server too", async () => {
    await signIn("sarah@example.com");
    await expect(api("/system-admin/overview")).rejects.toMatchObject({ status: 403 });
    const { unmount } = renderAt("/system-admin");
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "System Administration" })).not.toBeInTheDocument());
    unmount();
    await signIn("mary@example.com");
  });

  it("shows the owner the platform's real figures", async () => {
    const { stats } = await api("/system-admin/overview");
    renderAt("/system-admin");
    const tile = (await screen.findByText("Registered users")).closest("div");
    await waitFor(() => expect(tile).toHaveTextContent(String(stats.users_total)));
    expect(screen.getByText("Family groups").closest("div")).toHaveTextContent(String(stats.families_total));
  });

  it("suspends and reactivates an account from its page, and the audit log records both", async () => {
    renderAt(`/system-admin/users/${anna.id}`);
    await userEvent.click(await screen.findByRole("button", { name: "Suspend" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Live check");
    await userEvent.click(within(dialog).getByRole("button", { name: "Suspend account" }));
    await screen.findByRole("button", { name: "Reactivate" });
    expect((await api(`/system-admin/users/${anna.id}`)).status).toBe("suspended");
    await expect(api("/auth/login", { body: { email: "anna@example.com", password: "familyroots123" }, auth: false })).rejects.toMatchObject({ status: 403 });

    await userEvent.click(screen.getByRole("button", { name: "Reactivate" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Reactivate" }));
    await screen.findByRole("button", { name: "Suspend" });
    expect((await api(`/system-admin/users/${anna.id}`)).status).toBe("active");
    // Administrative entries only: the refused sign-in above is in the log too, as a security event.
    const log = await api(`/system-admin/audit-logs?category=admin&resource_type=user&resource_id=${anna.id}`);
    expect(log.items.map((e) => e.action).slice(0, 2)).toEqual(["user.reactivate", "user.suspend"]);
  });

  it("searches users through the filters", async () => {
    renderAt("/system-admin/users");
    await userEvent.type(await screen.findByLabelText("Search"), "anna");
    await userEvent.click(screen.getByRole("button", { name: "Apply" }));
    const table = await screen.findByRole("table", { name: "User accounts" });
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(2));  // header + Anna
    expect(within(table).getByText("anna@example.com")).toBeInTheDocument();
  });

  it("creates and withdraws an administrator invitation", async () => {
    renderAt("/system-admin/administrators");
    await userEvent.click(await screen.findByRole("button", { name: "Invite an administrator" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Email address"), "live-helper@example.org");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /View users/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Create invitation" }));
    expect(await within(screen.getByRole("dialog")).findByDisplayValue(/#\/system-admin\/accept\?token=/)).toBeInTheDocument();
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Done" }));
    const row = (await screen.findByText("live-helper@example.org")).closest("tr");
    await userEvent.click(within(row).getByRole("button", { name: "Withdraw" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Withdraw" }));
    await waitFor(async () => {
      const inv = (await api("/system-admin/invitations")).find((i) => i.email === "live-helper@example.org");
      expect(inv.status).toBe("revoked");
    });
  });

  it("publishes an announcement that members then see", async () => {
    renderAt("/system-admin/announcements");
    await userEvent.click(await screen.findByRole("button", { name: "New announcement" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Title"), "Live check notice");
    await userEvent.type(within(dialog).getByLabelText("Message"), "From the live test.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save draft" }));
    const row = (await screen.findByText("Live check notice")).closest("tr");
    await userEvent.click(within(row).getByRole("button", { name: "Publish" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Publish" }));
    await signIn("anna@example.com");
    await waitFor(async () => expect((await api("/announcements")).map((a) => a.title)).toContain("Live check notice"));
    await signIn("mary@example.com");
  });

  it("reports health from real checks", async () => {
    renderAt("/system-admin/health");
    const checks = await screen.findByRole("heading", { name: /checks/i });
    const section = checks.closest("section");
    expect(within(section).getByText("Database")).toBeInTheDocument();
    expect(within(section).getByText(/answered a test query/i)).toBeInTheDocument();
  });
});
