import { createContext, useContext } from "react";

/**
 * What the FamilyRoots administrators have set for the whole platform (see PlatformProvider):
 *   status         { platform_name, registration, maintenance: { enabled, message }, languages, default_language } or null
 *   announcements  live announcements for a signed-in member ([] otherwise)
 *   refresh()      ask the server again (e.g. after a System Administrator changes a setting)
 * With no family server (the on-device demo) it stays empty.
 */
export const PlatformContext = createContext({ status: null, announcements: [], refresh: () => {} });
export const usePlatform = () => useContext(PlatformContext);

/** The account is a System Administrator (owner or administrator) with `perm`; the owner holds every permission. */
export const can = (me, perm) => !!me?.platform && (me.platform.role === "owner" || me.platform.permissions.includes(perm));
