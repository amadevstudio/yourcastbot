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
type Kept = Place & { at?: number }; // when it was heard

export const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3] as const;
export const SLEEP_MINUTES = [15, 30, 45, 60] as const;
export type Sleep = null | { until: number };

const SAVE_SECONDS = 15;
const SLOW = 12_000; // a host this network does not open hangs for minutes before the browser gives up
const KEEP_PLACES = 50;
const FRESH = 10_000; // asked or saved so lately: nobody else has moved it
const CATCH_UP = 5000;
const SAME = 2; // seconds of the episode
const placeName = (track: Pick<Track, "showKey" | "episode">) => `${track.showKey}/${track.episode}`;

interface PlayerState {
  track: Track | null;
  playing: boolean;
  waiting: boolean;
  slow: boolean; // waited for so long that another way is offered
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
  slow: false,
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
let heard = false; // played since the last save
let moved = false; // the listener chose the place since then
let saving: Promise<unknown> = Promise.resolve();
let fresh = { name: "", at: 0 };
let catching: symbol | null = null;

// --- places --------------------------------------------------------------------------------

/** Places of a guest, and of anyone without a network, are kept in this browser and given to the account later. */
const guestPlaces = () => local.get<Record<string, Kept>>("places", {});

export const guestPlace = (showKey: string, episode: string): Place | null =>
  guestPlaces()[placeName({ showKey, episode })] ?? null;

function keepPlace(name: string, place: Kept) {
  const rest = Object.entries(guestPlaces()).filter(([other]) => other !== name);
  local.set("places", Object.fromEntries([...rest, [name, place]].slice(-KEEP_PLACES)));
}

function dropPlace(name: string) {
  const { [name]: old, ...rest } = guestPlaces();
  if (old) local.set("places", rest);
}

/** `guest`: heard by nobody the app knew; the account may be further. Else the later one stays: the server compares. */
async function givePlaces(guest: boolean): Promise<boolean> {
  const places = Object.entries(guestPlaces());
  local.set("places", null);
  for (const [name, { at, ...place }] of places) {
    const [showKey, episode] = name.split("/");
    const ago = at ? Math.max(0, (Date.now() - at) / 1000) : 0;
    await api.saveProgress(showKey, episode, { ...place, ago, guest }).catch((error) => {
      if (error instanceof ApiError && error.status === 0) keepPlace(name, { ...place, at });
    });
  }
  return places.length > 0;
}

function save(done = false) {
  const { track, time, duration } = usePlayer.getState();
  if (!track || (time < 1 && !done)) return;
  if (!done && !moved && (!heard || catching)) return; // nothing new here, and another device may have gone on
  heard = moved = false;
  savedAt = Date.now();
  const name = placeName(track);
  const place: Place = { position: time, duration, done };
  if (signedIn) {
    placeSaved(track, place);
    const at = savedAt;
    saving = api.saveProgress(track.showKey, track.episode, { ...place, ago: 0, guest: false }).then(
      () => {
        dropPlace(name);
        fresh = { name, at };
      },
      (error) => {
        if (error instanceof ApiError && error.status === 0) keepPlace(name, { ...place, at }); // no network
      },
    );
    return;
  }
  keepPlace(name, { ...place, at: savedAt });
}

function go(position: number) {
  usePlayer.setState({ time: position });
  if (audio.readyState >= HTMLMediaElement.HAVE_METADATA) audio.currentTime = position;
  else startAt = position;
}

/**
 * The episode may have been listened to on another device since this one stopped: goes on from there. Never waited for,
 * since a browser plays only at the tap itself; until the answer nothing is saved over the other place. A place the
 * listener chooses meanwhile, or an answer too late, ends it.
 */
async function catchUp() {
  const { track, time } = usePlayer.getState();
  if (!signedIn || !track || moved || catching) return;
  const name = placeName(track);
  if (fresh.name === name && Date.now() - fresh.at < FRESH) return;
  const mine = (catching = Symbol());
  const late = setTimeout(() => {
    if (catching === mine) catching = null;
  }, CATCH_UP);
  try {
    await saving;
    await givePlaces(false);
    const item = (await api.progress()).find((one) => one.show_key === track.showKey && one.episode === track.episode);
    if (catching !== mine || guestPlace(track.showKey, track.episode)) return;
    fresh = { name, at: Date.now() };
    if (item && Math.abs(item.position - time) > SAME) go(item.position);
  } catch {
    /* no network: from where it stands here */
  } finally {
    clearTimeout(late);
    if (catching === mine) catching = null;
  }
}

/** What the app keeps of the server's answers learns each place at once: without a network it goes on from there. */
export const onPlaceSaved = (run: typeof placeSaved) => {
  placeSaved = run;
};

/**
 * Who listens now, and whether the app knew the account before (what it kept without a network is the account's). The
 * first time an account is here the guest's places become its own: true when there were any.
 */
export async function setListener(account: boolean, known = false): Promise<boolean> {
  signedIn = account;
  return account && (await givePlaces(!known));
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
  heard = moved = false;
  catching = null;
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
  /** Play or pause; an episode that does not stand in the player starts where its listener stopped, `position`. */
  goOn(track: Track, position?: number) {
    const now = usePlayer.getState().track;
    if (now && placeName(now) === placeName(track)) return player.toggle();
    player.play(track, position);
    moved = false; // nobody chose it
    void catchUp();
  },
  /** Play this episode from `position`, by choice. */
  play(track: Track, position?: number) {
    const now = usePlayer.getState();
    const same = now.track && placeName(now.track) === placeName(track);
    if (!same || now.failed || !audio.src) load(track, position ?? (same ? now.time : guestPlaces()[placeName(track)]?.position) ?? 0);
    else if (position !== undefined) player.seek(position);
    moved ||= position !== undefined;
    start();
  },
  toggle() {
    const { track, playing, time, failed } = usePlayer.getState();
    if (!track) return;
    if (playing) audio.pause();
    else {
      const chosen = moved;
      player.play(track, failed || !audio.src ? time : undefined);
      moved = chosen;
      void catchUp();
    }
  },
  seek(position: number) {
    const { duration } = usePlayer.getState();
    const at = Math.max(0, duration ? Math.min(position, duration) : position);
    moved = true;
    catching = null;
    go(at);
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
  if (!audio.paused) heard = true;
  if (Date.now() - savedAt > SAVE_SECONDS * 1000) save();
  const { sleep } = usePlayer.getState();
  if (sleep && Date.now() >= sleep.until) {
    audio.pause();
    usePlayer.setState({ sleep: null });
  }
});
let slowSoon: ReturnType<typeof setTimeout> | undefined;
usePlayer.subscribe((now, before) => {
  if (now.waiting === before.waiting && now.track === before.track) return;
  clearTimeout(slowSoon);
  if (now.slow) usePlayer.setState({ slow: false });
  if (now.waiting) slowSoon = setTimeout(() => usePlayer.setState({ slow: true }), SLOW);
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
// back at this page: it shows where the other device stopped before anything is pressed
window.addEventListener("focus", () => {
  if (!usePlayer.getState().playing) void catchUp();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && !usePlayer.getState().playing) void catchUp();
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
