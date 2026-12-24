import { create } from "zustand";
import { inTelegram } from "./telegram";

/** The site on the home screen, as an app. A browser of Chrome's kind hands over its own question, to be asked at a tap;
 *  the others have it in a menu only, and a page can but say where. */
interface Question extends Event {
  prompt(): Promise<{ outcome: "accepted" | "dismissed" }>;
}

/** Opened from its icon. */
export const installed =
  !inTelegram && (matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true);

/** An iPad says it is a Mac, but no Mac has a touch screen. */
export const apple = /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);

export const useInstall = create<{ question: Question | null; done: boolean }>(() => ({ question: null, done: false }));

window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault(); // asked by our button, not by a bar over the page
  useInstall.setState({ question: event as Question });
});
window.addEventListener("appinstalled", () => useInstall.setState({ question: null, done: true }));

/** The browser's question is good for one time; a later one comes as a new event. */
export async function install() {
  const { question } = useInstall.getState();
  useInstall.setState({ question: null });
  await question?.prompt();
}
