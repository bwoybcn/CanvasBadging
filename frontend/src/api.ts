// SPDX-License-Identifier: AGPL-3.0-or-later
/** Minimal API client. The session token lives in memory only (ADR-0015, no cookies). */

// Types with a model in the API come from api.gen.ts, which is written from the API description
// (`oc api-types`), so they cannot drift from the server. The types still written by hand below
// are for routes that return a plain dictionary and so have no model to write from yet.
import type * as Api from "./api.gen";
import { fieldProblems, type FieldError } from "./fieldErrors";
import { currentToken } from "./session";

export interface Problem {
  status: number;
  code: string;
  title: string;
  detail?: string | null;
  request_id?: string | null;
  /** Which fields were refused and why (present on a 422). */
  errors?: FieldError[] | null;
}

export class ApiError extends Error {
  constructor(public problem: Problem) {
    super(problem.title);
  }
}

export async function apiFetch<T>(
  path: string,
  token: string | null,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("accept", "application/json");
  if (init.body) headers.set("content-type", "application/json");
  const bearer = currentToken(token);
  if (bearer) headers.set("authorization", `Bearer ${bearer}`);
  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    let problem: Problem = {
      status: res.status,
      code: "HTTP_ERROR",
      title: res.statusText,
    };
    try {
      problem = await res.json();
    } catch {
      /* not JSON */
    }
    throw new ApiError(problem);
  }
  return res.json() as Promise<T>;
}

export type DevUser = Api.DevUser;

/** The signed-in person. The `is_…` and `may_…` answers are worked out by the server from the
 * person's roles and the institution's policy, so the screens keep no role list of their own. */
export type Me = Api.MeOut;

/** Every role a person can hold, and the kinds of thing a role is held over. */
export type Role = Api.MembershipOut["role"];
export type ScopeType = Api.MembershipOut["scope_type"];
/** A role an administrator may grant, with the kind of thing it is granted over. */
export type GrantableRole = Api.GrantableRoleOut;

/** One line of the home page's to-do list, and the list itself. */
export type Task = Api.TaskOut;
export type Todo = Api.TodoOut;
/** Which emails the signed-in person gets. */
export type EmailChoices = Api.EmailChoicesOut;
/** Access after leaving: the personal address, where to sign in, and an email session. */
export type PersonalEmail = Api.PersonalEmailOut;
export type SignInInstitution = Api.SignInInstitutionOut;
export type EmailSession = Api.EmailSessionOut;

/** The course a Canvas launch opened Badges in. */
export type LaunchCourse = Api.LaunchCourseOut;

/* ---- W5: authoring, rules and awards ------------------------------------------------------ */

export type Json = Record<string, unknown>;

/** JSON request helper: sends ``body`` as JSON with the given method. */
export function apiSend<T>(
  path: string,
  token: string | null,
  method: string,
  body?: unknown,
  headers?: Record<string, string>,
): Promise<T> {
  return apiFetch<T>(path, token, {
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
    headers,
  });
}

export type AwardPolicy = "automatic" | "lecturer_confirmed" | "manual";

/** A course the person can see. `staff` says whether they work on its badges (its own staff,
 * or an administrator over it), as the server decides it. */
export type Course = Api.CourseOut;

/** A badge's team where the course has badge teams switched on. */
export interface BadgeTeam {
  enabled: boolean;
  members: {
    user_id: string;
    name: string | null;
    role: "owner" | "editor" | "awarder";
  }[];
  candidates: { user_id: string; name: string | null }[];
  can_manage: boolean;
  /** The owner (still course staff) or an administrator may hand the badge to someone else. */
  can_transfer?: boolean;
}

export interface IssuerRef {
  id: string;
  name: string;
  did: string;
}

export interface Catalogue {
  categories: string[];
  competency_categories: string[];
  demonstration_kinds: Record<string, string>;
  achievement_types: string[];
  review_checklist: string[];
  /** The institution's graduate attributes, to tag a badge with. */
  graduate_attributes?: GraduateAttribute[];
  /** The institution's Liverpool Hallmarks, to tag a badge with (same shape). */
  hallmarks?: GraduateAttribute[];
  /** The institution's Liverpool Advantage Award categories (same shape). */
  award_categories?: GraduateAttribute[];
}

