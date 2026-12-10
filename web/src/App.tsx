import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  apiFetch,
  clearSession,
  getBaseUrl,
  getToken,
  setSession,
  type CalendarEvent,
  type ChatMessage,
  type Fact,
  type Invite,
  type StatusInfo,
} from "./api";

type View = "chat" | "history" | "facts" | "calendar" | "github" | "settings";

const TABS: { id: View; label: string }[] = [
  { id: "chat", label: "Chat" },
  { id: "history", label: "História" },
  { id: "facts", label: "Fakty" },
  { id: "calendar", label: "Kalendár" },
  { id: "github", label: "GitHub" },
  { id: "settings", label: "Nastavenia" },
];

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function App() {
  const [loggedIn, setLoggedIn] = useState(false);
  const [status, setStatus] = useState<StatusInfo | null>(null);
  const [view, setView] = useState<View>("chat");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [loginToken, setLoginToken] = useState("");
  const [loginBaseUrl, setLoginBaseUrl] = useState(getBaseUrl());
  const [history, setHistory] = useState<ChatMessage[]>([]);
  const [facts, setFacts] = useState<Fact[]>([]);
  const [newFact, setNewFact] = useState("");
  const [github, setGithub] = useState<Record<string, unknown> | null>(null);
  const [invites, setInvites] = useState<Invite[]>([]);
  const [calEvents, setCalEvents] = useState<CalendarEvent[]>([]);
  const [calDate, setCalDate] = useState(todayIso());
  const [calTitle, setCalTitle] = useState("");
  const [calStart, setCalStart] = useState("10:00");
  const [calEnd, setCalEnd] = useState("11:00");
  const [calDesc, setCalDesc] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  async function login() {
    setError("");
    if (!loginToken.trim()) {
      setError("Zadaj pozývací kód.");
      return;
    }
    setSession(loginBaseUrl.trim() || "http://localhost:8000", loginToken.trim());
    try {
      const info = await apiFetch<StatusInfo>("/api/status");
      setStatus(info);
      setLoggedIn(true);
      setMessages([]);
    } catch (err) {
      clearSession();
      setError(err instanceof ApiError ? err.message : "Nepodarilo sa pripojiť k backendu.");
    }
  }

  function logout() {
    clearSession();
    setLoggedIn(false);
    setStatus(null);
    setMessages([]);
    setLoginToken("");
  }

  async function sendChat() {
    const text = input.trim();
    if (!text || sending) return;
    setInput("");
    setError("");
    setMessages((prev) => [...prev, { role: "Používateľ", content: text }]);
    setSending(true);
    try {
      const data = await apiFetch<{ answer: string }>("/api/chat", {
        method: "POST",
        body: JSON.stringify({ message: text }),
      });
      setMessages((prev) => [...prev, { role: "Asistent", content: data.answer }]);
      const info = await apiFetch<StatusInfo>("/api/status");
      setStatus(info);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setError("Pozývací kód prestal platiť. Prihlás sa znova.");
        logout();
      } else if (err instanceof ApiError && err.status === 429) {
        setError(err.message);
      } else {
        setError(err instanceof Error ? err.message : "Chat zlyhal.");
      }
    } finally {
      setSending(false);
    }
  }

  async function loadHistory() {
    try {
      const data = await apiFetch<{ messages: ChatMessage[] }>("/api/history?limit=20");
      setHistory(data.messages);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Históriu sa nepodarilo načítať.");
    }
  }

  async function loadFacts() {
    try {
      const data = await apiFetch<{ facts: Fact[] }>("/api/facts");
      setFacts(data.facts);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Fakty sa nepodarilo načítať.");
    }
  }

  async function loadGithub() {
    try {
      const data = await apiFetch<Record<string, unknown>>("/api/github/status");
      setGithub(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "GitHub stav sa nepodarilo načítať.");
    }
  }

  async function loadInvites() {
    try {
      const data = await apiFetch<{ invites: Invite[] }>("/api/invites");
      setInvites(data.invites);
    } catch {
      setInvites([]);
    }
  }

  async function loadCalendar(date: string) {
    try {
      const data = await apiFetch<{ date: string; events: CalendarEvent[] }>(
        `/api/calendar/events?date=${encodeURIComponent(date)}`
      );
      setCalEvents(data.events);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Kalendár sa nepodarilo načítať.");
    }
  }

  async function createCalendarEvent() {
    const title = calTitle.trim();
    if (!title) {
      setError("Zadaj názov udalosti.");
      return;
    }
    const start = `${calDate} ${calStart}`;
    const end = `${calDate} ${calEnd}`;
    if (!window.confirm(`Vytvoriť udalosť „${title}" dňa ${calDate} ${calStart}–${calEnd}?`)) {
      return;
    }
    try {
      await apiFetch("/api/calendar/events", {
        method: "POST",
        body: JSON.stringify({ title, start, end, description: calDesc.trim() }),
      });
      setCalTitle("");
      setCalDesc("");
      setError("");
      await loadCalendar(calDate);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Udalosť sa nevytvorila.");
    }
  }

  function openView(next: View) {
    setView(next);
    setError("");
    if (next === "history") void loadHistory();
    if (next === "facts") void loadFacts();
    if (next === "calendar") void loadCalendar(calDate);
    if (next === "github") void loadGithub();
    if (next === "settings") void loadInvites();
  }

  async function addFact() {
    const fact = newFact.trim();
    if (!fact) return;
    setNewFact("");
    try {
      await apiFetch("/api/remember", { method: "POST", body: JSON.stringify({ fact }) });
      await loadFacts();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Fakt sa neuložil.");
    }
  }

  async function removeFact(fact: string) {
    try {
      await apiFetch("/api/forget", { method: "POST", body: JSON.stringify({ fact }) });
      await loadFacts();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Fakt sa nevymazal.");
    }
  }

  async function revokeInvite(name: string) {
    if (!window.confirm(`Zrušiť pozvánku pre „${name}"?`)) return;
    try {
      await apiFetch(`/api/invites/${encodeURIComponent(name)}`, { method: "DELETE" });
      await loadInvites();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Pozvánku sa nepodarilo zrušiť.");
    }
  }

  // Obnova sedenia: ak je token uložený, skús sa prihlásiť automaticky.
  useEffect(() => {
    if (getToken()) {
      setLoginToken(getToken());
      setLoginBaseUrl(getBaseUrl());
      apiFetch<StatusInfo>("/api/status")
        .then((info) => {
          setStatus(info);
          setLoggedIn(true);
        })
        .catch(() => {
          clearSession();
        });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!loggedIn) {
    return (
      <div className="mx-auto flex min-h-dvh max-w-md flex-col justify-center gap-4 p-6">
        <div className="text-center">
          <img src="/icon.svg" alt="Brumais AI" className="mx-auto h-20 w-20 rounded-3xl" />
          <h1 className="mt-4 text-2xl font-bold text-sky-400">Brumais AI</h1>
          <p className="mt-1 text-sm text-slate-400">
            Osobný AI asistent. Len pre pozvaných — zadaj pozývací kód od Tomáša.
          </p>
        </div>
        <label className="text-sm text-slate-300">
          Adresa backendu
          <input
            value={loginBaseUrl}
            onChange={(e) => setLoginBaseUrl(e.target.value)}
            className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-slate-100"
            placeholder="http://localhost:8000"
          />
        </label>
        <label className="text-sm text-slate-300">
          Pozývací kód
          <input
            value={loginToken}
            onChange={(e) => setLoginToken(e.target.value)}
            type="password"
            className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-slate-100"
            placeholder="Kód, ktorý ti poslal Tomáš"
            onKeyDown={(e) => {
              if (e.key === "Enter") void login();
            }}
          />
        </label>
        {error && <p className="rounded-xl bg-red-900/40 px-3 py-2 text-sm text-red-200">{error}</p>}
        <button
          onClick={() => void login()}
          className="rounded-xl bg-sky-500 px-4 py-3 font-semibold text-slate-950"
        >
          Prihlásiť sa
        </button>
        <p className="text-center text-xs text-slate-500">
          Kód sa uloží len v tomto prehliadači. Nikomu ho neposielaj ďalej.
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto flex h-dvh max-w-2xl flex-col">
      <header className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
        <div>
          <h1 className="text-lg font-bold text-sky-400">Brumais AI</h1>
          <p className="text-xs text-slate-400">
            Prihlásený: {status?.user ?? "…"}
            {status?.is_owner ? " (majiteľ)" : ""}
            {status ? ` · zostáva ${status.rate_remaining}/${status.rate_limit_per_hour} správ za hodinu` : ""}
          </p>
        </div>
        <button onClick={logout} className="rounded-lg border border-slate-700 px-3 py-1 text-sm">
          Odhlásiť
        </button>
      </header>

      <nav className="flex gap-1 overflow-x-auto border-b border-slate-800 px-2 py-2">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => openView(tab.id)}
            className={`rounded-lg px-3 py-1.5 text-sm whitespace-nowrap ${
              view === tab.id ? "bg-sky-500 text-slate-950 font-semibold" : "bg-slate-800 text-slate-200"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      {error && (
        <p className="mx-4 mt-3 rounded-xl bg-red-900/40 px-3 py-2 text-sm text-red-200">{error}</p>
      )}

      <main className="flex-1 overflow-y-auto p-4">
        {view === "chat" && (
          <div className="flex flex-col gap-3">
            {messages.length === 0 && (
              <p className="text-sm text-slate-400">
                Ahoj! Som Brumais AI. Napíš mi správu — keď treba, pozriem sa aj na GitHub.
              </p>
            )}
            {messages.map((msg, i) => (
              <div
                key={i}
                className={`max-w-[85%] rounded-2xl px-3 py-2 text-sm whitespace-pre-wrap ${
                  msg.role === "Používateľ"
                    ? "self-end bg-sky-600 text-white"
                    : "self-start bg-slate-800 text-slate-100"
                }`}
              >
                {msg.content}
              </div>
            ))}
            {sending && <p className="text-sm text-slate-400">Brumais píše…</p>}
            <div ref={bottomRef} />
          </div>
        )}

        {view === "history" && (
          <div className="flex flex-col gap-2">
            {history.length === 0 && <p className="text-sm text-slate-400">Zatiaľ žiadna história.</p>}
            {history.map((msg, i) => (
              <div key={i} className="rounded-xl bg-slate-800 px-3 py-2 text-sm">
                <span className="font-semibold text-sky-400">{msg.role}: </span>
                <span className="whitespace-pre-wrap">{msg.content}</span>
              </div>
            ))}
          </div>
        )}

        {view === "facts" && (
          <div className="flex flex-col gap-3">
            <div className="flex gap-2">
              <input
                value={newFact}
                onChange={(e) => setNewFact(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void addFact();
                }}
                placeholder="Nový fakt, napr. Mám rád kávu"
                className="flex-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-sm"
              />
              <button onClick={() => void addFact()} className="rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950">
                Uložiť
              </button>
            </div>
            {facts.length === 0 && <p className="text-sm text-slate-400">Zatiaľ žiadne fakty.</p>}
            {facts.map((fact) => (
              <div key={fact.id} className="flex items-center justify-between gap-2 rounded-xl bg-slate-800 px-3 py-2 text-sm">
                <span>{fact.fact}</span>
                <button onClick={() => void removeFact(fact.fact)} className="text-red-300">
                  Zmazať
                </button>
              </div>
            ))}
          </div>
        )}

        {view === "calendar" && (
          <div className="flex flex-col gap-3 text-sm">
            <div className="flex items-center gap-2">
              <input
                type="date"
                value={calDate}
                onChange={(e) => {
                  setCalDate(e.target.value);
                  void loadCalendar(e.target.value);
                }}
                className="rounded-xl border border-slate-700 bg-slate-900 px-3 py-2"
              />
              <button
                onClick={() => void loadCalendar(calDate)}
                className="rounded-xl bg-slate-800 px-3 py-2"
              >
                Obnoviť
              </button>
            </div>
            {calEvents.length === 0 && (
              <p className="text-slate-400">Na tento deň žiadne udalosti.</p>
            )}
            {calEvents.map((event) => (
              <div key={event.id} className="rounded-xl bg-slate-800 px-3 py-2">
                <span className="font-semibold">{event.title}</span>
                <span className="block text-xs text-slate-400">
                  {event.all_day
                    ? "celý deň"
                    : `${event.start.slice(11, 16)}–${event.end.slice(11, 16)}`}
                  {event.description ? ` · ${event.description}` : ""}
                </span>
              </div>
            ))}
            <div className="mt-2 flex flex-col gap-2 rounded-xl border border-slate-700 p-3">
              <p className="font-semibold">Nová udalosť</p>
              <input
                value={calTitle}
                onChange={(e) => setCalTitle(e.target.value)}
                placeholder="Názov udalosti"
                className="rounded-xl border border-slate-700 bg-slate-900 px-3 py-2"
              />
              <div className="flex gap-2">
                <label className="flex-1 text-xs text-slate-400">
                  Od
                  <input
                    type="time"
                    value={calStart}
                    onChange={(e) => setCalStart(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100"
                  />
                </label>
                <label className="flex-1 text-xs text-slate-400">
                  Do
                  <input
                    type="time"
                    value={calEnd}
                    onChange={(e) => setCalEnd(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100"
                  />
                </label>
              </div>
              <input
                value={calDesc}
                onChange={(e) => setCalDesc(e.target.value)}
                placeholder="Popis (nepovinný)"
                className="rounded-xl border border-slate-700 bg-slate-900 px-3 py-2"
              />
              <button
                onClick={() => void createCalendarEvent()}
                className="rounded-xl bg-sky-500 px-4 py-2 font-semibold text-slate-950"
              >
                Vytvoriť udalosť
              </button>
              <p className="text-xs text-slate-500">
                Pred vytvorením sa ťa appka ešte raz spýta na potvrdenie.
              </p>
            </div>
          </div>
        )}

        {view === "github" && (
          <div className="flex flex-col gap-2 text-sm">
            {!github && <p className="text-slate-400">Načítavam…</p>}
            {github && (
              <>
                <p>
                  <span className="text-slate-400">Repozitár: </span>
                  {String(github.full_name ?? github.repository ?? "—")}
                </p>
                <p>
                  <span className="text-slate-400">Vetva: </span>
                  {String(github.branch ?? "—")}
                </p>
                <p>
                  <span className="text-slate-400">Posledný commit: </span>
                  {String(github.commit_sha ?? "—").slice(0, 7)} — {String(github.commit_message ?? "—")}
                </p>
                <p>
                  <span className="text-slate-400">URL: </span>
                  <a className="text-sky-400 underline" href={String(github.html_url ?? "")} target="_blank" rel="noreferrer">
                    {String(github.html_url ?? "—")}
                  </a>
                </p>
              </>
            )}
          </div>
        )}

        {view === "settings" && (
          <div className="flex flex-col gap-4 text-sm">
            <div>
              <p className="text-slate-400">Adresa backendu</p>
              <p className="font-mono text-xs break-all">{getBaseUrl()}</p>
              <p className="mt-1 text-xs text-slate-500">
                Zmeníš ju odhlásením a zadaním inej adresy na prihlasovacej obrazovke.
              </p>
            </div>
            <div>
              <p className="text-slate-400">Limit</p>
              <p>
                {status?.rate_remaining ?? "—"} / {status?.rate_limit_per_hour ?? 100} správ za hodinu.
              </p>
            </div>
            {status?.is_owner && (
              <div>
                <p className="font-semibold">Pozvánky (len majiteľ)</p>
                {invites.length === 0 && <p className="text-slate-400">Žiadne pozvánky sa nenačítali.</p>}
                {invites.map((invite) => (
                  <div key={invite.name} className="mt-2 flex items-center justify-between gap-2 rounded-xl bg-slate-800 px-3 py-2">
                    <span>
                      {invite.name}
                      {invite.is_owner ? " (majiteľ)" : ""}
                      {invite.revoked ? " — zrušená" : ""}
                      <span className="block text-xs text-slate-400">
                        správ: {invite.messages}
                        {invite.last_used ? ` · naposledy ${invite.last_used}` : ""}
                      </span>
                    </span>
                    {!invite.is_owner && !invite.revoked && (
                      <button onClick={() => void revokeInvite(invite.name)} className="text-red-300">
                        Zrušiť
                      </button>
                    )}
                  </div>
                ))}
                <p className="mt-2 text-xs text-slate-500">
                  Zrušenie platí hneď a aj po reštarte. Pozvánku pridáš tak, že token doplníš do
                  BRUMAIS_INVITE_TOKENS v config/.env na backendu a reštartuješ ho.
                </p>
              </div>
            )}
          </div>
        )}
      </main>

      {view === "chat" && (
        <div className="flex gap-2 border-t border-slate-800 p-3">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void sendChat();
            }}
            placeholder="Napíš správu…"
            className="flex-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-sm"
          />
          <button
            onClick={() => void sendChat()}
            disabled={sending}
            className="rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 disabled:opacity-50"
          >
            Poslať
          </button>
        </div>
      )}
    </div>
  );
}
