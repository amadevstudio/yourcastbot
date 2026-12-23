export type AdminUser = { id: number; mail: string };

export type Stats = {
  total: number;
  with_subs: number;
  with_subs_notify: number;
  with_bot_sub: number;
  receive_episodes: number;
  digest_reminder: number;
  blocked: number;
  by_lang: { lang: string; count: number }[];
  updater_channel_id: number;
  max_channel_id: number;
  circle_status: string;
};

export type Sub = { name: string; notify: boolean };

export type BotUser = {
  id: number;
  telegramId: number | string;
  lang: string | null;
  deleted: boolean;
  channels_count: number;
  tariff_id: number | null;
  balance: number | null;
  time_left: number | null;
  time_left_days: number | null;
  notify_count: number | null;
  receives_episodes: boolean;
  created_at: string | null;
  subs: Sub[];
};

export type UsersPage = {
  users: BotUser[];
  page: number;
  per_page: number;
  total: number;
  pages: number;
};

export type Tariff = {
  id: number;
  level: number;
  price: number;
  notify_count: number;
  compression: number;
  channel_control: number;
};

export type PlanChannel = { id: number; title: string; url: string; ref?: string };

export type ChannelPlan = {
  enabled: boolean;
  channels: PlanChannel[];
  grace_hours: number;
  grants: { running: number; started: number; ended: number };
};

export type PlanFeatures = Record<string, boolean | number | null>;

export type PlanProfiles = {
  features: Record<string, string>;
  defaults: Record<string, PlanFeatures>;
  edits: Record<string, PlanFeatures>;
  profiles: Record<string, PlanFeatures>;
  cache_seconds: number;
};

export type PlanColumn = {
  name: string;
  kind: "none" | "trial" | "paid" | "grant";
  level: number | null;
  tariff: Tariff | null;
  delivery_of: number | null;
  price_usd: number;
  net_usd: number;
  cap_usd: number | null;
  cap_discount_usd: number | null;
  terms: { hours: number; paid_hours: number; questions: number; studio_minutes: number };
  worst_made_usd: number | null;
  worst_reckoned_usd: number | null;
  cap_bites_made: boolean;
  cap_bites_reckoned: boolean;
  margin_usd: number;
};

export type MadeRate = { usd: number | null; n: number };

export type PlanTable = {
  columns: PlanColumn[];
  tariffs: Tariff[];
  features: Record<string, string>;
  defaults: Record<string, PlanFeatures>;
  edits: Record<string, PlanFeatures>;
  profiles: Record<string, PlanFeatures>;
  rates: {
    meaning: Record<string, string>;
    defaults: Record<string, number>;
    edits: Record<string, number>;
    values: Record<string, number>;
    made: Record<string, MadeRate>;
  };
  payout_share: number;
  budget_share: number;
  unlimited: string[]; // features where empty is no limit; elsewhere it is 0
  discount_percent: number;
  paid_model: boolean;
  cache_seconds: number;
};

export type MailResolution = {
  token: string;
  decision: "sent" | "failed" | "retry";
};

export type MailJob = {
  languages?: string[];
  button?: { url: string; texts: Record<string, string> } | null;
  private_only?: boolean;
  silent?: boolean;
  id: number;
  status: string;
  message: string;
  parse_mode: string;
  attachment_type: string;
  to_creator_only: boolean;
  recipients_text: string;
  language: string | null;
  total: number;
  sent: number;
  failed: number;
  skipped: number;
  cursor_index: number;
  remaining: number;
  can_resume: boolean;
  uncertain_delivery: { token: string; tgid: string; started_at: string; cursor_index: number } | null;
  recent_errors: { tgid: string; error: string | null; reason_code?: string | null; created_at: string }[];
  last_error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  progress: number;
  created_by: string | null;
};

export type EconomicsRow = {
  rec: number;
  circle: number;
  ai: number;
  mb: number;
  ai_usd: number;
  revenue_usd: number;
  fixed_usd: number;
  margin_usd: number;
};

export type AiRate = { usd: number | null; n: number };

export type AiPlan = {
  key: string;
  level: number | null;
  price_usd: number;
  net_usd: number;
  cap_usd: number | null;
  hours: number;
  questions_per_day: number;
  paid_hours: number;
  worst_whisper_usd: number | null;
  worst_paid_usd: number | null;
  chats: number;
  ai_chats: number;
  hours_used: number;
  max_hours: number;
  ai_usd: number;
};

