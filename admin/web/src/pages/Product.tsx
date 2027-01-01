import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Product as ProductData, type ProductFunnel } from "@/lib/api";
import { Card, Hint, Skeleton } from "@/components/ui/primitives";
import { Button } from "@/components/ui/button";

const periods = [7, 30, 90];

const funnel: { key: keyof ProductFunnel; label: string; hint: string }[] = [
  { key: "new", label: "Пришли", hint: "Новые пользователи за период." },
  {
    key: "own_sub",
    label: "Подписались сами",
    hint: "Хотя бы один подкаст, кроме приветственного (на него бот подписывает всех).",
  },
  { key: "got_episode", label: "Получили выпуск", hint: "По запросу, при подписке на подкаст или автоматически." },
  { key: "asked_summary", label: "Просили пересказ", hint: "Кнопкой или автопересказом." },
  { key: "paid", label: "Заплатили", hint: "Хотя бы одна оплата, без ваших тестовых." },
  { key: "blocked", label: "Заблокировали бота", hint: "Остановили или удалили чат." },
];

function pct(part: number, whole: number) {
  return whole ? Math.round((part / whole) * 100) : 0;
}

function CohortMetrics({ cohort }: { cohort: ProductData["paid_first_days"] }) {
  if (!cohort.matured) return <Hint>За это время новых пользователей не было.</Hint>;
  const rows: [string, number, number][] = [
    ["Все новички", cohort.paid, cohort.matured],
    ["Со своим подкастом", cohort.own_sub_paid, cohort.own_sub],
  ];
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {rows.map(([label, paid, total]) => (
        <Metric
          key={label}
          label={label}
          value={total ? `${((paid / total) * 100).toLocaleString("ru", { maximumFractionDigits: 2 })}%` : "—"}
          hint={`${paid} из ${total}`}
        />
      ))}
    </div>
  );
}

function usd(value: number) {
  return `$${value < 1 && value > 0 ? value.toFixed(3) : value.toFixed(2)}`;
}

function DeliveryOffer({ stats }: { stats: ProductData["delivery_offer"] }) {
  const conversion = stats.matured
    ? ((100 * stats.matured_paid) / stats.matured).toLocaleString("ru", { maximumFractionDigits: 2 }) + "%"
    : "—";
  return (
    <Card className="min-w-0">
      <h2 className="mb-1 font-semibold">Автодоставка под выпуском</h2>
      <Hint className="mb-4">
        Уникальные чаты за выбранный период. Учитываем оплату Бронзы в Stars по кнопке за 7 дней
        после доставки выпуска. Пополнения и продления исключены.
      </Hint>
      <div className="grid gap-4 sm:grid-cols-4">
        <Metric label="Получили кнопку" value={stats.shown} />
        <Metric label="Нажали" value={stats.tapped} />
        <Metric label="Получили счёт" value={stats.invoiced} />
        <Metric label="Включили Бронзу" value={stats.activated} />
        <Metric label="Конверсия за 7 дней" value={conversion}
          hint={`${stats.matured_paid} из ${stats.matured} чатов с полной неделей наблюдения`} />
        <Metric label="Подписки" value={stats.subscriptions} hint="С автопродлением" />
        <Metric label="Разовые оплаты" value={stats.one_time} />
        <Metric label="Выручка" value={usd(stats.revenue_usd)} hint={`Исключено возвратов — ${stats.refunds}`} />
      </div>
    </Card>
  );
}

const SURVEY_GROUPS: Record<string, string> = {
  limit: "Упираются в лимит",
  ended: "Relay кончился, пользовались",
  idle: "Relay кончился, не пользовались",
  old: "Старые аккаунты (пилот)",
  asleep: "Спящие, последний круг",
};

const SURVEY_ANSWERS: Record<string, string> = {
  price: "Дорого",
  pay: "Неудобно платить",
  free: "Хватает бесплатного",
  need: "Бот не очень нужен",
  own: "Напишу сам",
  how: "Не разобрался",
  find: "Не нашёл свои подкасты",
  app: "Другое приложение",
  tg: "Не нужны подкасты в Telegram",
  forgot: "Просто забыл",
  missing: "Чего-то не хватало",
};

