/** 3725 -> "1:02:05" */
export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  const [h, m, s] = [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60];
  const two = (value: number) => String(value).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}

const CLOCK = /(?<![\d:.])(\d{1,2}):([0-5]\d)(?::([0-5]\d))?(?![\d:])/g;

export interface Piece {
  text: string;
  /** where in the episode this text points, when it is a time in it */
  at?: number;
}

/** Text cut at the times written in it ("12:40", "1:02:05"); a time past the end is a time of day, not a place. */
export function pieces(text: string, length: number): Piece[] {
  const found: Piece[] = [];
  let from = 0;
  for (const match of text.matchAll(CLOCK)) {
    const [a, b, c] = [Number(match[1]), Number(match[2]), match[3]];
    const at = c === undefined ? a * 60 + b : a * 3600 + b * 60 + Number(c);
    if (length > 0 && at > length) continue;
    if (match.index > from) found.push({ text: text.slice(from, match.index) });
    found.push({ text: match[0], at });
    from = match.index + match[0].length;
  }
  if (from < text.length) found.push({ text: text.slice(from) });
  return found;
}

export interface Cue {
  at: number | null;
  text: string;
}

/** A transcript as the bot keeps it: "[12:40] words [13:10] words", or text without marks. */
export function cues(text: string): Cue[] {
  const parts = text.split(/\[(\d{1,2}(?::[0-5]\d){1,2})\]/);
  const result: Cue[] = parts[0].trim() ? [{ at: null, text: parts[0].trim() }] : [];
  for (let index = 1; index < parts.length; index += 2) {
    const at = parts[index].split(":").reduce((sum, part) => sum * 60 + Number(part), 0);
    if (parts[index + 1].trim()) result.push({ at, text: parts[index + 1].trim() });
  }
  return result;
}