export type Economics = {
  days: number;
  server_usd_month: number;
  payout_share: Record<string, number>;
  load_mb_per_unit: number;
  totals: EconomicsRow & { users: number };
  segments: (EconomicsRow & { segment: string; users: number })[];
  users: (EconomicsRow & { tg: number; segment: string; level: number })[];
  ai: {
    rates: Record<"whisper" | "speakers" | "summary" | "question", AiRate>;
    paid_model: string | null;
    plans: AiPlan[];
  };
};

export type ProductFunnel = {
  new: number;
  own_sub: number;
  got_episode: number;
  asked_summary: number;
  paid: number;
  blocked: number;
};

type PaymentCohort = { days: number; matured: number; paid: number; own_sub: number; own_sub_paid: number };

export type Product = {
  days: number;
  newcomers: ProductFunnel;
  weeks: (ProductFunnel & { week: string })[];
  plans: { paid: number; trial: number; trial_ending: number; granted: number };
  payments: { payments: number; payers: number; first_time: number; revenue_usd: number };
  paid_first_days: PaymentCohort;
  matured_plan_payments: PaymentCohort;
  delivery_offer: {
    shown: number;
    matured: number;
    tapped: number;
    invoiced: number;
    activated: number;
    matured_paid: number;
    subscriptions: number;
    one_time: number;
    refunds: number;
    revenue_usd: number;
  };
  survey: {
    holdout: number;
    groups: { group: string; sent: number; answered: number; rewarded: number; blocked: number; paid: number }[];
    answers: { group: string; answer: string; count: number }[];
    texts: { group: string; answer: string; lang: string | null; text: string }[];
  };
  ai: {
    summary_taps: number;
    summary_auto: number;
    summary_done: number;
    summary_failed: number;
    summary_chats: number;
    questions: number;
    question_chats: number;
    auto_on: number;
    transcripts: number;
    transcript_chats: number;
    transcripts_made: number;
    ai_usd: number;
  };
  activity: { clickers: number; clicks: number; automatic: number; listeners: number };
  digest: { last_week: number; muted: number };
  ledger_since: string | null;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, { credentials: "include", ...init, headers });
  if (res.status === 401 && !path.endsWith("/login")) {
    throw Object.assign(new Error("auth required"), { status: 401 });
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      /* ignore */
    }
    throw Object.assign(new Error(detail), { status: res.status });
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  me: () => request<AdminUser>("/api/me"),
  login: (mail: string, password: string) =>
    request<AdminUser>("/api/login", {
      method: "POST",
      body: JSON.stringify({ mail, password }),
    }),
  logout: () => request<{ ok: boolean }>("/api/logout", { method: "POST" }),
  stats: () => request<Stats>("/api/stats"),
  users: (page: number, tgid?: string) => {
    const q = new URLSearchParams({ page: String(page) });
    if (tgid) q.set("tgid", tgid);
    return request<UsersPage>(`/api/users?${q.toString()}`);
  },
  economics: (days: number) => request<Economics>(`/api/economics?days=${days}`),
  product: (days: number) => request<Product>(`/api/product?days=${days}`),
  tariffs: () => request<{ tariffs: Tariff[] }>("/api/tariffs"),
  saveTariff: (row: Tariff) =>
    request<Tariff>("/api/tariffs", {
      method: "POST",
      body: JSON.stringify(row),
    }),
  planProfiles: () => request<PlanProfiles>("/api/plan/profiles"),
  savePlanProfile: (body: { name: string; features: PlanFeatures }) =>
    request<PlanProfiles>("/api/plan/profiles", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  planTable: () => request<PlanTable>("/api/plan/table"),
  saveRates: (rates: Record<string, number>) =>
    request<PlanTable>("/api/plan/rates", {
      method: "POST",
      body: JSON.stringify({ rates }),
    }),
  channelPlan: () => request<ChannelPlan>("/api/plan/channels"),
  saveChannelPlan: (body: { enabled: boolean; channels: string[] }) =>
    request<ChannelPlan>("/api/plan/channels", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  mailJobs: () => request<{ jobs: MailJob[] }>("/api/mail"),
  mailJob: (id: number) => request<MailJob>(`/api/mail/${id}`),
  cancelMail: (id: number) =>
    request<MailJob>(`/api/mail/${id}/cancel`, { method: "POST" }),
  resumeMail: (id: number) =>
    request<MailJob>(`/api/mail/${id}/resume`, { method: "POST" }),
  resolveMail: (id: number, body: MailResolution) =>
    request<MailJob>(`/api/mail/${id}/resolve`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  sendMail: (form: FormData) =>
    request<MailJob>("/api/mail", { method: "POST", body: form }),
};
