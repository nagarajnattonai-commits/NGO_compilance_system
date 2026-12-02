// What each kind of user sees in the workspace. Presentation only: the API enforces every permission.
export type Persona = "ADMIN" | "CONSULTANT" | "MANAGER" | "CONTRIBUTOR" | "VIEWER" | "CSR_PARTNER" | "STAFF";
export type AccessProfile = {
  persona: Persona;
  workspace_role: string;
  membership_role: string;
  organization_roles: Record<string, string>;
  csr_partner_organizations: string[];
  can_write: boolean;
};

const STAFF_VIEWS = ["overview", "portfolio", "csr", "compliance", "tasks", "calendar", "documents", "reports", "programmes", "assistant", "integrations"];
export const PERSONA_VIEWS: Record<Persona, string[] | "all"> = {
  ADMIN: "all",
  STAFF: STAFF_VIEWS,
  CONSULTANT: ["portfolio", "overview", "compliance", "tasks", "calendar", "documents", "reports", "programmes", "assistant"],
  MANAGER: ["overview", "compliance", "tasks", "calendar", "documents", "reports", "programmes", "assistant"],
  CONTRIBUTOR: ["overview", "compliance", "tasks", "calendar", "documents", "programmes", "assistant"],
  // Read-only users keep the sections they can read (screens hide edit actions); they lose work queues and tools.
  VIEWER: ["overview", "csr", "compliance", "calendar", "documents", "reports", "programmes"],
  CSR_PARTNER: ["csr", "documents"],
};

export function personaAllows(profile: AccessProfile | null, view: string): boolean {
  if (!profile) return true; // until the profile loads, the existing role rules apply
  const views = PERSONA_VIEWS[profile.persona];
  return views === "all" || views.includes(view);
}

export function landingView(profile: AccessProfile | null): string {
  if (profile?.persona === "CONSULTANT") return "portfolio";
  if (profile?.persona === "CSR_PARTNER") return "csr";
  return "overview";
}
