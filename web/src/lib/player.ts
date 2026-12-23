import { create } from "zustand";
import { api, ApiError, type EpisodePage, type Listening } from "./api";
import { audioOf } from "./downloads";
import { local } from "./utils";

export interface Track {
  showKey: string;
  episode: string;
  title: string;
  showTitle: string;
  image: string;
  audio: string;
}

export interface Place {
  position: number;
  duration: number;
  done: boolean;
}

export const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3] as const;
export const SLEEP_MINUTES = [15, 30, 45, 60] as const;
export type Sleep = null | { until: number };

const SAVE_SECONDS = 15;
const KEEP_PLACES = 50;
const placeName = (track: Pick<Track, "showKey" | "episode">) => `${track.showKey}/${track.episode}`;

interface PlayerState {
  track: Track | null;
  playing: boolean;
  waiting: boolean;
  failed: boolean;
  time: number;
  duration: number;
  buffered: number; // how far the file is here already, from where it plays
  speed: number;
  sleep: Sleep;
  expanded: boolean;
}

export const usePlayer = create<PlayerState>(() => ({
  track: null,
  playing: false,
  waiting: false,
  failed: false,
  time: 0,
  duration: 0,
  buffered: 0,
  speed: local.get<number>("speed", 1),
  sleep: null,
  expanded: false,
}));

const audio = new Audio();
audio.preload = "metadata";
let signedIn = false;
let savedAt = 0;
let placeSaved: (track: Track, place: Place) => void = () => {};
let startAt: number | null = null; // where to go once the file's length is known

// --- places --------------------------------------------------------------------------------

/** Places of a guest, and of anyone without a network, are kept in this browser and given to the account later. */
const guestPlaces = () => local.get<Record<string, Place>>("places", {});

export const guestPlace = (showKey: string, episode: string): Place | null =>
  guestPlaces()[placeName({ showKey, episode })] ?? null;

function keepPlace(name: string, place: Place) {
  const rest = Object.entries(guestPlaces()).filter(([other]) => other !== name);
  local.set("places", Object.fromEntries([...rest, [name, place]].slice(-KEEP_PLACES)));
}

async function givePlaces(): Promise<boolean> {
  const places = Object.entries(guestPlaces());
  local.set("places", null);
  for (const [name, place] of places) {
    const [showKey, episode] = name.split("/");
    await api.saveProgress(showKey, episode, place).catch((error) => {
      if (error instanceof ApiError && error.status === 0) keepPlace(name, place);
    });
  }
  return places.length > 0;
}

function save(done = false) {
  const { track, time, duration } = usePlayer.getState();
  if (!track || (time < 1 && !done)) return;
  savedAt = Date.now();
  const place: Place = { position: time, duration, done };
  if (signedIn) {
    placeSaved(track, place);
    api.saveProgress(track.showKey, track.episode, place).catch((error) => {
      if (error instanceof ApiError && error.status === 0) keepPlace(placeName(track), place); // no network
    });
    return;
  }
  keepPlace(placeName(track), place);
}

/** What the app keeps of the server's answers learns each place at once: without a network it goes on from there. */
export const onPlaceSaved = (run: typeof placeSaved) => {
  placeSaved = run;
};

/** Who listens now. The first time an account is here, the guest's places become its own: true when there were any. */
export async function setListener(account: boolean): Promise<boolean> {
  signedIn = account;
  return account && (await givePlaces());
}

// --- playing -------------------------------------------------------------------------------

function announce(track: Track) {
  if (!("mediaSession" in navigator)) return;
  navigator.mediaSession.metadata = new MediaMetadata({
    title: track.title,
    artist: track.showTitle,
    artwork: track.image ? [{ src: track.image, sizes: "600x600" }] : [],
  });
}

function load(track: Track, position: number) {
  save(); // the one that played
  usePlayer.setState({ track, time: position, duration: 0, buffered: 0, failed: false, waiting: false });
  local.set("track", track);
  startAt = position > 0 ? position : null;
  if (audio.src.startsWith("blob:")) URL.revokeObjectURL(audio.src);
  const kept = audioOf(track);
  audio.src = kept ? URL.createObjectURL(kept) : track.audio;
  announce(track);
}

function start() {
  audio.playbackRate = usePlayer.getState().speed; // a new file starts at 1
  audio.play().catch((error: DOMException) => {
    // a browser that wants a tap first is no failure; a source it cannot play says so by its own event
    if (error.name === "NotAllowedError") usePlayer.setState({ playing: false, waiting: false });
  });
}

