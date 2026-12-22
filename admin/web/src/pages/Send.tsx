import { FormEvent, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, MailJob, MailResolution } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { FileDrop, type AttachmentKind } from "@/components/FileDrop";
import {
  Badge,
  Card,
  Field,
  Hint,
  Input,
  Progress,
  Textarea,
} from "@/components/ui/primitives";
import { formatWhen } from "@/lib/utils";

const STATUS: Record<
  string,
  { label: string; tone: "default" | "ok" | "warn" | "mute" }
> = {
  queued: { label: "в очереди", tone: "default" },
  running: { label: "идёт отправка", tone: "default" },
  done: { label: "готово", tone: "ok" },
  failed: { label: "ошибка", tone: "warn" },
  cancelled: { label: "остановлено", tone: "mute" },
  uncertain: { label: "проверьте доставку", tone: "warn" },
  paused: { label: "на паузе", tone: "mute" },
  cancel_requested: { label: "останавливаем…", tone: "mute" },
};

/** The bot's languages (app/i18n), and Telegram's codes of each. */
const LANGUAGES = [
  ["ru", "Русский"],
  ["es", "Español"],
  ["pt-BR", "Português"],
  ["he", "עברית"],
  ["fa", "فارسی"],
  ["de", "Deutsch"],
  ["en", "English"],
] as const;
const ofLanguage = (lang: string, code: string) => code.toLowerCase().split("-")[0] === lang.toLowerCase().split("-")[0];

type Texts = Record<string, string>;

/** Texts of one thing in the languages; "" is for everyone else. */
function ByLanguage({ label, hint, values, onChange, counts, short }: {
  label: string;
  hint: string;
  values: Texts;
  onChange: (values: Texts) => void;
  counts?: Texts;
  short?: boolean;
}) {
  const [open, setOpen] = useState("");
  const tabs = [["", "Все остальные"], ...LANGUAGES] as const;
  const Box = short ? Input : Textarea;
  return (
    <Field label={label} hint={hint}>
      <div className="mb-2 flex flex-wrap gap-1.5">
        {tabs.map(([lang, name]) => (
          <button
            key={lang}
            type="button"
            aria-pressed={open === lang}
            onClick={() => setOpen(lang)}
            className={`rounded-md border px-2.5 py-1 text-xs ${
              open === lang ? "border-zinc-300 text-zinc-100" : "border-zinc-700 text-zinc-400"
            }`}
          >
            {values[lang]?.trim() ? "● " : ""}
            {name}
            {counts?.[lang] ? ` ${counts[lang]}` : ""}
          </button>
        ))}
      </div>
      <Box
        dir="auto"
        value={values[open] ?? ""}
        placeholder={open ? "Пусто: уйдёт текст для всех остальных" : ""}
        onChange={(e) => onChange({ ...values, [open]: e.target.value })}
      />
    </Field>
  );
}

function statusOf(value: string) {
  return STATUS[value] || { label: value, tone: "default" as const };
}

const RESOLUTIONS = [
  ["sent", "Учесть как доставленное"],
  ["failed", "Считать ошибкой без повтора"],
  ["retry", "Разрешить повтор"],
] as const;

