import { createContext, use } from "react";
import type { Language } from "@/lib/api";
import { de } from "./de";
import { en, type Messages, type Plural } from "./en";
import { es } from "./es";
import { fa } from "./fa";
import { he } from "./he";
import { ptBR } from "./ptBR";
import { ru } from "./ru";

export const languages: Record<Language, { name: string; messages: Messages; rtl?: boolean }> = {
  en: { name: "English", messages: en },
  ru: { name: "Русский", messages: ru },
  "pt-BR": { name: "Português", messages: ptBR },
  es: { name: "Español", messages: es },
  de: { name: "Deutsch", messages: de },
  he: { name: "עברית", messages: he, rtl: true },
  fa: { name: "فارسی", messages: fa, rtl: true },
};

type Text = { [Key in keyof Messages]: Messages[Key] extends string ? Key : never }[keyof Messages];
type Count = Exclude<keyof Messages, Text>;

/** The language of these codes ("pt-PT" is our "pt-BR"), the first we speak; English for the rest. */
export function pickLanguage(codes: readonly (string | null | undefined)[]): Language {
  const known = Object.keys(languages) as Language[];
  for (const code of codes) {
    const found = known.find((language) => language.split("-")[0] === code?.toLowerCase().split(/[-_]/)[0]);
    if (found) return found;
  }
  return "en";
}

const fill = (text: string, values?: Record<string, string | number>) =>
  text.replace(/\{(\w+)\}/g, (slot, name: string) => String(values?.[name] ?? slot));

export function translator(language: Language) {
  const { messages, rtl } = languages[language];
  // Latin digits everywhere, as in the bot's Persian texts
  const locale = language === "fa" ? "fa-u-nu-latn" : language;
  const plural = new Intl.PluralRules(locale);
  const unit = (value: number, name: "hour" | "minute" | "day") =>
    new Intl.NumberFormat(locale, { style: "unit", unit: name, unitDisplay: "short" }).format(value);
  return {
    language,
    rtl: rtl === true,
    t: (key: Text, values?: Record<string, string | number>) => fill(messages[key], values),
    count(key: Count, count: number) {
      const forms: Plural = messages[key];
      return fill(forms[plural.select(count)] ?? forms.other, { count: new Intl.NumberFormat(locale).format(count) });
    },
    date(iso: string) {
      const date = new Date(iso);
      if (!iso || Number.isNaN(date.getTime())) return "";
      const sameYear = date.getFullYear() === new Date().getFullYear();
      return new Intl.DateTimeFormat(locale, {
        day: "numeric",
        month: "short",
        year: sameYear ? undefined : "numeric",
      }).format(date);
    },
    /** 52428800 -> "50 MB" */
    size(bytes: number) {
      const gigabytes = bytes >= 1e9;
      return new Intl.NumberFormat(locale, {
        style: "unit",
        unit: gigabytes ? "gigabyte" : "megabyte",
        maximumFractionDigits: gigabytes ? 1 : 0,
      }).format(gigabytes ? bytes / 1e9 : Math.max(bytes / 1e6, bytes ? 1 : 0));
    },
    /** "1 hr 5 min": a length or a wait, at least a minute */
    length(seconds: number) {
      const minutes = Math.max(1, Math.round(seconds / 60));
      if (minutes >= 2 * 24 * 60) return unit(Math.ceil(minutes / 1440), "day");
      const [hours, rest] = [Math.floor(minutes / 60), minutes % 60];
      return [hours ? unit(hours, "hour") : "", rest ? unit(rest, "minute") : ""].filter(Boolean).join(" ");
    },
  };
}

export type Translator = ReturnType<typeof translator>;
export const TranslatorContext = createContext<Translator>(translator("en"));
export const useText = () => use(TranslatorContext);