export type Skill = Api.Skill;
export type GraduateAttribute = Api.GraduateAttribute;
export type GraduateAttributeIn = Api.AttributeIn;

/** A template pack an administrator can install (graduate attributes and templates). */
export interface TemplatePack {
  key: string;
  name: string;
  description: string;
  attributes: string[];
  hallmarks?: string[];
  award_categories?: string[];
  templates: string[];
}

export interface DraftFields {
  title?: string | null;
  short_description?: string | null;
  description?: string | null;
  learning_outcomes?: string[] | null;
  criteria_narrative?: string | null;
  category?: string | null;
  achievement_type?: string | null;
  demonstration_kind?: string | null;
  evidence_description?: string | null;
  validity_days?: number | null;
  skills?: Skill[] | null;
  /** Keys from the institution's graduate attribute list. */
  graduate_attributes?: string[] | null;
  /** Keys from the institution's hallmark list. */
  hallmarks?: string[] | null;
  /** Keys from the institution's Liverpool Advantage Award category list. */
  award_categories?: string[] | null;
  asset_id?: string | null;
  award_policy?: AwardPolicy | null;
}

export type LeafRule =
  | { id?: string; type: "module_completed"; module_id: string }
  | { id?: string; type: "modules_completed"; module_ids: string[] }
  | { id?: string; type: "assignment_submitted"; assignment_id: string }
  | {
      id?: string;
      type: "assignment_score";
      assignment_id: string;
      operator: ">=";
      threshold_percent: number;
    }
  | { id?: string; type: "manual_approval"; instructions: string };

export interface GroupRule {
  id?: string;
  type: "group";
  mode: "ALL" | "ANY";
  rules: LeafRule[];
}

export type Rule = LeafRule | GroupRule;

export interface RuleSet {
  mode: "ALL" | "ANY";
  rules: Rule[];
}

export interface Issue {
  field: string;
  code: string;
  message: string;
  severity: "error" | "warning" | string;
}

export interface Version {
  id: string;
  version_no: number;
  frozen: boolean;
  title: string;
  short_description: string;
  description: string;
  learning_outcomes: string[];
  criteria_narrative: string;
  category: string;
  achievement_type: string;
  demonstration_kind: string;
  evidence_description: string | null;
  validity_days: number | null;
  skills: Skill[];
  graduate_attributes: GraduateAttribute[];
  hallmarks?: GraduateAttribute[];
  award_categories?: GraduateAttribute[];
  asset_id: string | null;
  award_policy: AwardPolicy | null;
  credit_claim_approved: boolean;
  content_hash: string | null;
  published_at: string | null;
}

export interface Review {
  id: string;
  version_id: string;
  reviewer: string | null;
  decision: string;
  checklist: Record<string, boolean>;
  comment: string | null;
  created_at: string;
  without_review?: boolean;
}

/** How the working version would be reviewed if submitted now (set per area and per badge). */
export type ReviewRequirement = Api.ReviewRequirement;
export type ReviewMode = ReviewRequirement["mode"];

export interface Definition {
  id: string;
  state: "draft" | "in_review" | "approved" | "published" | "archived";
  course_id: string | null;
  issuer: { id?: string; name?: string; did?: string };
  owner_user_id: string;
  award_policy: string;
  live_version_id: string | null;
  working_version: Version;
  rules: RuleSet | null;
  readiness: Issue[];
  reviews: Review[];
  can_edit: boolean;
  can_review: boolean;
  can_award?: boolean;
  /** Sent back as If-Match when saving, so a save from an out-of-date form is refused. */
  revision: string;
  effective_award_policy: AwardPolicy | null;
  review: ReviewRequirement;
}

