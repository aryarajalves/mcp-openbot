export interface AdminUser {
  id: number;
  email: string;
  role: string;
}

export interface BusinessManager {
  id: number;
  name: string;
  token_masked: string;
  allowed_account_ids: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface BmSelection {
  mode: "all" | "single";
  selected_bm_id: number | null;
}

export interface BmPayload {
  name: string;
  access_token?: string;
  allowed_account_ids: string;
  is_active: boolean;
}

export interface FetchBmsParams {
  page?: number;
  limit?: number;
  search?: string;
  is_active?: boolean;
}

export interface PaginatedBmsResponse {
  items: BusinessManager[];
  total: number;
  page: number;
  limit: number;
  total_pages: number;
  selection: BmSelection;
  selected_bm?: BusinessManager | null;
}

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(path, { ...options, headers });
  const data = (await response.json().catch(() => ({}))) as {
    error?: string;
  } & T;

  if (!response.ok) {
    throw new Error(data.error || `Erro HTTP ${response.status}`);
  }
  return data;
}

export async function login(
  email: string,
  password: string,
): Promise<{ token: string; user: AdminUser }> {
  return apiRequest("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function fetchMe(token: string): Promise<{ user: AdminUser }> {
  return apiRequest("/api/auth/me", { method: "GET" }, token);
}

export async function fetchBms(
  token: string,
  params: FetchBmsParams = {},
): Promise<PaginatedBmsResponse> {
  const query = new URLSearchParams();
  if (params.page !== undefined) {
    query.set("page", String(params.page));
  }
  if (params.limit !== undefined) {
    query.set("limit", String(params.limit));
  }
  if (params.search !== undefined && params.search.trim()) {
    query.set("search", params.search.trim());
  }
  if (params.is_active !== undefined) {
    query.set("is_active", String(params.is_active));
  }
  const qs = query.toString();
  const path = qs ? `/api/bms?${qs}` : "/api/bms";
  return apiRequest(path, { method: "GET" }, token);
}

export async function createBm(
  token: string,
  payload: BmPayload,
): Promise<{ item: BusinessManager }> {
  return apiRequest(
    "/api/bms",
    { method: "POST", body: JSON.stringify(payload) },
    token,
  );
}

export async function updateBm(
  token: string,
  bmId: number,
  payload: Partial<BmPayload>,
): Promise<{ item: BusinessManager }> {
  return apiRequest(
    `/api/bms/${bmId}`,
    { method: "PUT", body: JSON.stringify(payload) },
    token,
  );
}

export async function deleteBm(
  token: string,
  bmId: number,
): Promise<{ deleted: boolean; selection: BmSelection }> {
  return apiRequest(`/api/bms/${bmId}`, { method: "DELETE" }, token);
}

export async function updateBmSelection(
  token: string,
  selection: BmSelection,
): Promise<{ selection: BmSelection; selected_bm?: BusinessManager | null }> {
  return apiRequest(
    "/api/settings/bm-selection",
    { method: "PUT", body: JSON.stringify(selection) },
    token,
  );
}
