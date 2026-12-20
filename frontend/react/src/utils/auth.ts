const API_BASE_URL = process.env.REACT_APP_API_BASE_URL || "http://localhost:8000";

let csrfToken = "";

export type AuthUser = {
  id: number;
  username: string;
  permissions: string[];
};

export const clearSessionState = () => {
  csrfToken = "";
};

export const getAuthHeaders = (includeCsrf = false): Record<string, string> =>
  includeCsrf && csrfToken ? { "X-CSRF-Token": csrfToken } : {};

export const loginRequest = async (username: string, password: string): Promise<void> => {
  const response = await fetch(`${API_BASE_URL}/auth/login`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) {
    let detail = response.status === 429
      ? "Muitas tentativas. Tente novamente mais tarde."
      : "Credenciais inválidas.";
    try {
      const data = await response.json();
      detail = data.detail || detail;
    } catch (_) {
      // Mantém a mensagem segura quando a resposta não for JSON.
    }
    throw new Error(detail);
  }
  const data = await response.json();
  csrfToken = data.csrf_token || "";
};

export const fetchMe = async (): Promise<AuthUser> => {
  const response = await fetch(`${API_BASE_URL}/auth/me`, {
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error("Sessão inválida.");
  }
  return await response.json();
};

export const refreshCsrfToken = async (): Promise<void> => {
  const response = await fetch(`${API_BASE_URL}/auth/csrf`, {
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error("Não foi possível preparar a sessão.");
  }
  const data = await response.json();
  csrfToken = data.csrf_token || "";
};

export const logoutRequest = async (): Promise<void> => {
  const response = await fetch(`${API_BASE_URL}/auth/logout`, {
    method: "POST",
    credentials: "include",
    headers: { ...getAuthHeaders(true) },
  });
  if (!response.ok && response.status !== 401) {
    throw new Error("Não foi possível encerrar a sessão.");
  }
  clearSessionState();
};
