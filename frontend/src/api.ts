export type Role = "engineer" | "director" | "admin";
export type RequestedOfferType = "auto" | "commercial" | "technical";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: Role;
}

export interface OperationalProfileOption {
  code: string;
  name: string;
  description: string;
  applicable_resource_categories: string[];
}

export interface EngineerOperationalProfile {
  configured: boolean;
  profile_code: string | null;
  skills: Array<{ code: string; name: string; is_custom: boolean }>;
  options: OperationalProfileOption[];
  skill_options: Array<{ code: string; name: string; suggested_profiles: string[] }>;
}

export type OfferStatus =
  | "draft"
  | "submitted"
  | "changes_requested"
  | "rejected"
  | "approved";

export interface OfferSummary {
  id: number;
  title: string;
  status: OfferStatus;
  offer_type: "commercial" | "technical";
  confidence: string | null;
  engineer_id: number;
  engineer_name: string;
  client: string | null;
  last_director_id: number | null;
  archived_at: string | null;
  updated_at: string;
}

export interface OfferFilters {
  status?: OfferStatus | "";
  engineer_id?: number;
  director_id?: number;
  date_from?: string;
  date_to?: string;
  client?: string;
}

export interface Revision {
  id: number;
  revision_number: number;
  origin: "generated" | "engineer_edit" | "requested_change";
  content: string;
  quality: Record<string, unknown>;
  modification_percent: number | null;
  created_at: string;
}

export interface Review {
  id: number;
  document_id: number | null;
  decision: "approve" | "reject" | "request_changes";
  comment: string | null;
  director_name: string;
  created_at: string;
}

export type ScanStatus = "not_required" | "pending" | "clean" | "infected" | "failed";
export type ConversionStatus = "pending" | "ready" | "failed";

export interface ReviewAnnotation {
  id: number;
  selected_text: string | null;
  comment: string;
  director_name: string;
  created_at: string;
}

export interface OfferDocument {
  id: number;
  version_number: number;
  parent_id: number | null;
  source: "generated" | "engineer_upload";
  offer_type: "commercial" | "technical";
  original_name: string;
  docx_sha256: string;
  docx_size_bytes: number;
  pdf_sha256: string | null;
  pdf_size_bytes: number | null;
  scan_status: ScanStatus;
  conversion_status: ConversionStatus;
  processing_error: string | null;
  candidate_structure: Record<string, unknown>;
  confirmed_structure: Record<string, unknown>;
  confirmed_at: string | null;
  submitted_at: string | null;
  approved_at: string | null;
  reviewed_docx_available: boolean;
  annotations: ReviewAnnotation[];
  created_at: string;
}

export interface OfferDetail extends OfferSummary {
  demand_text: string;
  source_file_name: string | null;
  current_content: string;
  current_structure: Record<string, unknown>;
  current_quality: { compliance_rate?: number; warnings?: string[] };
  revisions: Revision[];
  reviews: Review[];
  documents: OfferDocument[];
}

export interface KnowledgeDocument {
  id: number;
  legacy_document_id: string;
  document_type: string;
  source_file_name: string;
  client: string | null;
  category: string | null;
  review_status: "candidate" | "confirmed" | "rejected";
  reviewed_at: string | null;
  imported_at: string;
}

export interface AdminStatistics {
  generated: number;
  submitted: number;
  approved: number;
  rejected: number;
  changes_requested: number;
  average_quality: number | null;
  average_modification_percent: number | null;
}

export interface AdminUser extends User {
  is_active: boolean;
  created_at: string;
}

export interface TechnicalMetrics {
  run_count: number;
  instrumented_run_count: number;
  requirement_coverage_rate: number | null;
  schema_valid_output_rate: number | null;
  compliance_pass_rate: number | null;
  p95_end_to_end_latency_ms: number | null;
  successful_completion_rate: number | null;
  retry_rate: number | null;
  average_input_tokens_per_document: number | null;
  average_output_tokens_per_document: number | null;
  output_tokens_per_second: number | null;
  average_best_retrieval_similarity: number | null;
  retrieval_coverage_rate: number | null;
  average_selected_retrieval_similarity: number | null;
}

