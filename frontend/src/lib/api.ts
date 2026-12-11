import i18n from "i18next";
import { promptReauth, REAUTH_REQUIRED } from "@/lib/reauth";
import { syncServerClock } from "@/lib/server-clock";

const BASE = "/api/v1";

// ---------------------------------------------------------------------------
// Response types matching fastapi_toolsets.schemas
// ---------------------------------------------------------------------------

interface ApiResponse<T> {
  status: "SUCCESS" | "FAIL";
  message: string;
  error_code: string | null;
  data: T | null;
}

export interface PaginatedResponse<T> {
  status: "SUCCESS" | "FAIL";
  message: string;
  error_code: string | null;
  data: T[];
  pagination: {
    total_count: number;
    items_per_page: number;
    page: number;
    has_more: boolean;
    pages: number;
  };
  pagination_type: string;
  filter_attributes: Record<string, unknown[]>;
  search_columns: string[];
  order_columns: string[];
}

export interface CursorPaginatedResponse<T> {
  data: T[];
  pagination: {
    next_cursor: string | null;
    prev_cursor: string | null;
    has_more: boolean;
  };
  pagination_type: "cursor";
  filter_attributes: Record<string, unknown[]>;
  search_columns: string[];
  order_columns: string[];
}

// ---------------------------------------------------------------------------
// Fetch helpers
// ---------------------------------------------------------------------------

async function throwIfNotOk(res: Response): Promise<void> {
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(
      res.status,
      body?.message ?? res.statusText,
      body?.description ?? null,
      body?.error_code ?? null,
      body?.error_code === "VAL-422" ? (body?.data?.errors ?? null) : null,
    );
  }
}

/** Send once more after the user signs in again, when the API asks for it. */
async function rawRequest(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await sendRequest(path, init);
  } catch (err) {
    if (!isReauthRequired(err) || !(await promptReauth())) throw err;
    return sendRequest(path, init);
  }
}

async function sendRequest(path: string, init?: RequestInit): Promise<Response> {
  const res = await fetch(`${BASE}${path}`, {
    credentials: "include",
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });

  await throwIfNotOk(res);
  return res;
}

/** For endpoints returning `Response[T]` — unwraps the `data` field. */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await rawRequest(path, init);
  if (res.status === 204) return undefined as T;
  const json: ApiResponse<T> = await res.json();
  return json.data as T;
}

/** For endpoints returning `PaginatedResponse[T]` — returns as-is. */
async function requestPaginated<T>(
  path: string,
  init?: RequestInit,
): Promise<PaginatedResponse<T>> {
  const res = await rawRequest(path, init);
  return res.json();
}

/**
 * Distinct values of one facet column, unfiltered — the suggestion source for
 * free-text label fields (challenge category, tags, team bracket).
 */
export async function getFacetValues(path: string, key: string): Promise<string[]> {
  const resp = await requestPaginated<unknown>(`${path}?items_per_page=1`);
  return (resp.filter_attributes?.[key] ?? []) as string[];
}

/** Generic GET helper for dynamic defaults and other ad-hoc fetches. */
export async function apiGet<T>(path: string): Promise<T> {
  return request<T>(path);
}

/** One entry of a `VAL-422` response's `data.errors`. */
export interface FieldError {
  field: string;
  message: string;
  type: string;
}

export class ApiError extends Error {
  status: number;
  /** Short error message (maps to fastapi-toolsets `message` field). */
  message: string;
  /** Extended description, if provided by the backend. */
  description: string | null;
  /** Machine-readable error code (e.g. "AUTH-TOTP-REQUIRED"). */
  errCode: string | null;
  /** Per-field errors of a request validation failure. */
  fieldErrors: FieldError[] | null;

  constructor(
    status: number,
    message: string,
    description: string | null = null,
    errCode: string | null = null,
    fieldErrors: FieldError[] | null = null,
  ) {
    super(message);
    this.status = status;
    this.message = message;
    this.description = description;
    this.errCode = errCode;
    this.fieldErrors = fieldErrors;
  }
}

function formatFieldError({ field, message }: FieldError): string {
  const text = message.replace(/^Value error, /, "");
  return field === "root" ? text : `${field}: ${text}`;
}

/** Whether the API refused an answer or hint because the team has no attempts left. */
export function isAttemptsExhausted(err: unknown): boolean {
  return err instanceof ApiError && err.errCode === "SUB-403-ATTEMPTS";
}

/** Whether the API refused an action until the user signs in again. */
export function isReauthRequired(err: unknown): boolean {
  return err instanceof ApiError && err.errCode === REAUTH_REQUIRED;
}

/** Translated wording of the API errors players hit, by error code. */
const TRANSLATED_ERRORS: Record<string, () => string> = {
  "RATE-429": () =>
    i18n.t("errors.api.rate_limited", {
      defaultValue: "Too many attempts in a short time. Wait a moment and try again.",
    }),
  "SUB-403-ATTEMPTS": () =>
    i18n.t("errors.api.attempts_exhausted", {
      defaultValue: "Your team has used every attempt allowed for this question.",
    }),
  "SUB-403-DISQUALIFIED": () =>
    i18n.t("errors.api.team_disqualified", {
      defaultValue: "Your team has been disqualified and can no longer play.",
    }),
  "SUB-403-PROFILE": () =>
    i18n.t("errors.api.profile_incomplete", {
      defaultValue: "Fill in the required profile and team fields before playing.",
    }),
  "SUB-503-TIMEOUT": () =>
    i18n.t("errors.api.answer_check_timeout", {
      defaultValue: "Checking your answer took too long, so it was not counted. Try again.",
    }),
};

/** Extract a human-readable message from an error, falling back to a provided string. */
export function apiErrorMessage(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  if (err.fieldErrors?.length) return err.fieldErrors.map(formatFieldError).join("; ");
  const translated = err.errCode ? TRANSLATED_ERRORS[err.errCode] : undefined;
  return translated?.() ?? err.description ?? err.message;
}

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

export interface Link {
  label: string;
  url: string;
}

export const USER_ROLES = ["user", "admin"] as const;

export interface User {
  id: string;
  username: string;
  email: string | null;
  role: string;
  is_active: boolean;
  team_id: string | null;
  team_name: string | null;
  totp_enabled: boolean;
  has_password: boolean;
  links: Link[];
}

export interface OAuthProvider {
  slug: string;
  name: string;
  icon_url: string | null;
}

export async function login(
  username: string,
  password: string,
  totpCode?: string,
  captchaToken?: string,
): Promise<void> {
  const body = new URLSearchParams({ username, password });
  if (totpCode) body.set("totp_code", totpCode);
  if (captchaToken) body.set("captcha_token", captchaToken);
  const res = await fetch(`${BASE}/auth/token`, {
    method: "POST",
    credentials: "include",
    body,
  });
  await throwIfNotOk(res);
}

/** Prove the signed-in user's identity again, renewing this session in place. */
export async function reauth(password: string | null, totpCode: string | null): Promise<void> {
  await rawRequest("/auth/reauth", {
    method: "POST",
    body: JSON.stringify({ password, totp_code: totpCode }),
  });
}

export async function logout(): Promise<void> {
  await rawRequest("/auth/logout", { method: "POST" });
}

export async function register(data: {
  username: string;
  password: string;
  email?: string;
  captchaToken?: string;
}): Promise<void> {
  await rawRequest("/auth/register", {
    method: "POST",
    body: JSON.stringify({
      username: data.username,
      password: data.password,
      email: data.email ?? null,
      captcha_token: data.captchaToken ?? null,
    }),
  });
}

// ---------------------------------------------------------------------------
// Info (tiered public / auth / admin)
// ---------------------------------------------------------------------------

export interface BrandingInfo {
  name: string;
  logo_url: string;
  favicon_url: string;
  accent_color: string;
  logo_url_dark: string;
  login_background_url: string;
  default_theme: string;
  custom_css: string;
}

export interface CompetitionInfo {
  description: string;
  start_time: string;
  end_time: string;
  freeze_time: string;
  allow_registration: boolean;
  allow_team_creation: boolean;
  require_email: boolean;
  allow_team_changes: boolean;
  allow_user_customization: boolean;
  allow_team_customization: boolean;
  enable_challenge_feedback: boolean;
  team_size: number;
}

export interface CaptchaInfo {
  enabled: boolean;
}

export const CAPTCHA_CHALLENGE_URL = `${BASE}/auth/captcha/challenge`;

export interface PublicLink {
  name: string;
  url: string;
}

