/* The System Administration console: who gets in, what each administrator sees, and that every action goes to the
   server and waits for its answer. The API is replaced by test doubles here; src/test/sysadmin.live.test.jsx runs the
   same screens against a real backend. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configure, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

// Each console page is loaded on first use (lazy), which can take more than a second while the whole suite runs.
configure({ asyncUtilTimeout: 5000 });

const mocks = vi.hoisted(() => ({ session: null, api: {}, platformApi: {} }));

vi.mock("../lib/api", async (importOriginal) => ({ ...(await importOriginal()), connected: true }));
vi.mock("../lib/session", async (importOriginal) => ({ ...(await importOriginal()), useSession: () => mocks.session }));
vi.mock("../lib/store", async (importOriginal) => ({
  ...(await importOriginal()),
  useStore: () => ({ prefs: { lang: "en", theme: "light" }, dark: false, easy: false, setEasy: vi.fn(), setPref: vi.fn(),
    server: { source: "server", archive: { status: "ready", error: null }, retry: vi.fn() } }),
}));
vi.mock("../components/toastContext", () => ({ useToast: () => vi.fn() }));
vi.mock("../views/public/photos", () => ({ HeroPhotos: () => null, TopicPhotos: () => null, PagePhoto: () => null }));
vi.mock("../lib/sysadminApi", async (importOriginal) => ({
  ...(await importOriginal()),
  sysadminApi: new Proxy({}, { get: (_, k) => mocks.api[k] || (mocks.api[k] = vi.fn(() => new Promise(() => {}))) }),
  platformApi: new Proxy({}, { get: (_, k) => mocks.platformApi[k] || (mocks.platformApi[k] = vi.fn(() => new Promise(() => {}))) }),
}));

import App from "../App.jsx";
import { AnnouncementBanner } from "../components/Announcements";
import { ModalProvider } from "../components/Modal";
import RequireSession from "../components/RequireSession";
import { ApiError } from "../lib/api";
import { PlatformContext } from "../lib/platform";

const ALL = ["admins.manage", "announcements.manage", "audit.view", "dashboard.view", "families.view", "families.manage",
  "health.view", "security.view", "settings.manage", "users.manage", "users.view"];
const account = (platform, extra) => ({ id: 1, name: "Mary Mackenzie", email: "mary@example.com", role: "Admin", family_name: "Mackenzie family",
  onboarding_done: true, email_verified: true, platform, ...extra });
const signedIn = (platform, extra) => ({ status: "signedIn", me: account(platform, extra), retry: vi.fn(), signOut: vi.fn() });

const STATS = { users_total: 9, users_active: 8, users_suspended: 1, users_deactivated: 0, users_removed: 0, users_closed: 0,
  users_active_30d: 5, registrations_7d: 2, registrations_30d: 9, families_total: 3, families_suspended: 0, families_30d: 1,
  people: 42, platform_admins: 2, pending_admin_invitations: 1 };
const OVERVIEW = { stats: STATS, health: { status: "ok", checked_at: "2026-12-01T10:00:00Z", database_ms: 1.2 },
  recent_users: [], recent_families: [], recent_admin_activity: [], recent_logins: [], security_events: [] };
const USER = { id: 7, name: "Anna Mackenzie", email: "anna@example.com", email_verified: false, status: "active",
  family: { id: 1, name: "Mackenzie family", status: "active" }, family_role: "Viewer", linked_to_tree: true,
  created_at: "2026-11-01T10:00:00Z", last_login: null, suspension: null, closure_due: null, platform_role: null, platform_status: null, activity: [] };
const page = (items) => ({ items, total: items.length, page: 1, size: 25 });

function renderAt(path) {
  return render(<MemoryRouter initialEntries={[path]}><ModalProvider><App /></ModalProvider></MemoryRouter>);
}

beforeEach(() => {
  mocks.api = {};
  mocks.platformApi = {};
  mocks.session = signedIn({ role: "owner", permissions: ALL });
});

describe("Who can open System Administration", () => {
  it("is not found for a family Admin who isn't a System Administrator, and asks the server nothing", async () => {
    mocks.session = signedIn(null);
    renderAt("/system-admin/users");
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: /system administration/i })).not.toBeInTheDocument();
    expect(screen.queryByText("Users")).not.toBeInTheDocument();
    expect(mocks.api.users).toBeUndefined();
  });

  it("sends visitors to Log in", async () => {
    mocks.session = { status: "signedOut", me: null, retry: vi.fn() };
    renderAt("/system-admin");
    expect(await screen.findByLabelText(/^email/i)).toBeInTheDocument();  // the Log in form
    expect(screen.queryByRole("complementary", { name: "System Administration" })).not.toBeInTheDocument();
    expect(mocks.api.overview).toBeUndefined();
  });

  it("shows the owner every page and real figures from the server", async () => {
    mocks.api.overview = vi.fn().mockResolvedValue(OVERVIEW);
    mocks.api.trends = vi.fn().mockResolvedValue({ days: 30, series: [], user_status: { active: 8 } });
    renderAt("/system-admin");
    const nav = await screen.findByRole("complementary", { name: "System Administration" });
    for (const label of ["Overview", "Users", "Families", "Administrators", "Permissions", "Audit log", "Security", "Announcements", "Settings", "System health"]) {
      expect(within(nav).getByRole("link", { name: label })).toBeInTheDocument();
    }
    expect(await screen.findByText("42")).toBeInTheDocument();  // people, straight from the answer
    expect(screen.getByText("Registered users").closest("div")).toHaveTextContent("9");
    expect(screen.getByText("Platform owner")).toBeInTheDocument();
  });

  it("shows an administrator only what they were given, and starts them on the first of it", async () => {
    mocks.session = signedIn({ role: "administrator", permissions: ["users.view"] });
    mocks.api.users = vi.fn().mockResolvedValue(page([{ ...USER, family_id: 1, family_name: "Mackenzie family", platform_role: null }]));
    renderAt("/system-admin");
    expect(await screen.findByRole("heading", { name: "Users", level: 1 })).toBeInTheDocument();
    const nav = screen.getByRole("complementary", { name: "System Administration" });
    expect(within(nav).getAllByRole("link")).toHaveLength(3);
    for (const name of ["Users", "Permissions", "Back to my family archive"]) expect(within(nav).getByRole("link", { name })).toBeInTheDocument();
    expect(mocks.api.overview).toBeUndefined();
  });

  it("explains a page an administrator may not open, without asking the server for it", async () => {
    mocks.session = signedIn({ role: "administrator", permissions: ["users.view"] });
    renderAt("/system-admin/settings");
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
    expect(screen.getByText("settings.manage")).toBeInTheDocument();
    expect(mocks.api.settings).toBeUndefined();
  });

  it("hides the security alerts from an administrator without security.view", async () => {
    mocks.session = signedIn({ role: "administrator", permissions: ["users.view"] });
    mocks.api.users = vi.fn().mockResolvedValue(page([]));
    renderAt("/system-admin/users");
    await screen.findByRole("heading", { name: "Users", level: 1 });
    expect(screen.queryByRole("button", { name: /security alerts/i })).not.toBeInTheDocument();
    expect(mocks.api.security).toBeUndefined();
  });
});

describe("Loading, errors and navigation", () => {
  it("shows the server's error with Retry, then the data", async () => {
    mocks.api.overview = vi.fn().mockRejectedValueOnce(new ApiError("The family archive is busy or unavailable right now.", 503))
      .mockResolvedValue(OVERVIEW);
    mocks.api.trends = vi.fn().mockResolvedValue({ days: 30, series: [], user_status: {} });
    renderAt("/system-admin");
    expect(screen.getByText("Loading the platform's figures…")).toBeInTheDocument();
    const alert = await screen.findByText(/busy or unavailable/);
    await userEvent.click(within(alert.closest("[role=alert]")).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("42")).toBeInTheDocument();
    expect(mocks.api.overview).toHaveBeenCalledTimes(2);
  });

  it("opens and closes the navigation drawer on small screens", async () => {
    mocks.api.overview = vi.fn().mockResolvedValue(OVERVIEW);
    renderAt("/system-admin");
    const open = await screen.findByRole("button", { name: "Open navigation" });
    expect(open).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(open);
    expect(open).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("complementary", { name: "System Administration" }).className).toContain("translate-x-0");
    await userEvent.click(screen.getByRole("button", { name: "Close navigation" }));
    expect(open).toHaveAttribute("aria-expanded", "false");
  });

  it("searches users from the top bar", async () => {
    mocks.api.overview = vi.fn().mockResolvedValue(OVERVIEW);
    mocks.api.users = vi.fn().mockResolvedValue(page([]));
    renderAt("/system-admin");
    const box = await screen.findByRole("searchbox", { name: /search users/i });
    await userEvent.type(box, "anna{Enter}");
    await waitFor(() => expect(mocks.api.users).toHaveBeenCalledWith(expect.objectContaining({ q: "anna", page: "1" })));
  });
});

describe("User management", () => {
  it("filters by status and keeps the filters in the address", async () => {
    mocks.api.users = vi.fn().mockResolvedValue(page([]));
    renderAt("/system-admin/users");
    await screen.findByText("No accounts match these filters.");
    await userEvent.selectOptions(screen.getByLabelText("Status"), "suspended");
    await userEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(mocks.api.users).toHaveBeenLastCalledWith(expect.objectContaining({ status: "suspended" })));
  });

  it("needs a reason to suspend, then shows the server's answer", async () => {
    mocks.api.user = vi.fn().mockResolvedValue(USER);
    mocks.api.suspendUser = vi.fn().mockResolvedValue({ ...USER, status: "suspended",
      suspension: { at: "2026-12-01T10:00:00Z", by: "Mary Mackenzie", reason: "Spam reports" } });
    renderAt("/system-admin/users/7");
    await userEvent.click(await screen.findByRole("button", { name: "Suspend" }));
    const dialog = screen.getByRole("dialog", { name: /suspend anna/i });
    await userEvent.click(within(dialog).getByRole("button", { name: "Suspend account" }));
    expect(within(dialog).getByText(/write a short reason/i)).toBeInTheDocument();
    expect(mocks.api.suspendUser).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Spam reports");
    await userEvent.click(within(dialog).getByRole("button", { name: "Suspend account" }));
    await waitFor(() => expect(mocks.api.suspendUser).toHaveBeenCalledWith("7", "Spam reports"));
    expect(await screen.findByRole("button", { name: "Reactivate" })).toBeInTheDocument();
    expect(screen.getByText("Spam reports")).toBeInTheDocument();
  });

  it("keeps the dialog open with the server's refusal", async () => {
    mocks.api.user = vi.fn().mockResolvedValue(USER);
    mocks.api.suspendUser = vi.fn().mockRejectedValue(new ApiError("Needs permission: users.manage", 403));
    renderAt("/system-admin/users/7");
    await userEvent.click(await screen.findByRole("button", { name: "Suspend" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Testing");
    await userEvent.click(within(dialog).getByRole("button", { name: "Suspend account" }));
    expect(await within(dialog).findByText("Needs permission: users.manage")).toBeInTheDocument();
  });

  it("offers no actions without users.manage, or on a System Administrator's account", async () => {
    mocks.session = signedIn({ role: "administrator", permissions: ["users.view"] });
    mocks.api.user = vi.fn().mockResolvedValue(USER);
    const { unmount } = renderAt("/system-admin/users/7");
    await screen.findByRole("heading", { name: "Anna Mackenzie" });
    expect(screen.queryByRole("button", { name: "Suspend" })).not.toBeInTheDocument();
    unmount();
    mocks.session = signedIn({ role: "owner", permissions: ALL });
    mocks.api.user = vi.fn().mockResolvedValue({ ...USER, platform_role: "administrator", platform_status: "active" });
    renderAt("/system-admin/users/7");
    expect(await screen.findByText(/managed on the Administrators page/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Suspend" })).not.toBeInTheDocument();
  });
});

describe("Administrator management", () => {
  const CATALOGUE = ALL.map((key) => ({ key, description: `Allows ${key}`, owner_only: key === "admins.manage" }));
  const ADMINS = [
    { user_id: 1, name: "Mary Mackenzie", email: "mary@example.com", family_name: "Mackenzie family", is_owner: true, status: "active",
      permissions: ALL, appointed_by: null, appointed_at: "2026-11-01T10:00:00Z", suspended_at: null, revoked_at: null, last_login: null, is_you: true },
    { user_id: 3, name: "Michael", email: "michael@example.com", family_name: "Mackenzie family", is_owner: false, status: "active",
      permissions: ["users.view"], appointed_by: "Mary Mackenzie", appointed_at: "2026-11-02T10:00:00Z", suspended_at: null, revoked_at: null, last_login: null, is_you: false },
  ];

  it("never offers to change the owner or yourself", async () => {
    mocks.api.admins = vi.fn().mockResolvedValue(ADMINS);
    mocks.api.invitations = vi.fn().mockResolvedValue([]);
    mocks.api.permissions = vi.fn().mockResolvedValue(CATALOGUE);
    renderAt("/system-admin/administrators");
    const table = await screen.findByRole("table", { name: "System Administrators" });
    const owner = within(table).getByText("Mary Mackenzie").closest("tr");
    expect(within(owner).getByText("Changed only by provisioning")).toBeInTheDocument();
    expect(within(owner).queryByRole("button")).not.toBeInTheDocument();
    const other = within(table).getByText("Michael").closest("tr");
    expect(within(other).getByRole("button", { name: "Revoke" })).toBeInTheDocument();
  });

  it("invites with only the permissions the administrator may give, and shows the link once", async () => {
    mocks.session = signedIn({ role: "administrator", permissions: ["admins.manage", "users.view"] });
    mocks.api.admins = vi.fn().mockResolvedValue(ADMINS);
    mocks.api.invitations = vi.fn().mockResolvedValue([]);
    mocks.api.permissions = vi.fn().mockResolvedValue(CATALOGUE);
    mocks.api.invite = vi.fn().mockResolvedValue({ id: "ai1", email: "new@example.org", permissions: ["users.view"], status: "pending",
      expires_at: "2026-12-08T10:00:00Z", link: "http://localhost:5173/#/system-admin/accept?token=abc", emailed: false });
    renderAt("/system-admin/administrators");
    await userEvent.click(await screen.findByRole("button", { name: "Invite an administrator" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("checkbox", { name: /Manage administrators/ })).toBeDisabled();  // owner-only
    expect(within(dialog).getByRole("checkbox", { name: /Settings/ })).toBeDisabled();  // not held
    await userEvent.type(within(dialog).getByLabelText("Email address"), "new@example.org");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /View users/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Create invitation" }));
    await waitFor(() => expect(mocks.api.invite).toHaveBeenCalledWith("new@example.org", ["users.view"]));
    expect(await within(screen.getByRole("dialog")).findByDisplayValue(/accept\?token=abc/)).toBeInTheDocument();
  });
});

describe("Accepting an administrator invitation", () => {
  const INFO = { email: "sarah@example.com", invited_by: "Mary Mackenzie", expires_at: "2026-12-08T10:00:00Z", permissions: ["users.view"], status: "pending" };

  it("asks a visitor to log in or create an account with the invited address", async () => {
    mocks.session = { status: "signedOut", me: null, retry: vi.fn(), signOut: vi.fn() };
    mocks.platformApi.invitation = vi.fn().mockResolvedValue(INFO);
    renderAt("/system-admin/accept?token=tok123456789");
    expect(await screen.findByRole("button", { name: /log in with sarah@example\.com/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /create an account with sarah@example\.com/i })).toBeInTheDocument();
    expect(mocks.platformApi.acceptInvitation).toBeUndefined();
  });

  it("refuses another account, asks to confirm the email, then accepts", async () => {
    mocks.platformApi.invitation = vi.fn().mockResolvedValue(INFO);
    mocks.session = signedIn(null, { email: "michael@example.com" });
    const { unmount } = renderAt("/system-admin/accept?token=tok123456789");
    expect(await screen.findByText(/signed in as michael@example\.com/i)).toBeInTheDocument();
    unmount();

    mocks.session = signedIn(null, { email: "sarah@example.com", email_verified: false });
    mocks.platformApi.sendVerification = vi.fn().mockResolvedValue({ status: "sent" });
    const second = renderAt("/system-admin/accept?token=tok123456789");
    await userEvent.click(await screen.findByRole("button", { name: /email me a confirmation link/i }));
    expect(await screen.findByText(/check your inbox/i)).toBeInTheDocument();
    second.unmount();

    mocks.session = signedIn(null, { email: "sarah@example.com", email_verified: true });
    mocks.platformApi.acceptInvitation = vi.fn().mockResolvedValue({});
    renderAt("/system-admin/accept?token=tok123456789");
    await userEvent.click(await screen.findByRole("button", { name: /accept and become an administrator/i }));
    await waitFor(() => expect(mocks.platformApi.acceptInvitation).toHaveBeenCalledWith("tok123456789"));
    expect(await screen.findByText(/you are now a system administrator/i)).toBeInTheDocument();
  });

  it("says when an invitation can't be used any more", async () => {
    mocks.platformApi.invitation = vi.fn().mockResolvedValue({ ...INFO, status: "expired" });
    renderAt("/system-admin/accept?token=tok123456789");
    expect(await screen.findByText(/has expired/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /accept/i })).not.toBeInTheDocument();
  });
});

describe("What members see", () => {
  const withPlatform = (value, node) => render(
    <MemoryRouter><PlatformContext.Provider value={{ status: null, announcements: [], refresh: vi.fn(), ...value }}>{node}</PlatformContext.Provider></MemoryRouter>,
  );

  it("maintenance mode keeps members out but not System Administrators", () => {
    const status = { maintenance: { enabled: true, message: "Back at noon." } };
    mocks.session = signedIn(null);
    const { unmount } = withPlatform({ status }, <RequireSession><p>the archive</p></RequireSession>);
    expect(screen.getByText("Back at noon.")).toBeInTheDocument();
    expect(screen.queryByText("the archive")).not.toBeInTheDocument();
    unmount();
    mocks.session = signedIn({ role: "owner", permissions: ALL });
    withPlatform({ status }, <RequireSession><p>the archive</p></RequireSession>);
    expect(screen.getByText("the archive")).toBeInTheDocument();
  });

  it("shows platform announcements, labelled as coming from FamilyRoots, and hides one when asked", async () => {
    localStorage.clear();
    withPlatform({ announcements: [{ id: "an1", title: "Planned maintenance", body: "Saturday 08:00 UTC", kind: "maintenance" }] }, <AnnouncementBanner />);
    const region = screen.getByRole("region", { name: /announcements from the familyroots team/i });
    expect(within(region).getByText(/FamilyRoots · Maintenance/)).toBeInTheDocument();
    await userEvent.click(within(region).getByRole("button", { name: /hide this announcement/i }));
    expect(screen.queryByText("Planned maintenance")).not.toBeInTheDocument();
  });
});