export interface DefinitionSummary {
  id: string;
  state: Definition["state"];
  course_id: string | null;
  title: string;
  category: string;
  version_no: number;
  live_version_id: string | null;
  award_policy: string;
  updated_at: string;
  course_title?: string | null;
  can_award?: boolean;
  /** Graduate attribute and hallmark names on the version listed, for grouping. */
  attribute_names?: string[];
  hallmark_names?: string[];
  award_category_names?: string[];
}

export type Asset = Api.AssetOut;

export interface ArtworkTemplate {
  key: string;
  name: string;
  description: string;
  licence: string;
}

export interface SyncState {
  last_run: {
    status: string;
    kind: string;
    started_at: string;
    finished_at: string | null;
    error_code: string | null;
    failed_learners: number;
  } | null;
  last_success_at: string | null;
}

export interface CanvasModule {
  id: string;
  name: string;
  published: boolean;
  has_requirements: boolean;
  requirement_type: string | null;
  usable: boolean;
}

export interface CanvasAssignment {
  id: string;
  name: string;
  points_possible: number | null;
  published: boolean;
  score_rules_allowed: boolean;
}

export interface Preview {
  preview: true;
  notice: string;
  version_no: number;
  state: string;
  artwork: { data_url: string | null; alt_text: string | null };
  achievement: {
    title: string;
    short_description: string;
    description: string;
    category: string;
    achievement_type: string;
    demonstration: string | null;
    learning_outcomes: string[];
    criteria: string;
    requirements: string[];
    skills: Skill[];
    validity_days: number | null;
  };
  issuer: { name: string | null; url: string | null; did: string | null };
  [key: string]: unknown;
}

export interface Decision {
  id: string;
  version_id: string;
  definition_id: string;
  badge_title: string;
  user_id: string;
  learner_name: string | null;
  kind: "automatic" | "confirmed" | "manual" | string;
  status: string;
  justification: string | null;
  evidence: Json[];
  rejection_reason: string | null;
  decided_at: string;
  current_eligibility: Json | null;
}

/** What "award all" did: how many went through, and why each of the rest was left waiting. */
export type ConfirmAllResult = Api.ConfirmAllOut;

export interface Requirement {
  rule_id: string;
  type: string;
  description: string;
  outcome: "met" | "not_met" | "unknown";
  status: "complete" | "incomplete" | "pending";
  confirmed: boolean;
  label: string;
  explanation_code: string;
  message: string;
  as_of: string | null;
  children?: {
    rule_id: string;
    description: string;
    outcome: string;
    confirmed: boolean;
    label: string;
  }[];
}

export interface LearnerBadge {
  definition_id: string;
  version_id: string;
  course: { id: string; title: string };
  title: string;
  short_description: string;
  category: string;
  issuer: string | null;
  image: { data_url: string | null; alt_text: string | null };
  award_policy: string;
  status: string;
  outcome: string;
  credential_id: string | null;
  progress: { completed: number; total: number; mode: "ALL" | "ANY" };
  requirements: Requirement[];
}

export interface CourseProgress {
  course: { id: string; title: string };
  badges: {
    definition_id: string;
    version_id: string;
    title: string;
    award_policy: string | null;
    rules: string[];
    source_flags: string[];
  }[];
  learners: {
    user_id: string;
    name: string | null;
    cells: {
      version_id: string;
      outcome: string | null;
      evaluated_at: string | null;
      codes: string[];
      progress: { completed: number; total: number } | null;
      decision_status: string | null;
      decision_id: string | null;
      credential_id?: string | null;
      /** Whether the issued badge still stands. */
      credential_state?: CredentialState | null;
    }[];
  }[];
}

export const STATE_LABELS: Record<Definition["state"], string> = {
  draft: "Draft",
  in_review: "In review",
  approved: "Approved",
  published: "Published",
  archived: "Archived",
};

export const POLICY_LABELS: Record<string, string> = {
  automatic: "Automatic when requirements are met",
  lecturer_confirmed: "Staff confirm each award",
  manual: "Manual award with justification",
};