function JobCard({ job }: { job: MailJob }) {
  const queryClient = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => api.cancelMail(job.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["mail"] }),
  });
  const resume = useMutation({
    mutationFn: () => api.resumeMail(job.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["mail"] }),
  });
  const resolve = useMutation({
    mutationFn: (body: MailResolution) => api.resolveMail(job.id, body),
    onSuccess: (next) => queryClient.setQueryData(["mail", job.id], next),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["mail"] }),
  });
  const uncertain = job.uncertain_delivery;
  const live = job.status === "queued" || job.status === "running";
  const status = statusOf(job.status);
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="font-semibold">Задача #{job.id}</div>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <Progress value={job.progress} />
      <div className="text-sm text-zinc-300 wrap-anywhere">
        отправлено {job.sent} · ошибок {job.failed} · пропущено {job.skipped}
        {" · "}
        осталось {job.remaining ?? Math.max((job.total || 0) - job.sent, 0)} из{" "}
        {job.total || "?"}
      </div>
      <Hint>
        {job.to_creator_only
          ? "Тест только создателю"
          : job.recipients_text
            ? `Список: ${job.recipients_text}`
            : "Всем, кого набрала очередь"}
        {job.language ? ` · язык ${job.language}` : ""}
        {job.languages?.length ? ` · тексты: ${job.languages.join(", ")} и общий` : ""}
        {job.button ? ` · кнопка "${job.button.texts[""]}"` : ""}
        {job.private_only ? " · только личные чаты" : ""}
        {job.silent ? " · без звука" : ""}
        {job.created_by ? ` · ${job.created_by}` : ""}
        {job.created_at ? ` · ${formatWhen(job.created_at)}` : ""}
      </Hint>
      {job.last_error ? (
        <div className="text-sm text-red-400 wrap-anywhere">{job.last_error}</div>
      ) : null}
      {job.recent_errors?.length ? (
        <div className="space-y-1 text-xs text-zinc-500 wrap-anywhere">
          {job.recent_errors.map((row, i) => (
            <div key={`${row.tgid}-${i}`}>
              {row.tgid}: {row.reason_code ? <code>[{row.reason_code}] </code> : null}
              {row.error || "ошибка"}
            </div>
          ))}
        </div>
      ) : null}
      {uncertain ? (
        <div className="space-y-2 text-sm">
          <div>
            Неизвестно, получил ли сообщение адресат {uncertain.tgid} ({formatWhen(uncertain.started_at)}).
            Проверьте доставку. Если нет уверенности, оставьте задачу на паузе.
          </div>
          <div className="flex flex-wrap gap-2">
            {RESOLUTIONS.map(([decision, label]) => (
              <Button
                key={decision}
                size="sm"
                variant={decision === "retry" ? "danger" : "outline"}
                disabled={resolve.isPending}
                onClick={() => {
                  const caution = decision === "retry" ? "При повторе возможен дубль. " : "";
                  if (window.confirm(
                    `Задача #${job.id}, адресат ${uncertain.tgid}. ${label}?\n` +
                    `${caution}Сейчас ничего не отправится. Для оставшихся отправок нажмите «Продолжить» отдельно.`,
                  )) {
                    resolve.mutate({ token: uncertain.token, decision });
                  }
                }}
              >
                {label}
              </Button>
            ))}
          </div>
          {resolve.isError ? <div className="text-red-400">{resolve.error.message}</div> : null}
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {live ? (
          <Button
            variant="danger"
            size="sm"
            disabled={cancel.isPending}
            onClick={(e) => {
              e.stopPropagation();
              cancel.mutate();
            }}
          >
            Остановить
          </Button>
        ) : null}
        {job.can_resume ? (
          <Button
            size="sm"
            disabled={resume.isPending}
            onClick={(e) => {
              e.stopPropagation();
              resume.mutate();
            }}
          >
            Продолжить
          </Button>
        ) : null}
      </div>
    </Card>
  );
}

