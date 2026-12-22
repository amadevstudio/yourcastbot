import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** localStorage that may be missing or full (a private window, an iframe): the app works without it. */
export const local = {
  get<T>(key: string, fallback: T): T {
    try {
      const value = localStorage.getItem("yc." + key);
      return value === null ? fallback : (JSON.parse(value) as T);
    } catch {
      return fallback;
    }
  },
  set(key: string, value: unknown) {
    try {
      if (value === null) localStorage.removeItem("yc." + key);
      else localStorage.setItem("yc." + key, JSON.stringify(value));
    } catch {
      /* kept in memory only */
    }
  },
};