/** Shown wherever a request is refused because the session is over. */
export const SESSION_ENDED =
  "Your session has ended. Choose Badges in the Canvas course menu again to carry on.";

/** What went wrong, one sentence per problem, in words the person can act on. */
export function problemLines(error: unknown): string[] {
  if (error instanceof ApiError) {
    const p = error.problem;
    if (p.status === 401) return [SESSION_ENDED];
    // The server says only "validation failed" for a refused form: name the fields instead.
    if (p.code === "VALIDATION_FAILED" && p.errors?.length)
      return fieldProblems(p.errors);
    // A server error behind a proxy can arrive with no title at all; never show an empty message.
    return [p.detail || p.title || "Something went wrong. Please try again."];
  }
  return ["Something went wrong. Please try again."];
}

export function problemText(error: unknown): string {
  return problemLines(error).join(" ");
}

/* ---- W6: collection, sharing and LinkedIn ------------------------------------------------- */

/** Whether an issued badge still stands. The server works it out in one place
 * (credentials/state.py) for every list, filter, count and page; the screens only show it. */
export type CredentialState = Api.CredentialSummary["status"];

export type ShareState = Api.ShareState;

export type CredentialSummary = Api.CredentialSummary;

export interface VerificationCheck {
  name: string;
  status: string;
  ok: boolean;
  detail: string;
}

export interface Verification {
  result: "verified" | "revoked" | "expired" | "invalid" | "unable_to_verify";
  label: string;
  checks: VerificationCheck[];
  explanation: string;
  checked_at: string;
}

export interface LinkedInField {
  key: string;
  label: string;
  value: string | null;
}

export interface LinkedIn {
  fields: LinkedInField[];
  add_to_profile_url: string | null;
  needs_share: boolean;
  note: string;
}

export interface Evidence {
  narrative: string;
  url: string | null;
  genre: string | null;
}

export interface CredentialDetail extends CredentialSummary {
  /** Present when the issuer has revoked or suspended the badge. */
  withdrawal?: {
    state: "revoked" | "suspended";
    on: string | null;
    reason_code: string | null;
    issuer_name: string;
  } | null;
  description: string;
  criteria: string;
  achievement_type: string | null;
  learning_outcomes: string[];
  skills: { name: string | null; url: string | null; framework?: string | null }[];
  graduate_attributes?: { name: string | null; description?: string | null; framework?: string | null }[];
  hallmarks?: { name: string | null; description?: string | null; framework?: string | null }[];
  award_categories?: { name: string | null; description?: string | null; framework?: string | null }[];
  evidence: Evidence[];
  issuer: { name: string; id: string; url: string | null; institution: string };
  verification: Verification;
  linkedin: LinkedIn;
}

export interface SharePreview {
  public: {
    credential_name: string;
    recipient_name: string | null;
    evidence: Evidence[];
    [key: string]: unknown;
  };
  visible: { label: string; value: string }[];
  never_shared: string[];
  search_engines: string;
  withdrawing: string;
}

export interface ShareOut {
  share: ShareState;
  linkedin: LinkedIn;
  preview: SharePreview;
}

export const CREDENTIAL_STATE: Record<
  CredentialState,
  { label: string; color: "success" | "danger" | "warning" }
> = {
  active: { label: "Valid", color: "success" },
  revoked: { label: "Revoked", color: "danger" },
  suspended: { label: "Suspended", color: "warning" },
  expired: { label: "Expired", color: "warning" },
};

export function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  const d = new Date(value);
  return Number.isNaN(d.getTime())
    ? value
    : d.toLocaleDateString("en-GB", {
        day: "numeric",
        month: "long",
        year: "numeric",
        timeZone: "UTC",
      });
}

/* ---- W7: institutional governance ----------------------------------------------------------- */

/**
 * Download an authenticated file (CSV, JSON) without putting the token in a URL (no cookies,
 * ADR-0015). Uses the server's Content-Disposition filename when there is one.
 */