export interface BenchmarkResult {
  started_at: string;
  finished_at: string;
  duration_ms: number;
  document_count: number;
  completed_document_count: number;
  error_count: number;
  errors: string[];
  text_model: string;
  vision_model: string;
  embedding_model: string;
  prompt_version: string;
  retrieval_precision_at_3: number | null;
  retrieval_recall_at_3: number | null;
  retrieval_f1_at_3: number | null;
  requirement_coverage_rate: number | null;
  schema_valid_output_rate: number | null;
  compliance_pass_rate: number | null;
  p95_end_to_end_latency_ms: number | null;
  successful_completion_rate: number | null;
  retry_rate: number | null;
  average_input_tokens_per_document: number | null;
  average_output_tokens_per_document: number | null;
  output_tokens_per_second: number | null;
  average_best_retrieval_similarity: number | null;
  retrieval_coverage_rate: number | null;
  average_selected_retrieval_similarity: number | null;
}

export type IncidentStatus = "open" | "in_progress" | "resolved";

export interface Incident {
  id: number;
  offer_id: number | null;
  generation_run_id: number | null;
  reported_by_id: number;
  reporter_name: string;
  assigned_admin_id: number | null;
  assigned_admin_name: string | null;
  description: string;
  status: IncidentStatus;
  admin_notes: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface GenerationRun {
  id: number;
  demand_id: number;
  offer_id: number | null;
  status: string;
  text_model: string | null;
  vision_model: string | null;
  embedding_model: string | null;
  prompt_version: string | null;
  duration_ms: number | null;
  extraction_quality: Record<string, unknown> | null;
  result_summary: Record<string, unknown> | null;
  error_message: string | null;
  started_at: string;
  finished_at: string | null;
}

export type TicketStatus =
  | "draft"
  | "ready"
  | "assigned"
  | "in_progress"
  | "blocked"
  | "in_review"
  | "completed"
  | "closed"
  | "cancelled";
export type AssignmentMode = "manual" | "least_workload" | "skills_availability";

export interface Ticket {
  id: number;
  offer_id: number;
  parent_id: number | null;
  work_type: string | null;
  required_profile: string | null;
  required_skills: string[];
  title: string;
  description: string;
  estimated_person_days: number;
  planned_start_at: string | null;
  due_at: string | null;
  priority: number;
  status: TicketStatus;
  assignment_mode: AssignmentMode;
  assignee_id: number | null;
  assignee_name: string | null;
  progress_percent: number;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TicketCandidate {
  user_id: number;
  full_name: string;
  workload: number;
  capacity: number;
  remaining_capacity: number;
  skill_score: number;
}

interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  user: User;
}

const API_URL = import.meta.env.VITE_API_URL ?? "/api/v1";

async function parseResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as {
      detail?: string | Array<{ loc?: Array<string | number>; msg?: string }>;
      message?: string;
    } | null;
    const detail = body?.detail;
    const validationMessage = Array.isArray(detail)
      ? detail
          .map((item) => {
            const field = item.loc
              ?.filter((part) => part !== "body")
              .join(" > ");
            return [field, item.msg].filter(Boolean).join(" : ");
          })
          .filter(Boolean)
          .join(". ")
      : detail;
    throw new Error(
      validationMessage ||
        body?.message ||
        "Le serveur n'a pas pu traiter la demande.",
    );
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

function tokenHeader(): Record<string, string> {
  const token = sessionStorage.getItem("offer-workflow-token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { ...tokenHeader(), ...init.headers },
  });
  return parseResponse<T>(response);
}

export async function login(
  email: string,
  password: string,
): Promise<LoginResponse> {
  const response = await fetch(`${API_URL}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  return parseResponse<LoginResponse>(response);
}

export async function signup(
  email: string,
  fullName: string,
  password: string,
): Promise<LoginResponse> {
  const response = await fetch(`${API_URL}/auth/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, full_name: fullName, password }),
  });
  return parseResponse<LoginResponse>(response);
}