export const player = {
  /** Play this episode, from `position` or from where its listener stopped. The same one: pause or go on. */
  play(track: Track, position?: number) {
    const now = usePlayer.getState();
    const same = now.track && placeName(now.track) === placeName(track);
    if (!same || now.failed || !audio.src) load(track, position ?? (same ? now.time : guestPlaces()[placeName(track)]?.position) ?? 0);
    else if (position !== undefined) player.seek(position);
    start();
  },
  toggle() {
    const { track, playing, time, failed } = usePlayer.getState();
    if (!track) return;
    if (playing) audio.pause();
    else player.play(track, failed || !audio.src ? time : undefined);
  },
  seek(position: number) {
    const { duration } = usePlayer.getState();
    const at = Math.max(0, duration ? Math.min(position, duration) : position);
    usePlayer.setState({ time: at });
    if (audio.readyState >= HTMLMediaElement.HAVE_METADATA) audio.currentTime = at;
    else startAt = at;
  },
  skip(seconds: number) {
    player.seek(usePlayer.getState().time + seconds);
  },
  setSpeed(speed: number) {
    audio.playbackRate = speed;
    local.set("speed", speed);
    usePlayer.setState({ speed });
  },
  setSleep(sleep: Sleep) {
    usePlayer.setState({ sleep });
  },
  expand(expanded: boolean) {
    usePlayer.setState({ expanded });
  },
  /** Signed out: the next person of this browser sees nothing of the last. */
  forget() {
    audio.pause();
    audio.removeAttribute("src");
    local.set("track", null);
    usePlayer.setState({ track: null, playing: false, time: 0, duration: 0, expanded: false });
  },
  /** The last episode stands in the bar, paused, where it was left. `known`: the place kept from the server's answers. */
  async restore(known: (track: Track) => Place | undefined) {
    const track = local.get<Track | null>("track", null);
    if (!track || usePlayer.getState().track) return;
    let place: Pick<Place, "position" | "duration"> | undefined = guestPlaces()[placeName(track)] ?? known(track);
    if (signedIn) {
      try {
        const page = await api.episode(track.showKey, track.episode);
        if (page.progress?.done) return;
        place = page.progress ?? undefined;
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return;
      }
    }
    if (!usePlayer.getState().track)
      usePlayer.setState({ track, time: place?.position ?? 0, duration: place?.duration ?? 0 });
  },
};

audio.addEventListener("loadedmetadata", () => {
  if (startAt !== null) audio.currentTime = Math.min(startAt, Number.isFinite(audio.duration) ? audio.duration : startAt);
  startAt = null;
});
audio.addEventListener("durationchange", () =>
  usePlayer.setState({ duration: Number.isFinite(audio.duration) ? audio.duration : 0 }),
);
audio.addEventListener("timeupdate", () => {
  if (startAt !== null || !audio.currentTime) return;
  usePlayer.setState({ time: audio.currentTime });
  if (Date.now() - savedAt > SAVE_SECONDS * 1000) save();
  const { sleep } = usePlayer.getState();
  if (sleep && Date.now() >= sleep.until) {
    audio.pause();
    usePlayer.setState({ sleep: null });
  }
});
function measureBuffer() {
  const { buffered: parts, currentTime } = audio;
  let buffered = 0;
  for (let index = 0; index < parts.length; index += 1)
    if (parts.start(index) <= currentTime + 1 && parts.end(index) > currentTime) buffered = parts.end(index);
  usePlayer.setState({ buffered });
}
for (const event of ["progress", "seeked", "loadedmetadata"]) audio.addEventListener(event, measureBuffer);
audio.addEventListener("play", () => usePlayer.setState({ playing: true, waiting: audio.readyState < 3, failed: false }));
audio.addEventListener("pause", () => {
  usePlayer.setState({ playing: false, waiting: false });
  if (!audio.ended) save();
});
audio.addEventListener("waiting", () => usePlayer.setState({ waiting: true }));
audio.addEventListener("playing", () => usePlayer.setState({ waiting: false }));
audio.addEventListener("error", () => {
  if (audio.getAttribute("src")) usePlayer.setState({ failed: true, playing: false, waiting: false });
});
audio.addEventListener("ended", () => {
  save(true);
  local.set("track", null);
  usePlayer.setState({ playing: false, sleep: null });
});
// a closed tab or a phone put away: the last seconds are kept too
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden" && usePlayer.getState().playing) save();
});

if ("mediaSession" in navigator) {
  const actions: [MediaSessionAction, MediaSessionActionHandler][] = [
    ["play", () => player.toggle()],
    ["pause", () => audio.pause()],
    ["seekbackward", (details) => player.skip(-(details.seekOffset ?? 15))],
    ["seekforward", (details) => player.skip(details.seekOffset ?? 30)],
    ["seekto", (details) => details.seekTime !== undefined && player.seek(details.seekTime)],
  ];
  for (const [action, handler] of actions) {
    try {
      navigator.mediaSession.setActionHandler(action, handler);
    } catch {
      /* this browser has no such button */
    }
  }
}

export const trackOf = (page: EpisodePage): Track => ({
  showKey: page.show.show_key,
  episode: page.id,
  title: page.title,
  showTitle: page.show.title,
  image: page.image,
  audio: page.audio,
});

export const trackOfListening = (item: Listening): Track => ({
  showKey: item.show_key,
  episode: item.episode,
  title: item.title,
  showTitle: item.show_title,
  image: item.image,
  audio: item.audio,
});