export interface PublicInfo {
  branding: BrandingInfo;
  competition: CompetitionInfo;
  oauth_providers: OAuthProvider[];
  captcha: CaptchaInfo;
  links: PublicLink[];
  server_time: string;
}

export interface VersionInfo {
  current: string;
  latest: string | null;
  release_url: string | null;
  update_available: boolean;
}

export interface AdminStats {
  users: number;
  teams: number;
  challenges: number;
  submissions: number;
  correct_submissions: number;
  hint_unlocks: number;
  hint_cost_spent: number;
  version: VersionInfo;
}

export async function getPublicInfo(): Promise<PublicInfo> {
  const sentAt = Date.now();
  const info = await request<PublicInfo>("/info");
  syncServerClock(info.server_time, sentAt, Date.now());
  return info;
}

export async function getMe(): Promise<User> {
  return request<User>("/info/me");
}

export async function getAdminStats(): Promise<AdminStats> {
  return request<AdminStats>("/info/admin");
}

// ---------------------------------------------------------------------------
// Current user — /me/*
// ---------------------------------------------------------------------------

export interface ApiToken {
  id: string;
  name: string | null;
  created_at: string;
  expires_at: string | null;
  /** Null until the token authenticates a request */
  last_used_at: string | null;
  /** `<read|write>:<group>` permissions the token carries */
  scopes: string[];
  /** Only present immediately after creation */
  token?: string;
}

export async function getMyTokens(): Promise<PaginatedResponse<ApiToken>> {
  return requestPaginated<ApiToken>("/me/tokens");
}

/** The scopes this user is allowed to put on a token. */
export async function getGrantableScopes(): Promise<string[]> {
  return request<string[]>("/me/tokens/scopes");
}

export async function createMyToken(
  name: string,
  scopes: string[],
  expiresAt: string | null = null,
): Promise<ApiToken> {
  return request<ApiToken>("/me/tokens", {
    method: "POST",
    body: JSON.stringify({ name, scopes, expires_at: expiresAt }),
  });
}

/** Request options authenticating with the API *token* alone, leaving the session cookie out. */
function bearer(token: string | null | undefined): RequestInit | undefined {
  return token ? { headers: { Authorization: `Bearer ${token}` }, credentials: "omit" } : undefined;
}

export async function deleteMyToken(id: string): Promise<void> {
  await rawRequest(`/me/tokens/${id}`, { method: "DELETE" });
}

export interface UserSession {
  id: string;
  /** Where the session was opened from */
  ip: string | null;
  /** Where it is being used from now: differs from `ip` on a replayed cookie */
  last_ip: string | null;
  user_agent: string | null;
  last_seen_at: string;
  /** True for the session making the request */
  current: boolean;
}

export async function getMySessions(): Promise<UserSession[]> {
  return request<UserSession[]>("/me/sessions");
}

export async function deleteMySession(id: string): Promise<void> {
  await rawRequest(`/me/sessions/${id}`, { method: "DELETE" });
}

/** Sign out every device, including this one. Clears the cookie server-side. */
export async function deleteAllSessions(): Promise<void> {
  await rawRequest("/me/sessions", { method: "DELETE" });
}

export interface TotpSetupData {
  provisioning_uri: string;
}

export async function totpSetup(): Promise<TotpSetupData> {
  return request<TotpSetupData>("/me/totp/setup", { method: "POST" });
}

