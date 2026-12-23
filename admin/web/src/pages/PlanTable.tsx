import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { api, PlanColumn, PlanFeatures, PlanTable, Tariff } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, Hint, Input, Skeleton } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

const PROFILE_NAMES: Record<string, string> = {
  none: "Без тарифа",
  trial: "Пробный",
  "level:1": "Bronze",
  "level:2": "Silver",
  "level:3": "Relay",
  "grant:channels": "Bronze за каналы",
};

const PROFILE_HINTS: Record<string, string> = {
  none: "Тариф не идёт",
  trial: "Тариф идёт, никто не платил: 14 дней, 2 дня вернувшемуся, дни за друга, неделя за опрос",
  "grant:channels": "Пока подписан на каналы из списка ниже",
};

const FEATURE_NAMES: Record<string, string> = {
  ai: "ИИ вообще",
  ai_hours: "ИИ: часов аудио за 30 дней",
  ai_paid_hours: "Из них платной моделью (голоса)",
  ai_questions_day: "Вопросов за 24 ч",
  ai_questions_month: "Вопросов за 30 дней",
  ai_budget: "Потолок расходов на ИИ",
  studio_minutes: "Подкасты Studio, минут за 30 дней",
  clicks: "Выпусков по клику (пусто, ∞: без лимита)",
  clicks_hours: "…за окно, часов",
  web_downloads: "Скачано в приложении одновременно (пусто, ∞: без лимита)",
};

/** Empty is no limit (features.py NULLABLE); elsewhere it is 0. */
const UNLIMITED = ["clicks", "web_downloads"];

const RATE_NAMES: Record<string, { label: string; made?: string }> = {
  ai_transcribe_usd_hour: { label: "Whisper, $ за час аудио", made: "whisper" },
  ai_paid_transcribe_usd_hour: { label: "Платная модель, $ за час аудио", made: "speakers" },
  ai_call_usd: { label: "Вызов модели (пересказ, вопрос), $", made: "question" },
  studio_tts_usd_minute: { label: "Голоса Studio, $ за минуту" },
};

function usd(value: number | null | undefined) {
  if (value === null || value === undefined) return "–";
  return value < 0 ? `−$${(-value).toFixed(2)}` : `$${value.toFixed(2)}`;
}

type Drafts = {
  tariffs: Record<number, Tariff>;
  profiles: Record<string, PlanFeatures>;
  rates: Record<string, number>;
};

function initial(data: PlanTable): Drafts {
  return {
    tariffs: Object.fromEntries(data.tariffs.map((t) => [t.id, { ...t }])),
    profiles: Object.fromEntries(Object.entries(data.profiles).map(([k, v]) => [k, { ...v }])),
    rates: { ...data.rates.values },
  };
}

function NumberCell({
  value,
  onChange,
  edited,
  dirty,
  placeholder,
  step,
  min = 0,
}: {
  value: number | null;
  onChange: (value: number | null) => void;
  edited?: boolean;
  dirty?: boolean;
  placeholder?: string;
  step?: string;
  min?: number;
}) {
  return (
    <Input
      type="number"
      min={min}
      step={step}
      className={cn("h-8 w-24", edited && "border-amber-500", dirty && "ring-2 ring-brand")}
      value={value === null ? "" : String(value)}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
    />
  );
}

function CheckCell({ checked, onChange, dirty }: { checked: boolean; onChange: (v: boolean) => void; dirty?: boolean }) {
  return (
    <input
      type="checkbox"
      className={cn("h-4 w-4", dirty && "outline outline-2 outline-brand")}
      checked={checked}
      onChange={(e) => onChange(e.target.checked)}
    />
  );
}

type Row = { section: string } | { label: string; hint?: string; cell: (col: PlanColumn) => ReactNode };