export async function getCurrentUser(token: string): Promise<User> {
  const response = await fetch(`${API_URL}/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  return parseResponse<User>(response);
}

export function getOperationalProfile(): Promise<EngineerOperationalProfile> {
  return apiRequest<EngineerOperationalProfile>("/auth/operational-profile");
}

export function updateOperationalProfile(profileCode: string, skills: string[]): Promise<EngineerOperationalProfile> {
  return apiRequest<EngineerOperationalProfile>("/auth/operational-profile", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ profile_code: profileCode, skills }),
  });
}

function queryString(values: object): string {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value !== undefined && value !== "") params.set(key, String(value));
  });
  const query = params.toString();
  return query ? `?${query}` : "";
}

export function listOffers(
  filters: OfferFilters = {},
): Promise<OfferSummary[]> {
  return apiRequest<OfferSummary[]>(`/offers${queryString(filters)}`);
}

export function getOffer(id: number): Promise<OfferDetail> {
  return apiRequest<OfferDetail>(`/offers/${id}`);
}

export async function generateOffer(
  demandText: string,
  offerType: RequestedOfferType,
): Promise<{
  status: string;
  message: string | null;
  offer: OfferDetail | null;
}> {
  return apiRequest("/offers/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      demand_text: demandText,
      offer_type: offerType,
    }),
  });
}

export function generateOfferFromPdf(
  file: File,
  offerType: RequestedOfferType,
): Promise<{
  status: string;
  message: string | null;
  offer: OfferDetail | null;
}> {
  const form = new FormData();
  form.append("file", file);
  form.append("offer_type", offerType);
  return apiRequest("/offers/generate-pdf", { method: "POST", body: form });
}

export function reviseOffer(
  id: number,
  instruction: string,
): Promise<OfferDetail> {
  return apiRequest<OfferDetail>(`/offers/${id}/revise`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ instruction }),
  });
}

export function submitOffer(id: number): Promise<OfferDetail> {
  return apiRequest<OfferDetail>(`/offers/${id}/submit`, { method: "POST" });
}

export function uploadOfferDocument(id: number, file: File): Promise<OfferDocument> {
  const form = new FormData();
  form.append("file", file);
  return apiRequest<OfferDocument>(`/offers/${id}/documents`, { method: "POST", body: form });
}

export function confirmOfferDocument(
  id: number,
  documentId: number,
  values: Record<string, string>,
): Promise<OfferDocument> {
  return apiRequest<OfferDocument>(`/offers/${id}/documents/${documentId}/confirmation`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values }),
  });
}

export function submitOfferDocument(id: number, documentId: number): Promise<OfferDocument> {
  return apiRequest<OfferDocument>(`/offers/${id}/documents/${documentId}/submit`, { method: "POST" });
}

export function retryDocumentConversion(id: number, documentId: number): Promise<OfferDocument> {
  return apiRequest<OfferDocument>(`/offers/${id}/documents/${documentId}/conversion/retry`, {
    method: "POST",
  });
}

export function addReviewAnnotation(
  id: number,
  documentId: number,
  selectedText: string,
  comment: string,
): Promise<ReviewAnnotation> {
  return apiRequest<ReviewAnnotation>(`/offers/${id}/documents/${documentId}/annotations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ selected_text: selectedText || null, comment }),
  });
}

export async function getDocumentPdfBlob(id: number, documentId: number): Promise<Blob> {
  return fetchDocumentBlob(id, documentId, "pdf");
}

export async function getOfferPdfBlob(id: number): Promise<Blob> {
  const response = await fetch(`${API_URL}/offers/${id}/export/pdf`, {
    headers: tokenHeader(),
  });
  if (!response.ok) {
    await parseResponse<never>(response);
    throw new Error("Aperçu PDF indisponible");
  }
  return response.blob();
}

export async function downloadOfferDocumentPdf(id: number, document: OfferDocument): Promise<void> {
  const blob = await getDocumentPdfBlob(id, document.id);
  const url = URL.createObjectURL(blob);
  const anchor = window.document.createElement("a");
  anchor.href = url;
  anchor.download = `offre-${id}-v${document.version_number}.pdf`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export async function downloadOfferDocument(
  id: number,
  document: OfferDocument,
  reviewed = false,
): Promise<void> {
  const blob = await fetchDocumentBlob(id, document.id, `docx${reviewed ? "?reviewed=true" : ""}`);
  const url = URL.createObjectURL(blob);
  const anchor = window.document.createElement("a");
  anchor.href = url;
  anchor.download = `offre-${id}-v${document.version_number}${reviewed ? "-commentaires" : ""}.docx`;
  anchor.click();
  URL.revokeObjectURL(url);
}

async function fetchDocumentBlob(id: number, documentId: number, suffix: string): Promise<Blob> {
  const response = await fetch(`${API_URL}/offers/${id}/documents/${documentId}/${suffix}`, {
    headers: tokenHeader(),
  });
  if (!response.ok) {
    await parseResponse<never>(response);
    throw new Error("Document indisponible");
  }
  return response.blob();
}

export async function downloadOfferPdf(id: number): Promise<void> {
  return downloadOfferFile(id, "pdf");
}

export async function downloadOfferWord(id: number): Promise<void> {
  return downloadOfferFile(id, "word");
}

async function downloadOfferFile(
  id: number,
  format: "pdf" | "word",
): Promise<void> {
  const response = await fetch(`${API_URL}/offers/${id}/export/${format}`, {
    headers: tokenHeader(),
  });
  if (!response.ok) {
    await parseResponse<never>(response);
    return;
  }
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `offre-${id}.${format === "pdf" ? "pdf" : "docx"}`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export async function deleteOffer(id: number): Promise<void> {
  await apiRequest<void>(`/offers/${id}`, { method: "DELETE" });
}

export async function archiveOffer(id: number): Promise<void> {
  await apiRequest<void>(`/offers/${id}/archive`, { method: "POST" });
}

export function reportIncident(
  id: number,
  description: string,
  generationRunId?: number | null,
): Promise<Incident> {
  return apiRequest<Incident>(`/offers/${id}/incidents`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      description,
      generation_run_id: generationRunId ?? null,
    }),
  });
}