export async function totpEnable(code: string): Promise<void> {
  await rawRequest("/me/totp/enable", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export interface OAuthAccount {
  id: string;
  provider_slug: string;
  provider_name: string;
  provider_icon_url: string | null;
}

export async function getMyOAuthAccounts(): Promise<OAuthAccount[]> {
  return request<OAuthAccount[]>("/me/oauth");
}

/** Start linking a provider to the signed-in account; resolves to the provider URL. */
export async function startOAuthLink(slug: string, redirectUrl: string): Promise<string> {
  const params = `?redirect_url=${encodeURIComponent(redirectUrl)}`;
  const { redirect_to } = await request<{ redirect_to: string }>(
    `/auth/providers/${slug}/link${params}`,
    { method: "POST" },
  );
  return redirect_to;
}

export async function deleteMyOAuthAccount(id: string): Promise<void> {
  await rawRequest(`/me/oauth/${id}`, { method: "DELETE" });
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await rawRequest("/me/password", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
}

export async function totpDisable(code: string): Promise<void> {
  await rawRequest("/me/totp/disable", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

// ---------------------------------------------------------------------------
// Team — /me/team
// ---------------------------------------------------------------------------

export interface TeamChallengeStats {
  challenge_id: string;
  challenge_title: string;
  question_count: number;
  solved_question_count: number;
  is_solved: boolean;
  attempt_count: number;
  points_earned: number;
  first_solve_at: string | null;
  last_solve_at: string | null;
  questions: TeamQuestionStats[];
  /** Admin stats only: inactive challenges are listed but left out of the progress. */
  is_active?: boolean;
}

export interface TeamHintUnlock {
  hint_id: string;
  title: string;
  cost_paid: number;
  unlocked_at: string;
}

export interface TeamQuestionStats {
  question_id: string;
  question_label: string;
  is_solved: boolean;
  points_earned: number;
  hint_unlock_count: number;
  wrong_attempt_count: number;
  /** Admin payloads only — the public profile omits solve and hint timings. */
  solved_at?: string | null;
  hints?: TeamHintUnlock[];
}

export interface PublicCustomField {
  name: string;
  label: string;
  field_type: CustomFieldDefinition["field_type"];
  value: string | null;
}

export interface PublicTeamMember {
  id: string;
  username: string;
  links: Link[];
  custom_fields: PublicCustomField[];
}

export interface PublicTeam {
  id: string;
  name: string;
  country: string | null;
  bracket: string | null;
  links: Link[];
  is_disqualified: boolean;
  members: PublicTeamMember[] | null;
  member_count: number;
  challenge_stats: TeamChallengeStats[];
  custom_fields: PublicCustomField[];
  rank: number | null;
  score: number | null;
  team_count: number;
}

export interface MyTeam extends PublicTeam {
  invite_code: string;
}

export async function getMyTeam(): Promise<MyTeam | null> {
  return request<MyTeam | null>("/me/team");
}

export async function getTeamProfile(teamId: string): Promise<PublicTeam> {
  return request<PublicTeam>(`/team/${teamId}`);
}

export async function createTeam(name: string): Promise<MyTeam> {
  return request<MyTeam>("/me/team", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export async function joinTeam(code: string): Promise<MyTeam> {
  return request<MyTeam>("/me/team/join", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export async function leaveTeam(): Promise<void> {
  await rawRequest("/me/team/leave", { method: "POST" });
}

export async function rotateInviteCode(): Promise<string> {
  return request<string>("/me/team/invite-code", { method: "POST" });
}

export interface EditableCustomField {
  definition_id: string;
  label: string;
  field_type: CustomFieldDefinition["field_type"];
  is_required: boolean;
  value: string | null;
}

export interface MyProfile {
  links: Link[];
  custom_fields: EditableCustomField[];
}

export interface MyTeamProfile extends MyProfile {
  name: string;
  country: string | null;
}

/** Values keyed by definition id; an empty string clears the field. */
export type CustomFieldValues = Record<string, string>;

export async function getMyProfile(): Promise<MyProfile> {
  return request<MyProfile>("/me/profile");
}

export async function updateMyProfile(body: {
  links: Link[];
  custom_fields: CustomFieldValues;
}): Promise<MyProfile> {
  return request<MyProfile>("/me/profile", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export async function getMyTeamProfile(): Promise<MyTeamProfile> {
  return request<MyTeamProfile>("/me/team/profile");
}

export async function updateMyTeamProfile(body: {
  name: string;
  country: string | null;
  links: Link[];
  custom_fields: CustomFieldValues;
}): Promise<MyTeamProfile> {
  return request<MyTeamProfile>("/me/team/profile", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

// ---------------------------------------------------------------------------
// Config
// ---------------------------------------------------------------------------

/** Placeholder the API returns in place of a set secret value. */
export const SECRET_MASK = "***";

export interface ConfigItem {
  key: string;
  type:
    | "string"
    | "int"
    | "float"
    | "bool"
    | "choice"
    | "datetime"
    | "color"
    | "url"
    | "image"
    | "text"
    | "secret";
  value: string | number | boolean;
  default: string;
  label: string;
  description: string;
  choices: string[];
  min: number | null;
  max: number | null;
  category: string;
  category_label: string;
  category_icon: string | null;
  category_section: string;
  is_plugin_category: boolean;
}

export async function getConfig(): Promise<ConfigItem[]> {
  return request<ConfigItem[]>("/admin/config");
}

export async function updateConfig(items: Record<string, string>): Promise<ConfigItem[]> {
  return request<ConfigItem[]>("/admin/config", {
    method: "PUT",
    body: JSON.stringify({ items }),
  });
}

// ---------------------------------------------------------------------------
// Admin – Users
// ---------------------------------------------------------------------------

export async function getAdminUsers(queryString: string): Promise<PaginatedResponse<User>> {
  return requestPaginated<User>(`/admin/user?${queryString}`);
}

export async function createAdminUser(data: {
  username: string;
  password: string;
  email?: string | null;
  role?: string;
  team_id?: string | null;
  custom_fields?: CustomFieldValues;
}): Promise<User> {
  return request<User>("/admin/user", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export interface CustomFieldDefinition {
  id: string;
  name: string;
  label: string;
  field_type: "string" | "integer" | "boolean" | "url";
  target: "user" | "team";
  is_required: boolean;
  is_public: boolean;
  is_self_editable: boolean;
  show_in_scoreboard: boolean;
}

export interface CustomFieldValue {
  id: string;
  definition: CustomFieldDefinition;
  user_id: string | null;
  team_id: string | null;
  value: string | null;
}

export interface AdminUserIp {
  /** Where a live session was opened from */
  ip: string | null;
  /** Where it is being used from now, when that differs from `ip` */
  last_ip: string | null;
}

export interface AdminUserDetail extends User {
  /** Live sessions' addresses, most recently active first */
  ips: AdminUserIp[];
  last_login_at: string | null;
  custom_field_values: CustomFieldValue[];
  /** The shared sign-in counter, or one of the account's known browsers, is locked */
  login_locked: boolean;
}

export async function getAdminUser(userId: string): Promise<AdminUserDetail> {
  return request<AdminUserDetail>(`/admin/user/${userId}`);
}

/** A saved user, and whether saving signed them out everywhere. */
export interface AdminUserUpdate extends User {
  sessions_revoked: boolean;
}

export async function updateAdminUser(
  userId: string,
  data: {
    username?: string;
    email?: string | null;
    is_active?: boolean;
    role?: string;
    team_id?: string | null;
    links?: Link[];
    custom_fields?: CustomFieldValues;
  },
): Promise<AdminUserUpdate> {
  return request<AdminUserUpdate>(`/admin/user/${userId}`, {
    method: "PUT",
    body: JSON.stringify({ id: userId, ...data }),
  });
}

export async function getAdminUserSessions(userId: string): Promise<UserSession[]> {
  return request<UserSession[]>(`/admin/user/${userId}/sessions`);
}

export async function revokeAdminUserSession(userId: string, sessionId: string): Promise<void> {
  await rawRequest(`/admin/user/${userId}/sessions/${sessionId}`, { method: "DELETE" });
}

export interface SharedAddressAccount {
  user_id: string;
  username: string;
  team_id: string | null;
  team_name: string | null;
  session_count: number;
  last_seen_at: string;
  user_agent: string | null;
  /** True when a session was opened from this address, not merely reached it */
  opened_here: boolean;
}

export interface SharedAddress {
  ip: string;
  account_count: number;
  session_count: number;
  /** True when every account on the address belongs to one team */
  same_team: boolean;
  /** Distinct teams on the address, teamless accounts excluded */
  team_count: number;
  last_seen_at: string;
  accounts: SharedAddressAccount[];
}

export interface SessionOverview {
  /** Totals cover the whole window, not only the listed addresses */
  session_count: number;
  account_count: number;
  address_count: number;
  shared_address_count: number;
  cross_team_address_count: number;
  addresses: SharedAddress[];
}

/** Live sessions, or the logins recorded over a past window. */
export const SESSION_WINDOWS = ["live", "day", "all"] as const;

export type SessionWindow = (typeof SESSION_WINDOWS)[number];

/** Session totals over a window, plus every address they are reached from. */
export async function getAdminSessionAddresses(window: SessionWindow): Promise<SessionOverview> {
  return request<SessionOverview>(`/admin/session/addresses?window=${window}`);
}

export interface FailedLoginUsername {
  username: string;
  /** Set when the attempted username matched an account */
  user_id: string | null;
  attempt_count: number;
  last_attempt_at: string;
}

export interface FailedLoginAddress {
  ip: string;
  attempt_count: number;
  /** Distinct usernames tried from the address */
  username_count: number;
  /** Of those, the ones that matched an account */
  known_username_count: number;
  last_attempt_at: string;
  /** Capped per address: existing accounts first, then the most tried */
  usernames: FailedLoginUsername[];
}

export interface FailedLoginOverview {
  /** Totals cover the whole window, not only the listed addresses */
  attempt_count: number;
  address_count: number;
  /** Addresses where more than one username was tried */
  spray_address_count: number;
  addresses: FailedLoginAddress[];
}

/** Failed logins grouped by address. */
export async function getAdminSessionFailedLogins(
  window: SessionWindow,
): Promise<FailedLoginOverview> {
  return request<FailedLoginOverview>(`/admin/session/failed-logins?window=${window}`);
}

export type ClientCategory = "ai" | "automation" | "browser";

export type ClientSource = "cookie" | "token";

export interface UserClient {
  id: string;
  user_agent: string;
  category: ClientCategory;
  source: ClientSource;
  token_name: string | null;
  /** Host named by the Signature-Agent header, once any request sent it */
  signature_agent: string | null;
  /** Sec-CH-UA-Platform named another OS than the user-agent */
  platform_mismatch: boolean;
  first_seen_at: string;
  last_seen_at: string;
}

/** Every user-agent one account was seen with, most recently active first. */
export async function getAdminUserClients(userId: string): Promise<UserClient[]> {
  return request<UserClient[]>(`/admin/user/${userId}/clients`);
}

export interface ClientSighting extends UserClient {
  user_id: string;
  username: string;
  /** Team of the user when the client was last seen */
  team_id: string | null;
  team_name: string | null;
}

/** Each account and user-agent pair seen over a window, most recent first. */
export async function getAdminSessionClients(
  window: SessionWindow,
  queryString: string,
): Promise<PaginatedResponse<ClientSighting>> {
  return requestPaginated<ClientSighting>(`/admin/session/clients?window=${window}&${queryString}`);
}

export interface ClientSummary {
  client_count: number;
  account_count: number;
  ai_account_count: number;
  automation_account_count: number;
  token_account_count: number;
}

export async function getAdminSessionClientsSummary(window: SessionWindow): Promise<ClientSummary> {
  return request<ClientSummary>(`/admin/session/clients/summary?window=${window}`);
}

export async function adminResetUserTotp(userId: string): Promise<void> {
  await rawRequest(`/admin/user/${userId}/totp/reset`, { method: "POST" });
}

export async function adminClearLoginLockout(userId: string): Promise<void> {
  await rawRequest(`/admin/user/${userId}/login-lockout`, { method: "DELETE" });
}

export async function adminCreatePasswordResetToken(userId: string): Promise<string> {
  return request<string>(`/admin/user/${userId}/password-reset-token`, { method: "POST" });
}

export async function resetPassword(token: string, newPassword: string): Promise<void> {
  await rawRequest("/auth/reset-password", {
    method: "POST",
    body: JSON.stringify({ token, new_password: newPassword }),
  });
}

export interface SetupStatus {
  admin_required: boolean;
}

export interface FirstAdminCreate {
  token: string;
  username: string;
  password: string;
  email?: string;
}

export async function getSetupStatus(): Promise<SetupStatus> {
  return request<SetupStatus>("/setup");
}

export async function createFirstAdmin(body: FirstAdminCreate): Promise<void> {
  await rawRequest("/setup/admin", { method: "POST", body: JSON.stringify(body) });
}

export async function forgotPassword(email: string): Promise<void> {
  await rawRequest("/auth/forgot-password", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export async function verifyEmail(token: string): Promise<void> {
  await rawRequest("/auth/verify-email", {
    method: "POST",
    body: JSON.stringify({ token }),
  });
}

export async function resendVerification(email: string): Promise<void> {
  await rawRequest("/auth/resend-verification", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

// ---------------------------------------------------------------------------
// Admin – Custom Fields
// ---------------------------------------------------------------------------

export async function getAdminCustomFields(
  queryString: string,
): Promise<PaginatedResponse<CustomFieldDefinition>> {
  return requestPaginated<CustomFieldDefinition>(`/admin/custom-field?${queryString}`);
}

export async function createAdminCustomField(
  data: Omit<CustomFieldDefinition, "id">,
): Promise<CustomFieldDefinition> {
  return request<CustomFieldDefinition>("/admin/custom-field", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateAdminCustomField(
  id: string,
  data: Partial<Omit<CustomFieldDefinition, "id" | "target">>,
): Promise<CustomFieldDefinition> {
  return request<CustomFieldDefinition>(`/admin/custom-field/${id}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteAdminCustomField(id: string): Promise<void> {
  await rawRequest(`/admin/custom-field/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------------------
// Admin – Teams
// ---------------------------------------------------------------------------

export interface Team {
  id: string;
  name: string;
  country: string | null;
  bracket: string | null;
  links: Link[];
  is_disqualified: boolean;
}

export interface AdminTeamMember {
  id: string;
  username: string;
  email: string | null;
  role: string;
  is_active: boolean;
}

export interface TeamDetail extends Team {
  invite_code: string;
  created_at: string;
  updated_at: string;
  users: AdminTeamMember[];
  custom_field_values: CustomFieldValue[];
}

export async function createAdminTeam(data: {
  name: string;
  country?: string | null;
  bracket?: string | null;
  custom_fields?: CustomFieldValues;
}): Promise<Team> {
  return request<Team>("/admin/team", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateAdminTeam(
  teamId: string,
  data: {
    name?: string;
    country?: string | null;
    bracket?: string | null;
    links?: Link[];
    custom_fields?: CustomFieldValues;
    is_disqualified?: boolean;
  },
): Promise<Team> {
  return request<Team>(`/admin/team/${teamId}`, {
    method: "PUT",
    body: JSON.stringify({ id: teamId, ...data }),
  });
}

export interface AdminSubmission {
  id: string;
  team_id: string;
  question_id: string;
  answer: string;
  is_correct: boolean;
  is_trap: boolean;
  points_earned: number;
  wrong_count_before: number;
  created_at: string;
  team_name: string | null;
  question_label: string | null;
  question_challenge_title: string | null;
  question_challenge_id: string | null;
}

export async function getAdminTeams(queryString: string): Promise<PaginatedResponse<Team>> {
  return requestPaginated<Team>(`/admin/team?${queryString}`);
}

export async function getAdminTeamDetail(teamId: string): Promise<TeamDetail> {
  return request<TeamDetail>(`/admin/team/${teamId}/detail`);
}

export interface AdminFeedback {
  id: string;
  rating: number;
  comment: string | null;
  created_at: string;
  team_id: string;
  challenge_id: string;
  team_name: string | null;
  challenge_title: string | null;
}

export async function getAdminFeedbacks(
  queryString: string,
): Promise<PaginatedResponse<AdminFeedback>> {
  return requestPaginated<AdminFeedback>(`/admin/feedback?${queryString}`);
}

export async function getAdminTeamFeedbacks(
  teamId: string,
  queryString: string,
): Promise<PaginatedResponse<AdminFeedback>> {
  return requestPaginated<AdminFeedback>(`/admin/team/${teamId}/feedback?${queryString}`);
}

export async function getAdminSubmissions(
  queryString: string,
): Promise<PaginatedResponse<AdminSubmission>> {
  return requestPaginated<AdminSubmission>(`/admin/submission?${queryString}`);
}

export async function deleteAdminSubmission(id: string): Promise<void> {
  await rawRequest(`/admin/submission/${id}`, { method: "DELETE" });
}

export async function getAdminTeamSubmissions(
  teamId: string,
  queryString: string,
): Promise<PaginatedResponse<AdminSubmission>> {
  return requestPaginated<AdminSubmission>(`/admin/team/${teamId}/submissions?${queryString}`);
}

export async function searchAdminTeamsCursor(
  search: string,
  cursor: string | null,
  perPage = 20,
): Promise<CursorPaginatedResponse<Team>> {
  const params = new URLSearchParams();
  if (search) params.set("search", search);
  if (cursor) params.set("cursor", cursor);
  params.set("items_per_page", perPage.toString());
  params.set("pagination_type", "cursor");
  const res = await rawRequest(`/admin/team?${params}`);
  return res.json();
}

// ---------------------------------------------------------------------------
// Admin – Notifications
// ---------------------------------------------------------------------------

export interface AdminNotification {
  id: string;
  title: string;
  is_broadcast: boolean;
  created_by_id: string;
  created_by_username: string | null;
}

export interface AdminNotificationCreate {
  title: string;
  content: string;
  is_broadcast: boolean;
  created_by_id: string;
  team_ids: string[];
}

export async function getAdminNotifications(
  queryString: string,
): Promise<PaginatedResponse<AdminNotification>> {
  return requestPaginated<AdminNotification>(`/admin/notification?${queryString}`);
}

export async function createAdminNotification(
  data: AdminNotificationCreate,
): Promise<AdminNotification> {
  return request<AdminNotification>("/admin/notification", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

// ---------------------------------------------------------------------------
// User – Notifications
// ---------------------------------------------------------------------------

export interface Notification {
  id: string;
  title: string;
  content: string;
  is_broadcast: boolean;
  created_at: string;
}

export interface NotificationListResponse {
  notifications: Notification[];
  last_read_at: string | null;
}

export async function getMyNotifications(token?: string | null): Promise<NotificationListResponse> {
  return request<NotificationListResponse>("/notification", bearer(token));
}

export async function markNotificationsRead(): Promise<void> {
  await rawRequest("/notification/read", { method: "POST" });
}

// ---------------------------------------------------------------------------
// Public – Challenges (player-facing)
// ---------------------------------------------------------------------------

export interface PublicFile {
  id: string;
  name: string;
  original_filename: string;
  mime_type: string | null;
  file_size: number | null;
  sha256: string | null;
  url: string;
}

export interface PublicHint {
  id: string;
  title: string;
  cost: number;
  is_unlocked: boolean;
  content: string | null;
}

export type InputType = "input" | "code" | "text" | "mcq";

export interface PublicQuestion {
  id: string;
  label: string;
  description: string | null;
  is_locked: boolean;
  points: number;
  malus: number | null;
  /** Attempts the caller's team has left; null when unlimited. */
  attempts_left: number | null;
  input_type: InputType;
  is_solved: boolean;
  files: PublicFile[];
  hints: PublicHint[];
  tags: string[];
  options: string[] | null;
  multi_select: boolean;
}

export interface PublicChallenge {
  id: string;
  title: string;
  category: string | null;
  question_count: number;
  solved_count: number;
  tags: string[];
}

export interface PublicFeedback {
  rating: number;
  comment: string | null;
}

export interface PublicScoreAdjustment {
  id: string;
  amount: number;
  reason: string;
}

export interface PublicChallengeDetail extends PublicChallenge {
  challenge_type: string;
  description: string | null;
  writeup: string | null;
  sequential: boolean;
  files: PublicFile[];
  questions: PublicQuestion[];
  completed: boolean;
  my_feedback: PublicFeedback | null;
  score_adjustments: PublicScoreAdjustment[];
}

export interface SubmitResult {
  is_correct: boolean;
  already_solved: boolean;
  points_earned: number;
  attempts_left: number | null;
}

export async function getChallenges(): Promise<PublicChallenge[]> {
  return request<PublicChallenge[]>("/challenges");
}

export async function getChallenge(id: string): Promise<PublicChallengeDetail> {
  return request<PublicChallengeDetail>(`/challenges/${id}`);
}

export async function submitAnswer(
  challengeId: string,
  questionId: string,
  answer: string,
): Promise<SubmitResult> {
  return request<SubmitResult>(`/challenges/${challengeId}/${questionId}/submit`, {
    method: "POST",
    body: JSON.stringify({ answer }),
  });
}

export async function submitFeedback(
  challengeId: string,
  data: { rating: number; comment: string | null },
): Promise<PublicFeedback> {
  return request<PublicFeedback>(`/challenges/${challengeId}/feedback`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function unlockHint(
  challengeId: string,
  questionId: string,
  hintId: string,
): Promise<PublicHint> {
  return request<PublicHint>(`/challenges/${challengeId}/${questionId}/hints/${hintId}/unlock`, {
    method: "POST",
  });
}

// ---------------------------------------------------------------------------
// Challenge – types & schemas (admin)
// ---------------------------------------------------------------------------

export interface JsonSchemaProperty {
  title?: string;
  type?: string;
  anyOf?: Array<{
    type?: string;
    format?: string;
    "x-ui-widget"?: string;
    items?: JsonSchemaProperty | { $ref: string };
  }>;
  format?: string;
  default?: unknown;
  description?: string;
  enum?: unknown[];
  // array support
  items?: JsonSchemaProperty | { $ref: string };
  // object support
  properties?: Record<string, JsonSchemaProperty>;
  required?: string[];
  // ref support
  $ref?: string;
  // UI widget hint (set via CodeStr and similar types in backend schemas)
  "x-ui-widget"?: string;
  // Inline select options (set via InlineSelect annotation in backend schemas)
  "x-ui-options"?: SelectOption[];
}

export interface SelectOption {
  value: string;
  label: string;
}

export interface JsonSchema {
  title?: string;
  type?: string;
  properties?: Record<string, JsonSchemaProperty>;
  required?: string[];
  $defs?: Record<string, JsonSchema>;
}

export interface ChallengeTypeInfo {
  type_name: string;
  create_schema: JsonSchema;
  update_schema: JsonSchema;
  read_schema: JsonSchema;
}

export interface SolutionTypeInfo {
  type_name: string;
  description: string | null;
  create_schema: JsonSchema;
  update_schema: JsonSchema;
  read_schema: JsonSchema;
  compatible_input_types: InputType[] | null;
}

// ---------------------------------------------------------------------------
// Admin – Challenges
// ---------------------------------------------------------------------------

export interface Challenge {
  id: string;
  challenge_type: string;
  title: string;
  is_active: boolean;
  sequential: boolean;
  category: string | null;
  question_count: number;
  tags: string[];
}

export interface ChallengeDetail extends Challenge {
  description: string | null;
  writeup: string | null;
  author_id: string | null;
}

export async function getChallengeTypes(): Promise<ChallengeTypeInfo[]> {
  return request<ChallengeTypeInfo[]>("/admin/challenge/types");
}

export async function getAdminChallenges(
  queryString: string,
): Promise<PaginatedResponse<Challenge>> {
  return requestPaginated<Challenge>(`/admin/challenge?${queryString}`);
}

export async function getAdminChallenge(id: string): Promise<ChallengeDetail> {
  return request<ChallengeDetail>(`/admin/challenge/${id}`);
}

export async function createChallenge(
  type: string,
  data: Record<string, unknown>,
): Promise<ChallengeDetail> {
  return request<ChallengeDetail>(`/admin/challenge/${type}`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateChallenge(
  id: string,
  data: Record<string, unknown>,
): Promise<ChallengeDetail> {
  return request<ChallengeDetail>(`/admin/challenge/${id}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteChallenge(id: string): Promise<void> {
  await rawRequest(`/admin/challenge/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------------------
// Admin – Questions
// ---------------------------------------------------------------------------

export interface Question {
  id: string;
  challenge_id: string;
  label: string;
  description: string | null;
  index: number;
  points: number;
  malus: number | null;
  max_attempts: number | null;
  input_type: InputType;
  trap_flags: string[];
  challenge_title: string | null;
  hint_count: number;
  solution_count: number;
  file_count: number;
  files: StoredFile[];
  tags: string[];
  [key: string]: unknown;
}

export async function getAdminQuestions(queryString: string): Promise<PaginatedResponse<Question>> {
  return requestPaginated<Question>(`/admin/question?${queryString}`);
}

export async function createQuestion(data: Record<string, unknown>): Promise<Question> {
  return request<Question>("/admin/question", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateQuestion(id: string, data: Record<string, unknown>): Promise<Question> {
  return request<Question>(`/admin/question/${id}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteQuestion(id: string): Promise<void> {
  await rawRequest(`/admin/question/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------------------
// Admin – Solutions
// ---------------------------------------------------------------------------

export interface Solution {
  id: string;
  solve_type: string;
  question_id: string;
  [key: string]: unknown;
}

export async function getSolutionTypes(): Promise<SolutionTypeInfo[]> {
  return request<SolutionTypeInfo[]>("/admin/solution/types");
}

export async function getAdminSolutions(queryString: string): Promise<PaginatedResponse<Solution>> {
  return requestPaginated<Solution>(`/admin/solution?${queryString}`);
}

export async function getAdminSolution(id: string): Promise<Solution> {
  return request<Solution>(`/admin/solution/${id}`);
}

/** Query string that skips the background re-judge when `rejudge` is false. */
function rejudgeQuery(rejudge: boolean): string {
  return rejudge ? "" : "?rejudge=false";
}

export async function createSolution(
  type: string,
  data: Record<string, unknown>,
  rejudge = true,
): Promise<Solution> {
  return request<Solution>(`/admin/solution/${type}${rejudgeQuery(rejudge)}`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateSolution(
  id: string,
  data: Record<string, unknown>,
  rejudge = true,
): Promise<Solution> {
  return request<Solution>(`/admin/solution/${id}${rejudgeQuery(rejudge)}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteSolution(id: string): Promise<void> {
  await rawRequest(`/admin/solution/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------------------
// Admin – Question re-judge
// ---------------------------------------------------------------------------

export interface RejudgeStatus {
  pending: boolean;
  failed: boolean;
  done: number | null;
  total: number | null;
}

export async function getQuestionRejudge(questionId: string): Promise<RejudgeStatus> {
  return request<RejudgeStatus>(`/admin/question/${questionId}/rejudge`);
}

export async function startQuestionRejudge(questionId: string): Promise<RejudgeStatus> {
  return request<RejudgeStatus>(`/admin/question/${questionId}/rejudge`, { method: "POST" });
}

// ---------------------------------------------------------------------------
// Admin – Hints
// ---------------------------------------------------------------------------

export interface Hint {
  id: string;
  question_id: string;
  title: string;
  cost: number;
  order: number;
  content?: string;
  question_label?: string | null;
}

export async function getAdminHints(queryString: string): Promise<PaginatedResponse<Hint>> {
  return requestPaginated<Hint>(`/admin/hint?${queryString}`);
}

export async function getAdminHint(id: string): Promise<Hint> {
  return request<Hint>(`/admin/hint/${id}`);
}

export async function createHint(data: {
  question_id: string;
  title: string;
  content: string;
  cost?: number;
  order?: number;
}): Promise<Hint> {
  return request<Hint>("/admin/hint", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateHint(
  id: string,
  data: Partial<Omit<Hint, "id" | "question_id">>,
): Promise<Hint> {
  return request<Hint>(`/admin/hint/${id}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteHint(id: string): Promise<void> {
  await rawRequest(`/admin/hint/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------------------
// Admin – Links
// ---------------------------------------------------------------------------

export type LinkVisibility = "public" | "admin";

export interface AdminLink {
  id: string;
  name: string;
  url: string;
  visibility: LinkVisibility;
  is_enabled: boolean;
}

export async function getAdminLinks(queryString = ""): Promise<PaginatedResponse<AdminLink>> {
  return requestPaginated<AdminLink>(`/admin/link?${queryString}`);
}

export async function createLink(data: {
  name: string;
  url: string;
  visibility: LinkVisibility;
  is_enabled: boolean;
}): Promise<AdminLink> {
  return request<AdminLink>("/admin/link", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateLink(
  id: string,
  data: { name: string; url: string; visibility: LinkVisibility; is_enabled: boolean },
): Promise<AdminLink> {
  return request<AdminLink>(`/admin/link/${id}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteLink(id: string): Promise<void> {
  await rawRequest(`/admin/link/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------------------
// Admin – OAuth Providers
// ---------------------------------------------------------------------------

export interface AdminOAuthProvider {
  id: string;
  slug: string;
  name: string;
  client_id: string;
  discovery_url: string;
  scopes: string;
  icon_url: string | null;
  is_active: boolean;
}

export async function getAdminOAuthProviders(
  queryString = "",
): Promise<PaginatedResponse<AdminOAuthProvider>> {
  return requestPaginated<AdminOAuthProvider>(`/admin/oauth-provider?${queryString}`);
}

export async function createAdminOAuthProvider(data: {
  slug: string;
  name: string;
  client_id: string;
  client_secret: string;
  discovery_url: string;
  scopes: string;
  icon_url: string | null;
  is_active: boolean;
}): Promise<AdminOAuthProvider> {
  return request<AdminOAuthProvider>("/admin/oauth-provider", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateAdminOAuthProvider(
  id: string,
  data: {
    slug?: string;
    name?: string;
    client_id?: string;
    client_secret?: string;
    discovery_url?: string;
    scopes?: string;
    icon_url?: string | null;
    is_active?: boolean;
  },
): Promise<AdminOAuthProvider> {
  return request<AdminOAuthProvider>(`/admin/oauth-provider/${id}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteAdminOAuthProvider(id: string): Promise<void> {
  await rawRequest(`/admin/oauth-provider/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------------------
// Admin – Files
// ---------------------------------------------------------------------------

export interface StoredFile {
  id: string;
  name: string;
  s3_key: string;
  original_filename: string;
  mime_type: string | null;
  file_size: number | null;
  is_public: boolean;
  sha256: string | null;
  created_at: string;
  updated_at: string;
}

export type FileUsageKind =
  | "challenge"
  | "question"
  | "challenge_text"
  | "question_text"
  | "hint_text"
  | "page_text"
  | "notification_text"
  | "config";

export interface FileUsage {
  kind: FileUsageKind;
  target_id: string | null;
  label: string;
  challenge_id: string | null;
}

export interface StoredFileListItem extends StoredFile {
  usages: FileUsage[];
}

export interface UploadedFile extends StoredFile {
  duplicates: StoredFile[];
}

export interface StoredFileDetail extends StoredFile {
  view_url: string;
  download_url: string;
}

export interface FilesSummary {
  count: number;
  total_size: number;
  unused_count: number;
}

/** Whether a usage is a text reference that breaks when the file goes private or away. */
export function isTextUsage(usage: FileUsage): boolean {
  return usage.kind !== "challenge" && usage.kind !== "question";
}

export async function getAdminFiles(
  queryString: string,
): Promise<PaginatedResponse<StoredFileListItem>> {
  return requestPaginated<StoredFileListItem>(`/admin/file?${queryString}`);
}

export async function getAdminFilesSummary(): Promise<FilesSummary> {
  return request<FilesSummary>("/admin/file/summary");
}

export async function getChallengeFiles(challengeId: string): Promise<StoredFile[]> {
  return request<StoredFile[]>(`/admin/challenge/${challengeId}/files`);
}

export async function setChallengeFiles(
  challengeId: string,
  fileIds: string[],
): Promise<StoredFile[]> {
  return request<StoredFile[]>(`/admin/challenge/${challengeId}/files`, {
    method: "PUT",
    body: JSON.stringify({ file_ids: fileIds }),
  });
}

export async function getAdminFile(id: string): Promise<StoredFileDetail> {
  return request<StoredFileDetail>(`/admin/file/${id}`);
}

async function multipartRequest<T>(path: string, method: string, form: FormData): Promise<T> {
  // Do NOT set Content-Type: the browser sets it automatically with the boundary
  const res = await fetch(`${BASE}${path}`, {
    method,
    credentials: "include",
    body: form,
  });
  await throwIfNotOk(res);
  const json: ApiResponse<T> = await res.json();
  // biome-ignore lint/style/noNonNullAssertion: throwIfNotOk ensures response is OK before reaching here
  return json.data!;
}

export async function uploadAdminFile(
  name: string,
  file: File,
  isPublic = false,
): Promise<UploadedFile> {
  const form = new FormData();
  form.append("name", name);
  form.append("upload", file);
  form.append("is_public", String(isPublic));
  return multipartRequest("/admin/file", "POST", form);
}

export async function updateAdminFile(
  id: string,
  opts: { name?: string; file?: File },
): Promise<StoredFile> {
  const form = new FormData();
  if (opts.name !== undefined) form.append("name", opts.name);
  if (opts.file !== undefined) form.append("upload", opts.file);
  return multipartRequest(`/admin/file/${id}`, "PUT", form);
}

export async function deleteAdminFile(id: string, force = false): Promise<void> {
  await rawRequest(`/admin/file/${id}${force ? "?force=true" : ""}`, { method: "DELETE" });
}

/** Stable URL for a public file; redirects to a freshly presigned S3 URL. */
export function publicFileUrl(id: string): string {
  return `${BASE}/file/${id}/view`;
}

export async function markFilePublic(id: string, isPublic: boolean): Promise<StoredFile> {
  const form = new FormData();
  form.append("is_public", isPublic ? "1" : "0");
  return multipartRequest(`/admin/file/${id}`, "PUT", form);
}

// ---------------------------------------------------------------------------
// Custom Pages
// ---------------------------------------------------------------------------

export interface CustomPage {
  id: string;
  slug: string;
  title: string;
  content: string;
  is_published: boolean;
  nav_placement: "footer" | "nav" | null;
  created_at: string;
  updated_at: string;
}

export interface PublicPageSummary {
  slug: string;
  title: string;
  nav_placement: "footer" | "nav" | null;
}

export interface PublicPageDetail {
  slug: string;
  title: string;
  content: string;
  nav_placement: "footer" | "nav" | null;
}

export async function getAdminPages(queryString: string): Promise<PaginatedResponse<CustomPage>> {
  return requestPaginated<CustomPage>(`/admin/page?${queryString}`);
}

export async function getAdminPage(id: string): Promise<CustomPage> {
  return request<CustomPage>(`/admin/page/${id}`);
}

export async function createAdminPage(data: {
  slug: string;
  title: string;
  content?: string;
  is_published?: boolean;
  nav_placement?: "footer" | "nav" | null;
}): Promise<CustomPage> {
  return request<CustomPage>("/admin/page", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateAdminPage(
  id: string,
  data: {
    slug?: string;
    title?: string;
    content?: string;
    is_published?: boolean;
    nav_placement?: "footer" | "nav" | null;
  },
): Promise<CustomPage> {
  return request<CustomPage>(`/admin/page/${id}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function deleteAdminPage(id: string): Promise<void> {
  await rawRequest(`/admin/page/${id}`, { method: "DELETE" });
}

export async function getPublishedPages(): Promise<PublicPageSummary[]> {
  return request<PublicPageSummary[]>("/page");
}

export async function getPublishedPage(slug: string): Promise<PublicPageDetail> {
  return request<PublicPageDetail>(`/page/${slug}`);
}

// ---------------------------------------------------------------------------
// Generic plugin sub-entity CRUD
// Used by the SubEntitySection component driven by SubEntityDef metadata.
// ---------------------------------------------------------------------------

export async function listSubEntities(
  endpoint: string,
  questionIdField: string,
  questionId: string,
): Promise<Record<string, unknown>[]> {
  const params = new URLSearchParams({
    [questionIdField]: questionId,
    items_per_page: "100",
  });
  const resp = await requestPaginated<Record<string, unknown>>(`${endpoint}?${params}`);
  return resp.data;
}

export async function createSubEntity(
  endpoint: string,
  data: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(endpoint, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateSubEntity(
  endpoint: string,
  id: string,
  data: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(`${endpoint}/${id}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteSubEntity(endpoint: string, id: string): Promise<void> {
  await rawRequest(`${endpoint}/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------------------
// Public – Scoreboard
// ---------------------------------------------------------------------------

export interface ScoreboardCustomField {
  name: string;
  label: string;
}

export interface ScoreboardEntry {
  rank: number;
  team_id: string;
  team_name: string;
  team_bracket: string | null;
  total: number;
  custom_fields: Record<string, string>;
}

export interface Scoreboard {
  entries: ScoreboardEntry[];
  computed_at: string;
  brackets: string[];
  custom_fields: ScoreboardCustomField[];
}

export interface SolveDetail {
  submission_id: string;
  question_id: string;
  question_label: string;
  challenge_id: string;
  challenge_title: string;
  points_earned: number;
  wrong_attempts: number;
  solved_at: string;
}

export interface AdjustmentDetail {
  id: string;
  amount: number;
  reason: string;
  challenge_id: string | null;
  challenge_title: string | null;
  applied_at: string;
}

export interface TeamScoreDetail {
  team_id: string;
  team_name: string;
  total: number;
  solve_points: number;
  adjustment_points: number;
  hint_points: number;
  solves: SolveDetail[];
  adjustments: AdjustmentDetail[];
  computed_at: string;
}

export interface ScoreEvent {
  ts: string;
  cumulative: number;
}

export interface TeamScoreSeries {
  team_id: string;
  team_name: string;
  rank: number;
  events: ScoreEvent[];
}

export interface ScoreboardHistory {
  series: TeamScoreSeries[];
  computed_at: string;
}

export async function getScoreboard(bracket?: string, token?: string | null): Promise<Scoreboard> {
  const params = new URLSearchParams();
  if (bracket) params.set("bracket", bracket);
  const qs = params.toString();
  return request<Scoreboard>(qs ? `/scoreboard?${qs}` : "/scoreboard", bearer(token));
}

export interface AdminScoreboardEntry {
  rank: number;
  team_id: string;
  team_name: string;
  team_bracket: string | null;
  total: number;
  solve_points: number;
  adjustment_points: number;
  hint_points: number;
  solve_count: number;
  last_solve_at: string | null;
  custom_fields: Record<string, string>;
}

export interface AdminScoreboard {
  entries: AdminScoreboardEntry[];
  computed_at: string;
  brackets: string[];
  custom_fields: ScoreboardCustomField[];
  /** CSV export column ids, in export order. */
  export_columns: string[];
}

export async function getAdminScoreboard(bracket?: string): Promise<AdminScoreboard> {
  const params = new URLSearchParams();
  if (bracket) params.set("bracket", bracket);
  const qs = params.toString();
  return request<AdminScoreboard>(qs ? `/admin/scoreboard?${qs}` : "/admin/scoreboard");
}

export type ScoreboardExportFormat = "csv" | "json" | "ctftime";

export interface ScoreboardExportOptions {
  format: ScoreboardExportFormat;
  bracket?: string;
  /** CSV only; ids from `AdminScoreboard.export_columns`, empty means every column. */
  columns?: string[];
}

export function adminScoreboardExportUrl({
  format,
  bracket,
  columns = [],
}: ScoreboardExportOptions): string {
  const params = new URLSearchParams({ format });
  if (bracket) params.set("bracket", bracket);
  if (format === "csv") for (const c of columns) params.append("columns", c);
  return `${BASE}/admin/scoreboard/export?${params}`;
}

export async function getTeamScore(teamId: string): Promise<TeamScoreDetail> {
  return request<TeamScoreDetail>(`/scoreboard/team/${teamId}`);
}

export async function getScoreboardHistory(
  limit = 10,
  bracket?: string,
  token?: string | null,
): Promise<ScoreboardHistory> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (bracket) params.set("bracket", bracket);
  return request<ScoreboardHistory>(`/scoreboard/history?${params}`, bearer(token));
}

// ---------------------------------------------------------------------------
// Admin – Score Adjustments
// ---------------------------------------------------------------------------

export interface ScoreAdjustment {
  id: string;
  team_id: string;
  amount: number;
  reason: string;
  challenge_id: string | null;
  created_by_id: string;
  team_name: string | null;
  challenge_title: string | null;
  created_by_username: string | null;
}

export async function getAdminScoreAdjustments(
  queryString: string,
): Promise<PaginatedResponse<ScoreAdjustment>> {
  return requestPaginated<ScoreAdjustment>(`/admin/score-adjustment?${queryString}`);
}

export async function getAdminTeamScoreAdjustments(
  teamId: string,
  queryString: string,
): Promise<PaginatedResponse<ScoreAdjustment>> {
  return requestPaginated<ScoreAdjustment>(
    `/admin/team/${teamId}/score-adjustments?${queryString}`,
  );
}

export async function createAdminScoreAdjustment(data: {
  team_id: string;
  amount: number;
  reason: string;
  challenge_id?: string | null;
}): Promise<ScoreAdjustment> {
  return request<ScoreAdjustment>("/admin/score-adjustment", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateAdminScoreAdjustment(
  id: string,
  data: { amount?: number; reason?: string; challenge_id?: string | null },
): Promise<ScoreAdjustment> {
  return request<ScoreAdjustment>(`/admin/score-adjustment/${id}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteAdminScoreAdjustment(id: string): Promise<void> {
  await rawRequest(`/admin/score-adjustment/${id}`, { method: "DELETE" });
}

export async function invalidateScoreboardCache(teamId?: string): Promise<void> {
  const params = teamId ? `?team_id=${teamId}` : "";
  await rawRequest(`/admin/scoreboard/invalidate${params}`, { method: "POST" });
}

// ---------------------------------------------------------------------------
// OAuth helpers
// ---------------------------------------------------------------------------

export function oauthAuthorizeUrl(slug: string, redirectUrl?: string): string {
  const params = redirectUrl ? `?redirect_url=${encodeURIComponent(redirectUrl)}` : "";
  return `${BASE}/auth/providers/${slug}/authorize${params}`;
}

// ---------------------------------------------------------------------------
// Admin – OAuth Clients (OAuth Server)
// ---------------------------------------------------------------------------

export interface AdminOAuthClient {
  id: string;
  name: string;
  description: string | null;
  client_id: string;
  redirect_uris: string;
  allowed_scopes: string;
  allowed_roles: string;
  is_active: boolean;
  created_at: string;
  endpoints: {
    metadata: string;
    authorize: string;
    token: string;
    userinfo: string;
  };
}

export interface AdminOAuthClientCreated extends AdminOAuthClient {
  /** Raw client secret — shown only at creation time. */
  client_secret: string;
}

export async function getAdminOAuthClients(
  queryString = "",
): Promise<PaginatedResponse<AdminOAuthClient>> {
  return requestPaginated<AdminOAuthClient>(`/admin/oauth-client?${queryString}`);
}

export async function createAdminOAuthClient(data: {
  name: string;
  description: string | null;
  redirect_uris: string;
  allowed_scopes: string;
  allowed_roles: string;
  is_active: boolean;
}): Promise<AdminOAuthClientCreated> {
  return request<AdminOAuthClientCreated>("/admin/oauth-client", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateAdminOAuthClient(
  id: string,
  data: {
    name?: string;
    description?: string | null;
    redirect_uris?: string;
    allowed_scopes?: string;
    allowed_roles?: string;
    is_active?: boolean;
  },
): Promise<AdminOAuthClient> {
  return request<AdminOAuthClient>(`/admin/oauth-client/${id}`, {
    method: "PUT",
    body: JSON.stringify({ id, ...data }),
  });
}

export async function deleteAdminOAuthClient(id: string): Promise<void> {
  await rawRequest(`/admin/oauth-client/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------------------
// Admin – Events
// ---------------------------------------------------------------------------

export interface AdminEvent {
  id: string;
  created_at: string;
  event_type: string;
  category: string;
  ip: string | null;
  meta: Record<string, unknown>;
  actor_id: string | null;
  actor_username: string | null;
  target_type: string | null;
  target_id: string | null;
  target_label: string | null;
}

export async function getAdminEvents(queryString: string): Promise<PaginatedResponse<AdminEvent>> {
  return requestPaginated<AdminEvent>(`/admin/event?${queryString}`);
}

export async function getAdminUserEvents(
  userId: string,
  queryString: string,
): Promise<PaginatedResponse<AdminEvent>> {
  return requestPaginated<AdminEvent>(`/admin/user/${userId}/events?${queryString}`);
}

// ---------------------------------------------------------------------------
// Admin – Stats
// ---------------------------------------------------------------------------

export interface QuestionStats {
  question_id: string;
  question_label: string;
  question_index: number;
  points: number;
  attempt_count: number;
  correct_count: number;
  teams_attempted: number;
  teams_solved: number;
  hint_unlock_count: number;
  hint_cost_spent: number;
  first_blood_team_name: string | null;
  first_blood_at: string | null;
}

export interface ChallengeStats {
  challenge_id: string;
  challenge_title: string;
  category: string | null;
  points: number;
  question_count: number;
  attempt_count: number;
  correct_count: number;
  teams_attempted: number;
  teams_solved: number;
  hint_unlock_count: number;
  hint_cost_spent: number;
  first_blood_team_id: string | null;
  first_blood_team_name: string | null;
  first_blood_at: string | null;
  questions: QuestionStats[];
}

export async function getAdminAllChallengeStats(): Promise<ChallengeStats[]> {
  return request<ChallengeStats[]>("/admin/stats/challenges");
}

export async function getAdminTeamScore(teamId: string): Promise<TeamScoreDetail> {
  return request<TeamScoreDetail>(`/admin/team/${teamId}/score`);
}

export async function getAdminTeamChallengeStats(teamId: string): Promise<TeamChallengeStats[]> {
  return request<TeamChallengeStats[]>(`/admin/team/${teamId}/challenge-stats`);
}

// ---------------------------------------------------------------------------
// OAuth2 Server — consent flow (user-facing)
// ---------------------------------------------------------------------------

export interface OAuthConsentInfo {
  client_id: string;
  client_name: string;
  client_description: string | null;
  requested_scopes: string[];
  username: string;
}

export async function getOAuthConsentInfo(
  clientId: string,
  redirectUri: string,
  scope: string,
): Promise<OAuthConsentInfo> {
  const params = new URLSearchParams({ client_id: clientId, redirect_uri: redirectUri, scope });
  return request<OAuthConsentInfo>(`/oauth2/client-info?${params}`);
}

export interface OAuthConsentParams {
  client_id: string;
  redirect_uri: string;
  scope: string;
  state?: string;
  code_challenge?: string;
  code_challenge_method?: string;
}

export async function approveOAuthConsent(
  params: OAuthConsentParams,
): Promise<{ redirect_to: string }> {
  return request<{ redirect_to: string }>("/oauth2/authorize/approve", {
    method: "POST",
    body: JSON.stringify(params),
  });
}

// ---------------------------------------------------------------------------
// Admin – Plugins
// ---------------------------------------------------------------------------

export interface Plugin {
  key: string;
  name: string;
  display_name: string;
  version: string | null;
  description: string | null;
  authors: string[];
  repo_url: string | null;
  homepage_url: string | null;
  is_builtin: boolean;
  is_active: boolean;
  is_official: boolean;
  is_disabled: boolean;
  has_config: boolean;
  missing_bundles: string[];
  load_error: string | null;
}

export async function getAdminPlugins(): Promise<Plugin[]> {
  return request<Plugin[]>("/admin/plugins");
}

// ---------------------------------------------------------------------------
// Admin – Backups
// ---------------------------------------------------------------------------

/** What triggered a dump; null for dumps taken before sources were recorded. */
export type BackupSource = "manual" | "auto" | "pre_restore";

export interface DatabaseBackup {
  key: string;
  size: number;
  created_at: string;
  revision: string | null;
  source: BackupSource | null;
}

export interface BackupListing {
  backups: DatabaseBackup[];
  /** Outcome of the last restore ("ok …" / "failed …"), or null if none ran. */
  last_restore: string | null;
}

export async function getAdminBackups(): Promise<BackupListing> {
  return request<BackupListing>("/admin/backup");
}

export async function createAdminBackup(): Promise<DatabaseBackup> {
  return request<DatabaseBackup>("/admin/backup", { method: "POST" });
}

export async function restoreAdminBackup(key: string): Promise<void> {
  await rawRequest(`/admin/backup/restore?key=${encodeURIComponent(key)}`, {
    method: "POST",
  });
}

export async function deleteAdminBackup(key: string): Promise<void> {
  await rawRequest(`/admin/backup?key=${encodeURIComponent(key)}`, { method: "DELETE" });
}

/** Issue a one-time ticket and return the URL streaming the dump; navigate to it to download. */
export async function adminBackupDownloadUrl(key: string): Promise<string> {
  const { ticket } = await request<{ ticket: string }>(
    `/admin/backup/download?key=${encodeURIComponent(key)}`,
    { method: "POST" },
  );
  return `${BASE}/admin/backup/download?ticket=${encodeURIComponent(ticket)}`;
}

// ---------------------------------------------------------------------------
// Admin – Content bundle (import / export)
// ---------------------------------------------------------------------------

export type BundleEntityKind =
  | "challenge"
  | "question"
  | "hint"
  | "solution"
  | "file"
  | "page"
  | "link"
  | "custom_field"
  | "config";

export type BundleAction =
  | "create"
  | "update"
  | "event_state"
  | "recreate"
  | "delete"
  | "conflict"
  | "blocked"
  | "skipped"
  | "unchanged";

export interface BundlePlanEntry {
  kind: BundleEntityKind;
  id: string;
  label: string;
  action: BundleAction;
  parent_id: string | null;
  changes: Record<string, [unknown, unknown]>;
  reason: string | null;
}

export interface BundleManifest {
  format_version: number;
  nexctf_version: string;
  exported_at: string;
  challenge_types: string[];
  solve_types: string[];
  plugins: string[];
}

export interface BundlePlan {
  import_key: string;
  prune: boolean;
  manifest: BundleManifest;
  counts: Record<string, number>;
  entries: BundlePlanEntry[];
}

export interface BundleApplyResult {
  counts: Record<string, number>;
  entries: BundlePlanEntry[];
}

export interface BundleExportOptions {
  includeFiles: boolean;
  /** Puts SECRET settings into the archive in clear text. Off unless asked for. */
  includeSecrets: boolean;
}

/** Issue a one-time export ticket and return the URL downloading the archive. */
export async function adminBundleExportUrl({
  includeFiles,
  includeSecrets,
}: BundleExportOptions): Promise<string> {
  const params = new URLSearchParams({
    include_files: String(includeFiles),
    include_secrets: String(includeSecrets),
  });
  const { ticket } = await request<{ ticket: string }>(`/admin/bundle/export?${params}`, {
    method: "POST",
  });
  return `${BASE}/admin/bundle/export?ticket=${encodeURIComponent(ticket)}`;
}

export async function planAdminBundleImport(file: File, prune: boolean): Promise<BundlePlan> {
  const form = new FormData();
  form.append("upload", file);
  form.append("prune", String(prune));
  return multipartRequest<BundlePlan>("/admin/bundle/import/plan", "POST", form);
}

export async function applyAdminBundleImport(
  importKey: string,
  prune: boolean,
): Promise<BundleApplyResult> {
  return request<BundleApplyResult>("/admin/bundle/import/apply", {
    method: "POST",
    body: JSON.stringify({
      import_key: importKey,
      prune,
    }),
  });
}

// ---------------------------------------------------------------------------
// Admin – Scheduler
// ---------------------------------------------------------------------------

export interface SchedulerJobType {
  type_name: string;
  create_schema: JsonSchema;
  update_schema: JsonSchema;
}

export interface SchedulerJob {
  id: string;
  name: string;
  job_type: string;
  is_active: boolean;
  scheduled_at: string;
  cron_expression: string | null;
  params: Record<string, unknown>;
  last_run: string | null;
  created_at: string;
  created_by_id: string;
}

export interface SchedulerTask {
  id: string;
  job_id: string;
  status: "pending" | "success" | "failed" | "skipped" | "cancelled";
  started_at: string;
  completed_at: string | null;
  /** The task-queue job running it, whose dashboard page holds any traceback. */
  queue_job_id: number | null;
  created_at: string;
}

export async function getAdminSchedulerJobTypes(): Promise<SchedulerJobType[]> {
  return request<SchedulerJobType[]>("/admin/scheduler/jobs/types");
}

export async function getAdminSchedulerJobs(
  queryString: string,
): Promise<PaginatedResponse<SchedulerJob>> {
  return requestPaginated<SchedulerJob>(`/admin/scheduler/jobs?${queryString}`);
}

export async function getAdminSchedulerJob(id: string): Promise<SchedulerJob> {
  return request<SchedulerJob>(`/admin/scheduler/jobs/${id}`);
}

export async function getAdminSchedulerJobTasks(
  jobId: string,
  queryString: string,
): Promise<PaginatedResponse<SchedulerTask>> {
  return requestPaginated<SchedulerTask>(`/admin/scheduler/jobs/${jobId}/tasks?${queryString}`);
}

export async function createAdminSchedulerJob(data: {
  name: string;
  job_type: string;
  scheduled_at?: string;
  cron_expression?: string | null;
  is_active: boolean;
  params: Record<string, unknown>;
}): Promise<SchedulerJob> {
  return request<SchedulerJob>("/admin/scheduler/jobs", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateAdminSchedulerJob(
  id: string,
  data: {
    name?: string;
    scheduled_at?: string;
    cron_expression?: string | null;
    is_active?: boolean;
    params?: Record<string, unknown>;
  },
): Promise<SchedulerJob> {
  return request<SchedulerJob>(`/admin/scheduler/jobs/${id}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function deleteAdminSchedulerJob(id: string): Promise<void> {
  await rawRequest(`/admin/scheduler/jobs/${id}`, { method: "DELETE" });
}

export interface CronPreview {
  timezone: string;
  next_runs: string[];
}

export async function getAdminSchedulerCronNext(expr: string): Promise<CronPreview> {
  return request<CronPreview>(`/admin/scheduler/cron/next?expr=${encodeURIComponent(expr)}`);
}

export async function runAdminSchedulerJob(id: string): Promise<SchedulerTask> {
  return request<SchedulerTask>(`/admin/scheduler/jobs/${id}/run`, {
    method: "POST",
  });
}