type SurveyData = ProductData["survey"];

// The warmest group first: the API sorts by name.
const SURVEY_ORDER = ["limit", "ended", "idle", "old"];

function surveyGroups(groups: SurveyData["groups"]) {
  const rank = (g: string) => (SURVEY_ORDER.includes(g) ? SURVEY_ORDER.indexOf(g) : SURVEY_ORDER.length);
  return [...groups].sort((a, b) => rank(a.group) - rank(b.group));
}

function SurveyGroup({ group, answers }: { group: SurveyData["groups"][number]; answers: SurveyData["answers"] }) {
  const top = Math.max(1, ...answers.map((a) => a.count));
  const sorted = [...answers].sort((a, b) => b.count - a.count);
  return (
    <div className="min-w-0 rounded-lg border border-line bg-ink p-4">
      <div className="min-h-8 text-xs leading-4 font-medium uppercase tracking-wide text-zinc-500">
        {SURVEY_GROUPS[group.group] ?? group.group}
      </div>
      <div className="mt-2 flex items-baseline gap-2">
        <span className={`text-2xl font-bold tabular-nums ${group.answered ? "text-brand" : "text-zinc-600"}`}>
          {group.answered}
        </span>
        <span className="text-sm text-zinc-500 tabular-nums">из {group.sent}</span>
        <span className="ml-auto text-sm text-zinc-400 tabular-nums">{pct(group.answered, group.sent)}%</span>
      </div>
      <dl className="mt-2 grid grid-cols-3 gap-2 text-xs">
        {[
          ["неделю", group.rewarded],
          ["блок", group.blocked],
          ["платили", group.paid],
        ].map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-zinc-500">{label}</dt>
            <dd className={`tabular-nums ${value ? "text-zinc-200" : "text-zinc-600"}`}>{value}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-4 border-t border-line pt-3">
        {sorted.length === 0 ? (
          <p className="text-sm text-zinc-600">Ответов нет</p>
        ) : (
          <ul className="grid gap-2 text-sm">
            {sorted.map((a) => (
              <li key={a.answer} className="min-w-0">
                <div className="flex justify-between gap-3">
                  <span className="min-w-0 truncate text-zinc-200">{SURVEY_ANSWERS[a.answer] ?? a.answer}</span>
                  <span className="tabular-nums text-zinc-100">{a.count}</span>
                </div>
                <div className="mt-1 h-1 rounded-full bg-line">
                  <div className="h-1 rounded-full bg-brand/70" style={{ width: `${(a.count / top) * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function Metric({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="min-w-0 space-y-1">
      <div className="text-xs font-medium uppercase tracking-wide text-zinc-500">{label}</div>
      <div className="text-2xl font-bold text-brand">{value}</div>
      {hint ? <Hint>{hint}</Hint> : null}
    </div>
  );
}

export default function Product() {
  const [days, setDays] = useState(30);
  const { data, isLoading } = useQuery({
    queryKey: ["product", days],
    queryFn: () => api.product(days),
  });

  return (
    <div className="min-w-0 space-y-6">
      <div className="flex min-w-0 flex-wrap items-end justify-between gap-3">
        <div className="max-w-xl min-w-0 space-y-1">
          <h1 className="text-2xl font-bold">Продукт</h1>
          <Hint>
            Что делают новички, кто на каком тарифе, как пользуются пересказами
            и вопросами. Деньги по людям – в "Экономике", нажатия и переходы из
            дайджеста – в Amplitude.
            {data?.ledger_since
              ? ` Доставки и вопросы считаются с ${data.ledger_since.slice(0, 10)}.`
              : ""}
          </Hint>
        </div>
        <div className="flex gap-2">
          {periods.map((p) => (
            <Button
              key={p}
              variant={p === days ? "default" : "outline"}
              size="sm"
              onClick={() => setDays(p)}
            >
              {p} дн.
            </Button>
          ))}
        </div>
      </div>

      {isLoading || !data ? (
        <div className="space-y-4">
          <Skeleton className="h-64 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      ) : (
        <>
          <Card className="min-w-0">
            <h2 className="mb-1 font-semibold">Новички за {data.days} дн.</h2>
            <Hint className="mb-4">Каждая строка – доля от пришедших за период.</Hint>
            <div className="space-y-3">
              {funnel.map((step) => {
                const value = data.newcomers[step.key];
                const share = pct(value, data.newcomers.new);
                return (
                  <div key={step.key} className="min-w-0">
                    <div className="flex min-w-0 items-baseline justify-between gap-3 text-sm">
                      <span className="min-w-0 truncate" title={step.hint}>
                        {step.label}
                      </span>
                      <span className="shrink-0 font-medium">
                        {value}
                        {step.key === "new" ? "" : ` · ${share}%`}
                      </span>
                    </div>
                    <div className="mt-1 h-2 w-full overflow-hidden rounded bg-white/5">
                      <div
                        className={`h-full rounded ${step.key === "blocked" ? "bg-red-400/70" : "bg-brand"}`}
                        style={{ width: `${step.key === "new" ? 100 : share}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          <Card className="min-w-0">
            <h2 className="mb-1 font-semibold">
              Оплата без пакетов за первые {data.matured_plan_payments.days} дн.
            </h2>
            <Hint className="mb-4">
              Личные чаты, зарегистрированные от {data.matured_plan_payments.days} до{" "}
              {data.matured_plan_payments.days + data.days} дней назад. У всех прошло полных{" "}
              {data.matured_plan_payments.days} дней. Учитываем пополнения баланса, даже если тариф ещё не активирован.
            </Hint>
            <CohortMetrics cohort={data.matured_plan_payments} />
            {data.paid_first_days.matured > 0 && (
              <>
                <h3 className="mb-1 mt-5 font-semibold">Все покупки за первые {data.paid_first_days.days} дн.</h3>
                <Hint className="mb-4">
                  Включая пакеты. Из пришедших за последние {data.days} дней учтены только те, у кого
                  прошло {data.paid_first_days.days} дней.
                </Hint>
                <CohortMetrics cohort={data.paid_first_days} />
              </>
            )}
          </Card>

          <Card className="min-w-0">
            <h2 className="mb-1 font-semibold">Опрос: почему не платят</h2>
            <Hint className="mb-4">
              Один раз каждому до 21.11: без плана и упираются в лимит, или Relay кончился 2+ дня назад.
              Первый ответ дарит неделю Relay. Каждый ответ и текст ещё приходят в Telegram с тегом #survey.
              Старые аккаунты: пилот по 300 в час, каждый десятый – контроль без сообщения
              ({data.survey.holdout}), возврат сравнивается с ним в Amplitude.
            </Hint>
            {data.survey.groups.length === 0 ? (
              <Hint>Опрос ещё никому не ушёл.</Hint>
            ) : (
              <div className="grid gap-6">
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  {surveyGroups(data.survey.groups).map((g) => (
                    <SurveyGroup
                      key={g.group}
                      group={g}
                      answers={data.survey.answers.filter((a) => a.group === g.group)}
                    />
                  ))}
                </div>
                {data.survey.texts.length > 0 && (
                  <div className="grid gap-3">
                    <h3 className="text-sm font-semibold">Что написали</h3>
                    <div className="gap-3 lg:columns-2">
                      {data.survey.texts.map((t, i) => (
                        <figure key={i} className="mb-3 min-w-0 break-inside-avoid rounded-lg border border-line bg-ink p-3">
                          <figcaption className="mb-2 flex flex-wrap gap-x-2 text-xs text-zinc-500">
                            <span className="text-zinc-300">{SURVEY_ANSWERS[t.answer] ?? t.answer}</span>
                            <span>{SURVEY_GROUPS[t.group] ?? t.group}</span>
                            <span className="uppercase">{t.lang ?? "?"}</span>
                          </figcaption>
                          <blockquote className="text-sm leading-6 break-words whitespace-pre-wrap text-zinc-100">
                            {t.text}
                          </blockquote>
                        </figure>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </Card>

          <div className="grid min-w-0 gap-4 lg:grid-cols-2">
            <Card className="min-w-0">
              <h2 className="mb-4 font-semibold">Тарифы сейчас</h2>
              <div className="grid gap-4 sm:grid-cols-4">
                <Metric label="Платные" value={data.plans.paid} hint="Тариф действует, была оплата помимо пакетов." />
                <Metric
                  label="Пробные"
                  value={data.plans.trial}
                  hint="Тариф идёт, за него никто не платил."
                />
                <Metric
                  label="Пробные кончаются"
                  value={data.plans.trial_ending}
                  hint="В ближайшие 3 дня, и баланса на продление нет."
                />
                <Metric
                  label="За каналы"
                  value={data.plans.granted}
                  hint="Бесплатная Бронза за подписку на каналы, без ИИ."
                />
              </div>
            </Card>
            <Card className="min-w-0">
              <h2 className="mb-4 font-semibold">Оплаты за {data.days} дн.</h2>
              <div className="grid gap-4 sm:grid-cols-4">
                <Metric label="Оплат" value={data.payments.payments} />
                <Metric label="Людей" value={data.payments.payers} />
                <Metric label="Впервые" value={data.payments.first_time} />
                <Metric label="Выручка" value={usd(data.payments.revenue_usd)} />
              </div>
            </Card>
            <DeliveryOffer stats={data.delivery_offer} />
            <Card className="min-w-0">
              <h2 className="mb-4 font-semibold">Пересказы и вопросы</h2>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <Metric
                  label="Пересказы"
                  value={data.ai.summary_taps + data.ai.summary_auto}
                  hint={`Кнопкой ${data.ai.summary_taps}, авто ${data.ai.summary_auto}; готово ${data.ai.summary_done}, не вышло ${data.ai.summary_failed}. Людей: ${data.ai.summary_chats}.`}
                />
                <Metric
                  label="Вопросы"
                  value={data.ai.questions}
                  hint={`Людей: ${data.ai.question_chats}.`}
                />
                <Metric
                  label="Расшифровки"
                  value={data.ai.transcripts}
                  hint={`Файлов отправлено; распознано заново ${data.ai.transcripts_made}. Людей: ${data.ai.transcript_chats}.`}
                />
                <Metric
                  label="Автопересказ"
                  value={data.ai.auto_on}
                  hint={`Включили сейчас. Расход ИИ за период: ${usd(data.ai.ai_usd)}.`}
                />
              </div>
            </Card>
            <Card className="min-w-0">
              <h2 className="mb-4 font-semibold">Выпуски и дайджест</h2>
              <div className="grid gap-4 sm:grid-cols-3">
                <Metric
                  label="Получали выпуски"
                  value={data.activity.listeners}
                  hint={`Людей за период. Авто: ${data.activity.automatic} доставок.`}
                />
                <Metric
                  label="Выдачи выпусков"
                  value={data.activity.clicks}
                  hint={`Получили ${data.activity.clickers} чатов. Включая первый выпуск при подписке, без автодоставки новых выпусков.`}
                />
                <Metric
                  label="Дайджест"
                  value={data.digest.last_week}
                  hint={`Подтверждённые отправки за 7 дней с начала учёта. Выключили ${data.digest.muted} чел.`}
                />
              </div>
            </Card>
          </div>

          <Card className="min-w-0">
            <h2 className="mb-1 font-semibold">Новички по неделям</h2>
            <Hint className="mb-4">Неделя – с понедельника, по дате прихода. Что с ними стало к сегодняшнему дню.</Hint>
            {data.weeks.length === 0 ? (
              <Hint>Новичков за период нет.</Hint>
            ) : (
              <div className="min-w-0 overflow-x-auto">
                <table className="w-full min-w-[560px] text-sm">
                  <thead className="text-left text-xs uppercase tracking-wide text-zinc-500">
                    <tr>
                      <th className="py-2 pr-3">Неделя</th>
                      {funnel.map((step) => (
                        <th key={step.key} className="py-2 pr-3 text-right">
                          {step.label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.weeks.map((week) => (
                      <tr key={week.week} className="border-t border-line">
                        <td className="py-2 pr-3 whitespace-nowrap">{week.week}</td>
                        {funnel.map((step) => (
                          <td key={step.key} className="py-2 pr-3 text-right">
                            {week[step.key]}
                            {step.key === "new" || !week.new ? "" : (
                              <span className="text-zinc-500"> {pct(week[step.key], week.new)}%</span>
                            )}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
