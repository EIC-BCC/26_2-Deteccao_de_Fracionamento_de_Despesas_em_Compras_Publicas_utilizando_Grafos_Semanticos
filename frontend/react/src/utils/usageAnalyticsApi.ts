import { getAuthHeaders } from "./auth";

const API_BASE_URL = process.env.REACT_APP_API_BASE_URL || "http://localhost:8000";

export type UsageFilters = {
  startDate: string;
  endDate: string;
  userId?: number;
  feature?: string;
  status?: "success" | "error";
};

export type UsageSummary = {
  total_events: number;
  active_users: number;
  successful_logins: number;
  average_duration_ms: number | null;
  error_events: number;
};

export type UsageOverview = {
  period: { start: string; end: string };
  summary: UsageSummary;
  daily: Array<{ day: string; events: number; active_users: number; successful_logins: number }>;
  by_feature: Array<{
    feature_code: string;
    events: number;
    active_users: number;
    average_duration_ms: number | null;
    errors: number;
  }>;
  by_user: Array<{
    user_id: number | null;
    username: string;
    events: number;
    last_activity_at: string;
    features_used: number;
  }>;
};

export type UsageEvent = {
  id: number;
  occurred_at: string;
  request_id: string;
  user_id: number | null;
  username: string;
  feature_code: string;
  action_code: string;
  source: string;
  route_template: string;
  http_method: string;
  response_status: number;
  duration_ms: number;
};

function query(filters: UsageFilters) {
  const params = new URLSearchParams({
    start_date: filters.startDate,
    end_date: filters.endDate,
  });
  if (filters.userId) params.set("user_id", String(filters.userId));
  if (filters.feature) params.set("feature", filters.feature);
  if (filters.status) params.set("status", filters.status);
  return params.toString();
}

async function readJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {
    credentials: "include",
    headers: { ...getAuthHeaders() },
  });
  if (!response.ok) throw new Error("Não foi possível carregar as métricas de uso.");
  return response.json();
}

export const fetchUsageOverview = (filters: UsageFilters) =>
  readJson<UsageOverview>(`${API_BASE_URL}/admin/usage/overview?${query(filters)}`);

export const fetchUsageEvents = (filters: UsageFilters, limit = 50, offset = 0) =>
  readJson<{ total: number; limit: number; offset: number; items: UsageEvent[] }>(
    `${API_BASE_URL}/admin/usage/events?${query(filters)}&limit=${limit}&offset=${offset}`
  );

export const fetchUsageCatalog = () =>
  readJson<{ features: string[] }>(`${API_BASE_URL}/admin/usage/catalog`);

export const trackClientUsage = async (event: string): Promise<void> => {
  await fetch(`${API_BASE_URL}/api/client-events`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders(true) },
    body: JSON.stringify({ event }),
  });
};