export async function downloadFile(
  path: string,
  token: string | null,
  filename: string,
): Promise<void> {
  const headers = new Headers();
  const bearer = currentToken(token);
  if (bearer) headers.set("authorization", `Bearer ${bearer}`);
  const res = await fetch(path, { headers });
  if (!res.ok) {
    let problem: Problem = {
      status: res.status,
      code: "HTTP_ERROR",
      title: res.statusText,
    };
    try {
      problem = await res.json();
    } catch {
      /* not JSON */
    }
    throw new ApiError(problem);
  }
  const match = /filename="([^"]+)"/.exec(
    res.headers.get("content-disposition") ?? "",
  );
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] ?? filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export interface OrgUnit {
  id: string;
  name: string;
  kind: "faculty" | "department" | "programme" | "service" | "other";
  parent_id: string | null;
  may_issue: boolean;
  effective_may_issue: boolean;
  status: "active" | "archived";
  manageable: boolean;
  /** This unit's own review overrides; a missing key inherits from above. */
  review_policy: AreaReviewPolicy;
  effective_review: Required<AreaReviewPolicy> & {
    sources: Record<keyof AreaReviewPolicy, string | null>;
  };
}

/** A Canvas account or sub-account, as last read from Canvas, and the area it is linked to. */
export interface CanvasAccount {
  id: string;
  account_id: string;
  name: string;
  parent_account_id: string | null;
  depth: number;
  org_unit_id: string | null;
  org_unit_name: string | null;
  courses: number;
  refreshed_at: string;
}

export interface AreaReviewPolicy {
  definition_review?: ReviewMode;
  self_approval_allowed?: boolean;
  manual_awards_require_second_approval?: boolean;
}

export interface UnreviewedBadge {
  id: string;
  title: string;
  version_no: number;
  area: string | null;
  author: string | null;
  approved_at: string;
  reason: string | null;
  review_now: ReviewMode;
}

export interface AdminIssuer {
  id: string;
  name: string;
  slug: string;
  level: "university" | "faculty" | "department" | "programme";
  org_unit_id: string | null;
  org_unit_name: string | null;
  url: string | null;
  email: string | null;
  description: string | null;
  did: string | null;
  status: "draft" | "active" | "suspended";
  authority_basis: string | null;
  authorised_at: string | null;
  may_issue: boolean;
  active_key: {
    id: string;
    activated_at: string | null;
    is_dev: boolean;
  } | null;
  delegations: {
    id: string;
    scope_type: "org_unit" | "course";
    scope_id: string;
    scope_name: string | null;
  }[];
}

export interface AdminCourse {
  id: string;
  title: string;
  course_code: string | null;
  status: string;
  org_unit_id: string | null;
  org_unit_name: string | null;
  badge_teams?: boolean;
}

export interface StaffRole {
  id: string;
  user_id: string;
  user_name: string | null;
  role: string;
  scope_type: string;
  scope_id: string;
  scope_name: string | null;
  source: string;
  expires_at: string | null;
}

export interface Person {
  id: string;
  display_name: string | null;
}

export interface BadgeTemplate {
  id: string;
  name: string;
  description: string | null;
  org_unit_id: string | null;
  org_unit_name: string | null;
  status: "active" | "archived";
  defaults: Json;
}

export interface CredentialRecord {
  credential_id: string;
  definition_id: string;
  course_id: string | null;
  issued_at: string | null;
  badge_title: string;
  version_no: number;
  course_title: string | null;
  course_code: string | null;
  issuer_name: string;
  learner_name: string | null;
  award_kind: string;
  status: CredentialState;
  revoked_at: string | null;
  revocation_reason: string | null;
}

export interface SetupStep {
  key: "canvas" | "address" | "area" | "issuer" | "authorised" | "delegated";
  title: string;
  done: boolean;
  detail: string;
  /** Administration page where the step is done; null for steps the service operator does. */
  to: string | null;
  operator: boolean;
}

export interface SetupChecklist {
  steps: SetupStep[];
  done: number;
  total: number;
  complete: boolean;
  next: SetupStep["key"] | null;
}