function Editor({ data }: { data: PlanTable }) {
  const queryClient = useQueryClient();
  const [drafts, setDrafts] = useState<Drafts>(() => initial(data));
  const saved = initial(data);

  const changedTariffs = data.tariffs.filter(
    (t) => JSON.stringify(drafts.tariffs[t.id]) !== JSON.stringify(saved.tariffs[t.id]),
  );
  const changedProfiles = Object.keys(data.profiles).filter(
    (name) => JSON.stringify(drafts.profiles[name]) !== JSON.stringify(saved.profiles[name]),
  );
  const ratesChanged = JSON.stringify(drafts.rates) !== JSON.stringify(saved.rates);
  const dirty = changedTariffs.length > 0 || changedProfiles.length > 0 || ratesChanged;

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["planTable"] });
    queryClient.invalidateQueries({ queryKey: ["tariffs"] });
  };
  const save = useMutation({
    mutationFn: async () => {
      for (const row of changedTariffs) await api.saveTariff(drafts.tariffs[row.id]);
      for (const name of changedProfiles) await api.savePlanProfile({ name, features: drafts.profiles[name] });
      if (ratesChanged) await api.saveRates(drafts.rates);
    },
    onSettled: refresh,
  });
  const reset = useMutation({
    mutationFn: async (what: string) => {
      if (what === "rates") await api.saveRates({});
      else await api.savePlanProfile({ name: what, features: {} });
    },
    onSettled: refresh,
  });

  const setTariff = (id: number, key: keyof Tariff, value: number) =>
    setDrafts((d) => ({ ...d, tariffs: { ...d.tariffs, [id]: { ...d.tariffs[id], [key]: value } } }));
  const setFeature = (name: string, key: string, value: boolean | number | null) =>
    setDrafts((d) => ({ ...d, profiles: { ...d.profiles, [name]: { ...d.profiles[name], [key]: value } } }));

  const tariffById = (id: number | null) => (id === null ? undefined : drafts.tariffs[id]);

  // a delivery value: editable on a plan paid for, its source's elsewhere
  const delivery = (col: PlanColumn, key: "notify_count" | "compression" | "channel_control") => {
    if (col.kind === "none") return <span className="text-zinc-500">{key === "notify_count" ? "дайджест раз в неделю" : "нет"}</span>;
    if (col.kind === "trial") return <span className="text-zinc-500">как у идущего тарифа (обычно Relay)</span>;
    if (col.kind === "grant") {
      const source = tariffById(col.delivery_of);
      if (!source) return "–";
      const value = source[key];
      return (
        <span className="text-zinc-500">
          как Bronze: {key === "notify_count" ? (value === -1 ? "без лимита" : value) : value ? "да" : "нет"}
        </span>
      );
    }
    const t = col.tariff && drafts.tariffs[col.tariff.id];
    if (!t || !col.tariff) return "–";
    const id = col.tariff.id;
    const changed = t[key] !== saved.tariffs[id][key];
    if (key === "notify_count") {
      return (
        <div>
          <NumberCell min={-1} value={t.notify_count} dirty={changed} onChange={(v) => setTariff(id, key, v ?? 0)} />
          {t.notify_count === -1 ? <div className="text-[11px] text-zinc-500">без лимита</div> : null}
        </div>
      );
    }
    return <CheckCell checked={Boolean(t[key])} dirty={changed} onChange={(v) => setTariff(id, key, v ? 1 : 0)} />;
  };

  const feature = (col: PlanColumn, key: string) => {
    const value = drafts.profiles[col.name]?.[key];
    const def = data.defaults[col.name]?.[key];
    const edited = data.edits[col.name] !== undefined && key in data.edits[col.name];
    const changed = value !== saved.profiles[col.name]?.[key];
    const title = `По умолчанию (config.py): ${def === null ? "без лимита" : String(def)}`;
    if (typeof def === "boolean") {
      return (
        <span title={title} className={cn(edited && "rounded border border-amber-500 p-0.5")}>
          <CheckCell checked={Boolean(value)} dirty={changed} onChange={(v) => setFeature(col.name, key, v)} />
        </span>
      );
    }
    return (
      <span title={title}>
        <NumberCell
          value={value === null || value === undefined ? null : Number(value)}
          edited={edited}
          dirty={changed}
          step={key === "ai_hours" || key === "ai_paid_hours" ? "0.5" : "1"}
          placeholder={UNLIMITED.includes(key) ? "∞" : undefined}
          onChange={(v) => setFeature(col.name, key, v === null && !UNLIMITED.includes(key) ? 0 : v)}
        />
      </span>
    );
  };

  const worst = (value: number | null, col: PlanColumn, bites: boolean) => {
    if (value === null) return <span className="text-zinc-500" title="Таких запросов ещё не было: цена неизвестна">–</span>;
    if (bites) {
      return (
        <span className="text-amber-400" title="Больше потолка: потолок остановит ИИ раньше">
          {usd(value)} → {usd(col.cap_usd)}
        </span>
      );
    }
    const loss = col.net_usd > 0 && value > col.net_usd;
    return <span className={loss ? "font-medium text-red-400" : undefined}>{usd(value)}</span>;
  };

  const discount = data.discount_percent;
  const rows: Row[] = [
    { section: "Деньги" },
    {
      label: "Цена, центы",
      hint: "В базе в центах: 500 = $5. Меняет цену для новых счетов.",
      cell: (col) => {
        if (col.kind !== "paid" || !col.tariff) return <span className="text-zinc-500">0</span>;
        const id = col.tariff.id;
        const t = drafts.tariffs[id];
        return (
          <div>
            <NumberCell value={t.price} dirty={t.price !== saved.tariffs[id].price} onChange={(v) => setTariff(id, "price", v ?? 0)} />
            <div className="text-[11px] text-zinc-500">= ${(t.price / 100).toFixed(2)}</div>
          </div>
        );
      },
    },
    {
      label: `Чистыми (× ${data.payout_share})`,
      hint: "Сколько приносит цена после вывода Stars",
      cell: (col) => (col.net_usd ? usd(col.net_usd) : "–"),
    },
    {
      label: `Потолок ИИ (× ${data.budget_share})`,
      hint: "quota.budget: за 30 дней ИИ чата не тратит больше. Считается по фактическим списаниям. Перед каждым запросом его оценка должна влезть в остаток.",
      cell: (col) => (col.cap_usd === null ? <span className="text-zinc-500">нет</span> : usd(col.cap_usd)),
    },
    {
      label: `…если месяц оплачен со скидкой ${discount}%`,
      hint: "Скидка возврата и комиссия партнёра уменьшают то, что принесла оплата, и потолок вместе с ней",
      cell: (col) => (col.cap_discount_usd === null ? "–" : usd(col.cap_discount_usd)),
    },
    { section: "Доставка (таблица tariffs)" },
    { label: "Автодоставка выпусков", hint: "notify_count: −1 без лимита", cell: (col) => delivery(col, "notify_count") },
    { label: "Сжатие аудио", hint: "compression", cell: (col) => delivery(col, "compression") },
    { label: "Публикация в каналы", hint: "channel_control", cell: (col) => delivery(col, "channel_control") },
    { label: FEATURE_NAMES.clicks, hint: data.features.clicks, cell: (col) => feature(col, "clicks") },
    { label: FEATURE_NAMES.clicks_hours, hint: data.features.clicks_hours, cell: (col) => feature(col, "clicks_hours") },
    { label: FEATURE_NAMES.web_downloads, hint: data.features.web_downloads, cell: (col) => feature(col, "web_downloads") },
    { section: "ИИ (профиль тарифа)" },
    ...["ai", "ai_hours", "ai_paid_hours", "ai_questions_day", "ai_questions_month", "studio_minutes", "ai_budget"].map(
      (key): Row => ({ label: FEATURE_NAMES[key] || key, hint: data.features[key], cell: (col) => feature(col, key) }),
    ),
    { section: "Худший месяц ИИ (по сохранённому)" },
    {
      label: "Вопросов за 30 дней с учётом обоих лимитов",
      cell: (col) => col.terms.questions,
    },
    {
      label: "По фактическим ценам",
      hint: "Каждый час новое аудио, пересказ на каждый час, все вопросы, все минуты Studio, по ценам того, что уже сделано",
      cell: (col) => worst(col.worst_made_usd, col, col.cap_bites_made),
    },
    {
      label: "По оценкам (с запасом)",
      hint: "То же по оценкам ниже: платная модель по цене самой дорогой запасной, каждый вызов по верхней оценке",
      cell: (col) => worst(col.worst_reckoned_usd, col, col.cap_bites_reckoned),
    },
    {
      label: "Остаётся нам в худший месяц",
      hint: "Чистыми минус худший месяц по оценкам, срезанный потолком. Пробный и бесплатные: минус их расход.",
      cell: (col) => (
        <span className={col.margin_usd < 0 ? "text-red-400" : "text-tg"}>{usd(col.margin_usd)}</span>
      ),
    },
  ];

  return (
    <div className="space-y-4">
      <Card className="max-w-full space-y-4 overflow-x-auto">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="text-lg font-semibold">Все тарифы в одной таблице</div>
            <Hint>
              Цена и доставка пишутся в sqlite сразу, права тарифа и оценки цен доходят до бота за {data.cache_seconds} с.
              Жёлтая рамка: значение отличается от config.py (подсказка над полем). Синяя: правка не сохранена.
              Нижние строки пересчитываются после сохранения.
            </Hint>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {dirty ? <span className="text-xs text-amber-400">есть несохранённые правки</span> : null}
            <Button size="sm" variant="ghost" disabled={!dirty || save.isPending} onClick={() => setDrafts(initial(data))}>
              Отменить
            </Button>
            <Button size="sm" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? "…" : "Сохранить всё"}
            </Button>
          </div>
        </div>
        {save.isError ? <div className="text-xs text-red-400 wrap-anywhere">{save.error.message}</div> : null}
        {reset.isError ? <div className="text-xs text-red-400 wrap-anywhere">{reset.error.message}</div> : null}
        <table className="w-full min-w-[1100px] text-sm">
          <thead className="text-left">
            <tr>
              <th className="px-3 py-3"></th>
              {data.columns.map((col) => (
                <th key={col.name} className="px-2 py-3 align-top" title={PROFILE_HINTS[col.name]}>
                  <div className="font-semibold">{PROFILE_NAMES[col.name] || col.name}</div>
                  <div className="text-[11px] font-normal text-zinc-500">
                    {col.kind === "paid" ? "оплачен" : PROFILE_HINTS[col.name] ? "" : col.kind}
                  </div>
                  {data.edits[col.name] ? (
                    <button
                      className="text-[11px] font-normal text-amber-400 underline"
                      disabled={reset.isPending}
                      onClick={() => {
                        if (window.confirm(`Вернуть права "${PROFILE_NAMES[col.name] || col.name}" к config.py?`)) reset.mutate(col.name);
                      }}
                    >
                      сбросить к config
                    </button>
                  ) : null}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) =>
              "section" in row ? (
                <tr key={`s${i}`} className="border-t border-line">
                  <td colSpan={data.columns.length + 1} className="px-3 pb-1 pt-4 text-xs font-semibold uppercase tracking-wide text-zinc-500">
                    {row.section}
                  </td>
                </tr>
              ) : (
                <tr key={`r${i}`} className="border-t border-line/50">
                  <td className="px-3 py-1.5 align-middle" title={row.hint}>
                    {row.label}
                  </td>
                  {data.columns.map((col) => (
                    <td key={col.name} className="px-2 py-1.5 align-middle">
                      {row.cell(col)}
                    </td>
                  ))}
                </tr>
              ),
            )}
          </tbody>
        </table>
      </Card>

      <Card className="max-w-full space-y-3 overflow-x-auto">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="text-lg font-semibold">Оценки цен ИИ</div>
            <Hint>
              По ним бот решает, влезает ли запрос в потолок, а голоса Studio записывает в расходы. Держите их не ниже
              фактических: оценка ниже факта пропускает запросы сверх потолка. Сохраняются кнопкой над таблицей.
            </Hint>
          </div>
          {Object.keys(data.rates.edits).length ? (
            <Button
              size="sm"
              variant="ghost"
              disabled={reset.isPending}
              onClick={() => {
                if (window.confirm("Вернуть оценки цен к config.py?")) reset.mutate("rates");
              }}
            >
              Сбросить к config
            </Button>
          ) : null}
        </div>
        <table className="w-full min-w-[640px] text-sm">
          <thead className="text-left text-zinc-500">
            <tr>
              <th className="px-3 py-2"></th>
              <th className="px-3 py-2">Оценка</th>
              <th className="px-3 py-2">config.py</th>
              <th className="px-3 py-2">Факт (среднее по сделанному)</th>
            </tr>
          </thead>
          <tbody>
            {Object.keys(data.rates.meaning).map((key) => {
              const made = RATE_NAMES[key]?.made ? data.rates.made[RATE_NAMES[key].made as string] : undefined;
              const low = made?.usd != null && drafts.rates[key] < made.usd;
              return (
                <tr key={key} className="border-t border-line/50">
                  <td className="px-3 py-1.5" title={data.rates.meaning[key]}>
                    {RATE_NAMES[key]?.label || key}
                  </td>
                  <td className="px-3 py-1.5">
                    <NumberCell
                      step="0.001"
                      value={drafts.rates[key]}
                      edited={key in data.rates.edits}
                      dirty={drafts.rates[key] !== saved.rates[key]}
                      onChange={(v) => setDrafts((d) => ({ ...d, rates: { ...d.rates, [key]: v ?? 0 } }))}
                    />
                  </td>
                  <td className="px-3 py-1.5 text-zinc-500">{data.rates.defaults[key]}</td>
                  <td className={cn("px-3 py-1.5", low && "text-red-400")}>
                    {made === undefined
                      ? "в базе не хранится"
                      : made.usd === null
                        ? "ещё не было"
                        : `$${made.usd.toFixed(4)} (n=${made.n})${low ? ": оценка ниже факта" : ""}`}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

export default function PlanTableCard() {
  const { data, isLoading } = useQuery({ queryKey: ["planTable"], queryFn: api.planTable });
  if (isLoading || !data) {
    return (
      <Card>
        <Skeleton className="h-96 w-full" />
      </Card>
    );
  }
  return <Editor key={JSON.stringify([data.tariffs, data.profiles, data.rates.values])} data={data} />;
}
