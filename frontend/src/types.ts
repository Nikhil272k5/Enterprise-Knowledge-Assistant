export interface User {
  id: string;
  email: string;
  full_name: string;
  organization_id: string;
  organization_name: string;
  roles: string[];
  groups: string[];
  is_admin: boolean;
}

export interface Tokens {
  access_token: string;
  refresh_token: string;
  expires_in: number;
}

export interface Citation {
  citation_id: string;
  document_id: string;
  document_title: string;
  page_number: number | null;
  section_title: string | null;
  chunk_id: string;
  quote: string;
  relevance_score: number;
}

export interface RetrievedChunk {
  chunk_id: string;
  document_title: string;
  page_number: number | null;
  section_title: string | null;
  vector_score: number | null;
  keyword_score: number | null;
  rrf_score: number;
  rerank_score: number | null;
  final_score: number;
  excerpt: string;
  authorization_reason: string;
}

export interface RetrievalSummary {
  candidate_count: number;
  authorized_candidate_count: number;
  returned_chunk_count: number;
  vector_search_used: boolean;
  keyword_search_used: boolean;
  reranker_used: boolean;
  reranker: string;
  cache_hit: boolean;
}

export interface Performance {
  total_latency_ms: number;
  retrieval_latency_ms: number;
  rerank_latency_ms: number;
  llm_latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  estimated_cost_usd: number;
}

export interface AnswerResponse {
  answer: string;
  refused: boolean;
  refusal_reason: string | null;
  citations: Citation[];
  retrieved: RetrievedChunk[];
  confidence: number;
  retrieval_summary: RetrievalSummary;
  performance: Performance;
  session_id: string | null;
  message_id: string | null;
  request_id: string | null;
  model: string | null;
  degraded: boolean;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  answer_metadata: Partial<AnswerResponse> | null;
  feedback: number | null;
  created_at: string;
}

export interface SessionSummary {
  id: string;
  title: string;
  created_at: string;
}

export interface DocumentItem {
  id: string;
  title: string;
  original_filename: string;
  file_type: string;
  status: "pending" | "processing" | "ready" | "failed";
  status_detail: string | null;
  visibility: "restricted" | "public";
  group_ids: string[];
  group_names: string[];
  created_at: string;
  chunk_count: number | null;
}

export interface Group {
  id: string;
  name: string;
  description: string;
}

export interface OrgUser {
  id: string;
  email: string;
  full_name: string;
  roles: string[];
  groups: string[];
  group_ids: string[];
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  users: OrgUser[];
}

export interface AuditLog {
  id: string;
  user_id: string | null;
  event_type: string;
  query_text: string | null;
  document_ids: string[];
  chunk_ids: string[];
  access_groups_used: string[];
  decision: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface Percentiles {
  p50?: number;
  p95?: number;
  p99?: number;
  avg?: number;
}

export interface MetricsOverview {
  total_questions: number;
  refusal_rate: number;
  error_rate: number;
  cache_hit_rate: number;
  cost_per_query_usd: number;
  total_cost_usd: number;
  latency_ms: Percentiles;
  retrieval_latency_ms: Percentiles;
  llm_latency_ms: Percentiles;
  evaluation: { overall_score?: number; mode?: string } | null;
  alerts: { name: string; value: number; threshold: number; firing: boolean }[];
  available_filters: { models: string[]; prompt_versions: string[]; retrieval_config_versions: string[] };
}

export interface EvalRun {
  id: string;
  git_sha: string | null;
  config: Record<string, unknown>;
  metrics: Record<string, unknown> & {
    overall_score?: number;
    mode?: string;
    record_count?: number;
    security?: { checks: Record<string, boolean>; pass_rate: number };
  };
  started_at: string;
  finished_at: string | null;
  status: string;
}

export type StreamEvent =
  | { event: "retrieval_started"; data: { message: string } }
  | { event: "sources_ready"; data: { sources: Citation[] } }
  | { event: "token"; data: { text: string } }
  | { event: "completed"; data: AnswerResponse }
  | { event: "error"; data: { message: string } };