export interface ReportSummary {
  issued: number;
  revoked: number;
  active: number;
  pending_awards: { awaiting_confirmation: number; awaiting_issuance: number };
  failed_issuance: { credentials_not_issued: number; failed_jobs: number };
  by_course: {
    course_id: string | null;
    course_title: string;
    issued: number;
    revoked: number;
  }[];
  by_badge: {
    definition_id: string;
    badge_title: string;
    course_title: string | null;
    issued: number;
    revoked: number;
  }[];
  by_month: { month: string; issued: number }[];
}

export interface AuditItem {
  id: string;
  at: string;
  category: string;
  action: string;
  actor_kind: string;
  actor_user_id: string | null;
  actor_name: string | null;
  resource_type: string;
  resource_id: string | null;
  request_id: string | null;
  data: Json;
}

export interface RevocationRequestRow {
  id: string;
  credential_id: string;
  badge_title: string | null;
  course_title: string | null;
  learner_name: string | null;
  requested_by: string | null;
  reason: string;
  status: string;
  requested_at: string;
  can_decide: boolean;
}

export interface Reconciliation {
  awards_not_issued: {
    decision_id: string;
    badge_title: string;
    learner_name: string | null;
    decided_at: string;
    kind: string;
    credential_status: string | null;
    attempts: number;
    last_error: string | null;
    problem: "never_started" | "signing_failed" | "stuck_before_signing";
  }[];
  failed_jobs: {
    id: number;
    task: string;
    attempts: number;
    scheduled_at: string | null;
    subject_type: string | null;
    subject_id: string | null;
  }[];
  status_lists_overdue: {
    id: string;
    issuer_id: string;
    published_at: string | null;
    next_publish_due: string | null;
  }[];
}

export const REVOCATION_REASONS: Record<string, string> = {
  issued_in_error: "Issued in error",
  academic_misconduct: "Academic misconduct",
  requirements_not_met: "Requirements not actually met",
  learner_request: "The student asked for it",
  other: "Other",
};

/** What each role is called on the screen: the one list. Typed by the server's list of roles,
 * so a role the server adds cannot be left without a name here. */
export const ROLE_LABELS: Record<Role, string> = {
  inst_admin: "Institution administrator",
  dept_admin: "Department administrator",
  issuer_manager: "Issuer manager",
  reviewer: "Badge reviewer",
  lecturer: "Course staff",
  course_admin: "Course administrator",
  student: "Student",
};

/** The name of a role, including "admin", which the course list uses for an administrator who
 * has no role of their own in a course. */
export function roleLabel(role: string): string {
  if (role === "admin") return "Administrator";
  return (ROLE_LABELS as Record<string, string>)[role] ?? role;
}

/** DELETE that expects 204 No Content. */
export async function apiDelete(
  path: string,
  token: string | null,
): Promise<void> {
  const headers = new Headers({ accept: "application/json" });
  const bearer = currentToken(token);
  if (bearer) headers.set("authorization", `Bearer ${bearer}`);
  const res = await fetch(path, { method: "DELETE", headers });
  if (!res.ok) {
    let problem: Problem = {
      status: res.status,
      code: "HTTP_ERROR",
      title: res.statusText,
    };
    try {
      problem = await res.json();
    } catch {
      /* not JSON */
    }
    throw new ApiError(problem);
  }
}

/** One entry of a list award: what happened (or would happen) for that student ID or email. */
export interface BulkRow {
  identifier: string;
  status:
    | "will_award"
    | "awarded"
    | "awaiting_confirmation"
    | "already_awarded"
    | "pending_confirmation"
    | "not_found"
    | "duplicate"
    | "failed";
  user_id: string | null;
  learner_name: string | null;
  decision_id: string | null;
  message: string | null;
}

export interface BulkAwardResult {
  committed: boolean;
  /** Each award waits for a second member of staff to confirm it. */
  second_approval?: boolean;
  counts: Partial<Record<BulkRow["status"], number>>;
  rows: BulkRow[];
}