export default function Send() {
  const queryClient = useQueryClient();
  const [activeId, setActiveId] = useState<number | null>(null);
  const jobs = useQuery({
    queryKey: ["mail"],
    queryFn: api.mailJobs,
    refetchInterval: 2000,
  });
  const active = useQuery({
    queryKey: ["mail", activeId],
    queryFn: () => api.mailJob(activeId!),
    enabled: activeId != null,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "queued" || status === "running" || status === "cancel_requested" ? 800 : false;
    },
  });
  const send = useMutation({
    mutationFn: api.sendMail,
    onSuccess: (job) => {
      setActiveId(job.id);
      queryClient.invalidateQueries({ queryKey: ["mail"] });
    },
  });

  const stats = useQuery({
    queryKey: ["stats"],
    queryFn: api.stats,
  });

  const [toCreator, setToCreator] = useState(true);
  const [files, setFiles] = useState<File[]>([]);
  const [kind, setKind] = useState<AttachmentKind>("image");
  const [language, setLanguage] = useState("");
  const [recipients, setRecipients] = useState("");
  const [error, setError] = useState("");
  const [texts, setTexts] = useState<Texts>({});
  const [buttonUrl, setButtonUrl] = useState("");
  const [buttonTexts, setButtonTexts] = useState<Texts>({});
  const [privateOnly, setPrivateOnly] = useState(true);
  const [silent, setSilent] = useState(false);
  const counts = useMemo(
    () =>
      Object.fromEntries(
        LANGUAGES.map(([lang]) => [
          lang,
          String(
            (stats.data?.by_lang ?? [])
              .filter((item) => ofLanguage(lang, item.lang ?? ""))
              .reduce((sum, item) => sum + item.count, 0) || "",
          ),
        ]),
      ),
    [stats.data],
  );

  const allCount = useMemo(() => {
    if (!stats.data) return null;
    const lang = language.trim();
    if (lang) {
      const row = stats.data.by_lang.find((item) => item.lang === lang);
      return row ? row.count : 0;
    }
    return stats.data.total;
  }, [stats.data, language]);

  const listCount = recipients
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean).length;

  const targetCount = toCreator
    ? 1
    : listCount
      ? listCount
      : allCount;

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    const form = new FormData(e.currentTarget);
    const { "": message = "", ...own } = texts;
    if (!message.trim()) {
      setError("Нужен текст для всех остальных");
      return;
    }
    form.set("message", message);
    form.set(
      "variants",
      JSON.stringify({
        texts: own,
        private_only: privateOnly,
        silent,
        ...(buttonUrl.trim() ? { button: { url: buttonUrl.trim(), texts: buttonTexts } } : {}),
      }),
    );
    if (!toCreator && !String(form.get("recipients_identifiers") || "").trim()) {
      const n = allCount != null ? String(allCount) : "всем живым";
      const ok = window.confirm(
        `Отправить ${n} живым пользователям?\n\n` +
          "Это не тест создателю. Сообщения идут тем же бот-токеном, что и выпуски: " +
          "Telegram может притормозить и рассылку, и выдачу эпизодов. " +
          "Остановить можно на карточке задачи.",
      );
      if (!ok) return;
    }
    form.set("to_creator_only", toCreator ? "true" : "false");
    form.delete("attachments");
    for (const file of files) {
      form.append("attachments", file);
    }
    if (files.length) {
      form.set("attachment_type", kind);
    } else {
      form.set("attachment_type", "");
    }
    try {
      await send.mutateAsync(form);
      setFiles([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не отправилось");
    }
  }

  const current = active.data;
  const recent = useMemo(
    () => (jobs.data?.jobs || []).filter((job, i) => i < 8 || job.status === "uncertain" || job.can_resume),
    [jobs.data],
  );

  return (
    <div className="grid min-w-0 gap-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,.8fr)]">
      <div className="min-w-0 space-y-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-bold">Рассылка</h1>
          <Hint>
            Сообщение встаёт в очередь фонового воркера. Прогресс справа
            обновляется сам. Рассылка не занимает слоты скачивания выпусков.
          </Hint>
        </div>
        <Card>
          <form className="space-y-4" onSubmit={onSubmit}>
            <ByLanguage
              label="Сообщение"
              hint="Каждый получит текст на языке, на котором с ним говорит бот. Нет текста на его языке: придёт текст для всех остальных. Если есть файл, это подпись к первому вложению."
              values={texts}
              onChange={setTexts}
              counts={counts}
            />
            <Field label="Кнопка" hint="Адрес https под сообщением. Пусто: без кнопки. Адрес веб-приложения откроется прямо в Telegram.">
              <Input value={buttonUrl} onChange={(e) => setButtonUrl(e.target.value)} placeholder="https://" />
            </Field>
            {buttonUrl.trim() ? (
              <ByLanguage label="Текст кнопки" hint="До 64 знаков." values={buttonTexts} onChange={setButtonTexts} short />
            ) : null}
            <Field
              label="Разметка"
              hint="HTML: <b>, <i>, <a href>, <code>, <pre>. Markdown: *жирный*, _курсив_, `код`. Сломанные теги Telegram не отправит."
            >
              <div className="flex flex-wrap gap-4 text-sm">
                <label className="flex items-center gap-2">
                  <input
                    type="radio"
                    name="parse_mode"
                    value="html"
                    defaultChecked
                  />
                  HTML
                </label>
                <label className="flex items-center gap-2">
                  <input type="radio" name="parse_mode" value="mrkd" />
                  Markdown
                </label>
              </div>
            </Field>
            <Field label="Файлы">
              <FileDrop
                files={files}
                onChange={setFiles}
                kind={kind}
                onKindChange={setKind}
              />
            </Field>
            <label className="flex items-start gap-2 text-sm">
              <input
                className="mt-1"
                type="checkbox"
                checked={toCreator}
                onChange={(e) => setToCreator(e.target.checked)}
              />
              <span>
                Только создателю
                <Hint>
                  Безопасный тест: вам придёт каждый язык отдельным сообщением,
                  рассылки по базе не будет.
                </Hint>
              </span>
            </label>
            <label className="flex items-start gap-2 text-sm">
              <input
                className="mt-1"
                type="checkbox"
                checked={privateOnly}
                onChange={(e) => setPrivateOnly(e.target.checked)}
              />
              <span>
                Только личные чаты
                <Hint>Без групп. Каналы и супергруппы не получают рассылку никогда.</Hint>
              </span>
            </label>
            <label className="flex items-start gap-2 text-sm">
              <input
                className="mt-1"
                type="checkbox"
                checked={silent}
                onChange={(e) => setSilent(e.target.checked)}
              />
              <span>
                Без звука
                <Hint>Для ночи: сообщение придёт, но никого не разбудит.</Hint>
              </span>
            </label>
            <Field
              label="Кому ещё"
              hint={
                toCreator
                  ? "Пока включён тест создателю, этот список не используется."
                  : "Telegram id через запятую. Пусто — все живые (не заблокировали бота), с фильтром языка если задан. Не только платники."
              }
            >
              <Textarea
                name="recipients_identifiers"
                className="min-h-[70px]"
                placeholder="123456789, 987654321"
                disabled={toCreator}
                value={recipients}
                onChange={(e) => setRecipients(e.target.value)}
              />
            </Field>
            <Field
              label="Язык"
              hint="Код из профиля, как на статистике: ru, en. Пусто — без фильтра по языку."
            >
              <Input
                name="language"
                placeholder="ru"
                disabled={toCreator}
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
              />
            </Field>
            {!toCreator ? (
              <Hint>
                Уйдёт примерно {targetCount ?? "…"} сообщений
                {listCount
                  ? " по списку id."
                  : language.trim()
                    ? ` с языком «${language.trim()}».`
                    : " всем живым."}{" "}
                Пауза 1 с каждые 50 сообщений. Если Telegram просит подождать,
                бот повторяет отправку после паузы. Лимит Bot API общий с выдачей выпусков.
                Сначала прогоните тест создателю.
              </Hint>
            ) : null}
            {error ? <p className="text-sm text-red-400">{error}</p> : null}
            <Button type="submit" disabled={send.isPending}>
              {send.isPending ? "Ставим в очередь…" : "Отправить"}
            </Button>
          </form>
        </Card>
      </div>
      <div className="min-w-0 space-y-4">
        {current ? <JobCard job={current} /> : (
          <Hint>После отправки здесь появится прогресс текущей задачи.</Hint>
        )}
        <div className="text-sm font-semibold text-zinc-400">Недавние</div>
        {recent.length ? (
          recent.map((job) => (
            <div
              key={job.id}
              className="cursor-pointer"
              onClick={() => setActiveId(job.id)}
            >
              <JobCard job={job} />
            </div>
          ))
        ) : (
          <Hint>Пока пусто — ни одной рассылки в этой базе.</Hint>
        )}
      </div>
    </div>
  );
}
