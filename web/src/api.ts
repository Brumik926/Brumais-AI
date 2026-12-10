/* Klient pre Brumais AI backend (api/main.py).
   Jediné tajomstvo, ktoré frontend pozná, je pozývací token
   používateľa — uložený len lokálne v jeho prehliadači.
   Žiadny Gemini/GitHub/Telegram kľúč tu nie je a nikdy nebude. */

export const DEFAULT_BASE_URL = "http://localhost:8000";

export function getBaseUrl(): string {
  return (localStorage.getItem("brumais_base_url") || DEFAULT_BASE_URL).replace(/\/$/, "");
}

export function getToken(): string {
  return localStorage.getItem("brumais_token") || "";
}

export function setSession(baseUrl: string, token: string): void {
  localStorage.setItem("brumais_base_url", baseUrl.replace(/\/$/, ""));
  localStorage.setItem("brumais_token", token);
}

export function clearSession(): void {
  localStorage.removeItem("brumais_token");
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const response = await fetch(`${getBaseUrl()}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      "X-Brumais-Token": token,
      ...(init.headers || {}),
    },
  });
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const detail =
      (data as { detail?: string } | null)?.detail || `Chyba ${response.status}`;
    throw new ApiError(response.status, detail);
  }
  return data as T;
}

export interface StatusInfo {
  ok: boolean;
  repository: string;
  branch: string;
  user: string;
  is_owner: boolean;
  version: string;
  rate_limit_per_hour: number;
  rate_remaining: number;
}

export interface ChatMessage {
  role: string;
  content: string;
}

export interface Fact {
  id: number;
  fact: string;
}

export interface CalendarEvent {
  id: string;
  title: string;
  start: string;
  end: string;
  all_day: boolean;
  description: string;
  html_link: string;
}

export interface Invite {
  name: string;
  is_owner: boolean;
  revoked: boolean;
  last_used: string | null;
  messages: number;
}