export function reviewOffer(
  id: number,
  decision: "approve" | "reject" | "request_changes",
  comment: string,
): Promise<OfferDetail> {
  return apiRequest<OfferDetail>(`/offers/${id}/reviews`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, comment: comment || null }),
  });
}

export function listKnowledge(): Promise<KnowledgeDocument[]> {
  return apiRequest<KnowledgeDocument[]>("/admin/knowledge");
}

export function uploadKnowledge(
  file: File,
  documentType: "demande" | "offre",
): Promise<KnowledgeDocument> {
  const form = new FormData();
  form.append("file", file);
  form.append("document_type", documentType);
  return apiRequest<KnowledgeDocument>("/admin/knowledge", {
    method: "POST",
    body: form,
  });
}

export function reviewKnowledge(
  id: number,
  status: "confirmed" | "rejected",
  feedbackNote = "",
): Promise<KnowledgeDocument> {
  return apiRequest<KnowledgeDocument>(`/admin/knowledge/${id}/review`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      status,
      reviewed_payload: null,
      feedback_note: feedbackNote || null,
    }),
  });
}

export function getAdminStatistics(
  filters: OfferFilters = {},
): Promise<AdminStatistics> {
  return apiRequest<AdminStatistics>(
    `/admin/statistics${queryString(filters)}`,
  );
}

export function listAdminUsers(): Promise<AdminUser[]> {
  return apiRequest<AdminUser[]>("/admin/users");
}

export function getAdminModelMetrics(
  filters: OfferFilters = {},
): Promise<TechnicalMetrics> {
  return apiRequest<TechnicalMetrics>(
    `/admin/model-metrics${queryString(filters)}`,
  );
}

export function getLatestAdminBenchmark(): Promise<BenchmarkResult | null> {
  return apiRequest<BenchmarkResult | null>("/admin/benchmark/latest");
}

export function runAdminBenchmark(): Promise<BenchmarkResult> {
  return apiRequest<BenchmarkResult>("/admin/benchmark/run", { method: "POST" });
}

export function listIncidents(
  filters: { status?: IncidentStatus | ""; assigned_admin_id?: number } = {},
): Promise<Incident[]> {
  return apiRequest<Incident[]>(`/admin/incidents${queryString(filters)}`);
}

export function updateIncident(
  id: number,
  changes: {
    assigned_admin_id?: number | null;
    admin_notes?: string;
    status?: IncidentStatus;
  },
): Promise<Incident> {
  return apiRequest<Incident>(`/admin/incidents/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(changes),
  });
}

export function getGenerationRun(id: number): Promise<GenerationRun> {
  return apiRequest<GenerationRun>(`/admin/generation-runs/${id}`);
}

export function listTickets(filters: { status?: TicketStatus | ""; profile?: string; overdue?: boolean } = {}): Promise<Ticket[]> {
  return apiRequest<Ticket[]>(`/tickets${queryString(filters)}`);
}

export function listTicketCandidates(id: number, mode: AssignmentMode): Promise<TicketCandidate[]> {
  return apiRequest<TicketCandidate[]>(`/tickets/${id}/candidates${queryString({ mode })}`);
}

export function assignTicket(id: number, mode: AssignmentMode, assigneeId?: number): Promise<Ticket> {
  return apiRequest<Ticket>(`/tickets/${id}/assignment`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode, assignee_id: assigneeId ?? null }),
  });
}

export function overrideTicketAssignment(id: number, mode: AssignmentMode, assigneeId: number, reason: string): Promise<Ticket> {
  return apiRequest<Ticket>(`/tickets/${id}/assignment/override`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode, assignee_id: assigneeId, reason }),
  });
}

export function changeTicketStatus(id: number, status: TicketStatus): Promise<Ticket> {
  return apiRequest<Ticket>(`/tickets/${id}/status`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
}
