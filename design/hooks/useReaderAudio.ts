import React from "react";
import { parseBodyBlocks, inlinesToPlainText } from "../reader-utils";
import { readSpot, saveSpot, type Spot } from "../data/readPosition";
import { pickVoice, pieceLimit, speechLang } from "../data/ttsVoice";
import { showSpoken, spokenRanges } from "../data/spokenSpot";
import { GEMINI_VOICE, createGeminiSpeech, geminiChosen } from "../data/geminiSpeech";
import { hideMediaNotice, setNoticePosition, showMediaNotice } from "../data/mediaNotice";
import { NativeUtterance, appBridge, createNativeSpeech, onAppState } from "../data/nativeSpeech";

// Short pieces: where a phone reports no position inside a piece, reading goes on from the start of the current one.
const CHUNK_CHARS = 300;
// About how many characters a Korean voice reads per second at 1x (only for the notification's time bar).
const CHARS_PER_SECOND = 6;

// Split text into ~1800-char TTS chunks at paragraph or sentence boundaries.
export function splitTtsChunks(text: string, limit = 1800): string[] {
  const chunks: string[] = [];
  let rem = text.trim();
  while (rem.length > limit) {
    let cut = rem.lastIndexOf('\n', limit);
    if (cut < limit * 0.45) {
      const re = /[。.!?]\s/g;
      let m: RegExpExecArray | null;
      let last = -1;
      while ((m = re.exec(rem.slice(0, limit))) !== null) last = m.index + m[0].length;
      cut = last > limit * 0.4 ? last : limit;
    }
    const piece = rem.slice(0, cut).trim();
    if (piece) chunks.push(piece);
    rem = rem.slice(cut).trim();
  }
  if (rem) chunks.push(rem);
  return chunks.filter(Boolean);
}

// Shape of the fields a block renderer needs to show the "currently spoken"
// paragraph -- BodyText.tsx (article reader) and reader-thread.tsx's
// TweetCard (thread reader) both consume this from useReaderAudio()'s
// return value, so it's exported here once instead of each renderer
// redeclaring its own copy of the same three fields.
export interface AudioState {
  currentAudioPara: number
  audioState: string
  audioParagraphRefs: React.MutableRefObject<(HTMLElement | null)[]>
}

/** Asked when reading aloud starts and there is somewhere better than the top to start from. */
export interface ResumeAsk {
  /** Where listening stopped last time. */
  heard: Spot | null
  /** The paragraph at the top of the screen, when the reader has moved down. */
  onScreen: number | null
}

const RATE_KEY = "bc_tts_rate";
const savedRate = () => {
  const value = Number(typeof localStorage === "undefined" ? 0 : localStorage.getItem(RATE_KEY));
  return value >= 0.5 && value <= 2 ? value : 1;
};

// What a block says: the server's blocks carry `inlines` and nested `blocks`, the client's parser carries `text`.
export function blockSpeech(block: any): string {
  if (!block) return "";
  if (typeof block.text === "string") return block.text;
  if (block.inlines) return inlinesToPlainText(block.inlines);
  const parts: any[] = [
    ...(block.header ? [{ inlines: block.header }] : []), ...(block.blocks || []), ...(block.items || []),
  ];
  return parts.map(blockSpeech).filter(Boolean).join(" ");
}

interface UseReaderAudioArgs {
  chapterBody: string;
  /** The blocks the screen draws when the server sent them; without them the body is parsed, as the screen does. */
  blocks?: any[];
  bookId: string;
  idx: number;
  total: number;
  onAdvanceChapter: (nextIdx: number) => void;
  /** Shown in the phone's playing notification. */
  title?: string;
  author?: string;
  cover?: string;
  avatar?: string;
  /** Open the next file of the series; false when there is none. */
  onNextBook?: () => boolean;
}

// Reading goes on into the next file of a series. Kept outside the hook: the thread reader is mounted anew per file.
const CARRY_LIMIT_MS = 60_000;          // a next file that never opens does not start reading much later
let carry: { from: string; rate: number; until: number } | null = null;
const carrying = () => !!carry && Date.now() < carry.until;

// A line cut after each sentence's closing mark.
const sentences = (line: string): string[] => line.split(/(?<=[.!?。！？…]["'”’」』)\]]?)\s+/);

// The pieces to speak, with where each starts in the spoken text. A piece never crosses a paragraph, so a paragraph can
// be skipped to; `starts` are the pieces that begin one. `bySentence`: one sentence a piece, so the sentence on screen
// follows even a voice that says nothing about where it is inside a piece.
export function spokenPieces(spoken: string, limit = CHUNK_CHARS, bySentence = false) {
  const pieces: { text: string; at: number }[] = [];
  const starts: number[] = [];
  let lineAt = 0;
  for (const line of spoken.split("\n")) {
    let cursor = 0;
    const parts = (bySentence ? sentences(line) : [line]).flatMap(part => splitTtsChunks(part, limit));
    parts.forEach((text, i) => {
      const found = line.indexOf(text, cursor);
      cursor = found + text.length;
      if (i === 0) starts.push(pieces.length);
      pieces.push({ text, at: lineAt + found });
    });
    lineAt += line.length + 1;
  }
  return { pieces, starts };
}

// The Android app has its own engine (it reads on with the screen off); a browser uses speechSynthesis.
const _bridge = appBridge();
const _synth: any = _bridge ? createNativeSpeech(_bridge) : typeof window !== 'undefined' ? window.speechSynthesis : null;
const _gemini = createGeminiSpeech();

// The engine a new reading uses: the online voice when chosen in the reading settings, else the device's own.
// `online`: this page plays the online voice itself. `cloud`: the reading uses it, played here or by the app.
interface Engine { synth: any; app: ReturnType<typeof appBridge>; online: boolean; cloud: boolean }
const deviceEngine = (): Engine => ({ synth: _synth, app: _bridge, online: false, cloud: false });
function chosenEngine(): Engine {
  if (!geminiChosen()) return deviceEngine();
  if (_bridge?.online) return { ...deviceEngine(), cloud: true };     // the app goes on with the screen off
  return { synth: _gemini, app: undefined, online: true, cloud: true };
}

export function useReaderAudio({
  chapterBody, blocks: shownBlocks, bookId, idx, total, onAdvanceChapter, title = "", author = "", cover = "", avatar = "", onNextBook,
}: UseReaderAudioArgs) {
  const [audioState, setAudioState] = React.useState<"idle" | "loading" | "playing" | "paused">("idle");
  const [rate, setRate] = React.useState(() => (carrying() ? carry!.rate : savedRate()));
  const [resumeAsk, setResumeAsk] = React.useState<ResumeAsk | null>(null);
  const startBlockRef = React.useRef<number | null>(null);     // where the next chapter's reading begins
  const engineRef = React.useRef<Engine>(deviceEngine());
  const fallbackRef = React.useRef(false);                     // the online voice failed: this book goes on with the device's
  const [voiceNote, setVoiceNote] = React.useState("");
  const [currentAudioPara, setCurrentAudioPara] = React.useState(-1);
  // for the progress bar and the sentence / word on screen; `word`: the voice reported this very place
  const [progress, setProgress] = React.useState({ at: 0, length: 0, word: false });
  const paraTextsRef = React.useRef<string[]>([]);
  const audioParagraphRefs = React.useRef<any[]>([]);
  const autoPlayPendingRef = React.useRef(false);

  const rateRef = React.useRef(rate);
  rateRef.current = rate;

  const genRef = React.useRef(0);
  const paraStartsRef = React.useRef<number[]>([]);
  // Where reading is, as a character offset in the spoken text (what "Play" goes on from), and that text's length.
  const positionRef = React.useRef(0);
  const lengthRef = React.useRef(0);
  const jobRateRef = React.useRef(1);          // the speed the queued list was made with
  // held while they are queued: Chrome can drop the events of an utterance nothing refers to
  const utterancesRef = React.useRef<any[]>([]);

  // Parses `chapterBody` into the exact same block array the screen renderer
  // (BodyText.tsx / reader-thread.tsx's TweetCard) builds from the same
  // input, so `currentAudioPara` (a block-array index) always lines up with
  // the block a caller renders at that index -- `bi` in both renderers.
  // Returns the *spoken* text built from only the text-bearing blocks
  // (`hr`/`gap`/etc. contribute nothing), joined in block order 1:1 with
  // paraStartsRef -- NOT the raw `chapterBody` string. Speaking raw
  // `chapterBody` used to diverge from this index whenever the caller fed in
  // a pre-stripped variant (e.g. ThreadReader's old `audioBody`, which
  // deleted [tweet_date:] markers/divider dashes before parsing here) --
  // that made parseBodyBlocks(strippedText) produce a different block
  // sequence than parseBodyBlocks(originalBody) on the screen side (no `hr`
  // block where a divider used to be, etc.), so `currentAudioPara` could
  // point at the wrong rendered block. Deriving both paraStarts and the
  // spoken text from ONE parse of the ORIGINAL body removes the two-parse
  // divergence entirely -- callers no longer need their own pre-stripped
  // variant at all (parseBodyBlocks already drops [tweet_date:]/[tweet_id:]
  // marker lines and turns divider lines into non-text `hr` blocks on its own).
  function _buildSpokenText(): string {
    const blocks: any[] = shownBlocks && shownBlocks.length > 0 ? shownBlocks : parseBodyBlocks(chapterBody, bookId);
    const starts: number[] = [];
    const parts: string[] = [];
    let pos = 0;
    for (const b of blocks) {
      starts.push(pos);
      const text = blockSpeech(b).replace(/\n/g, " ");     // one line per block: a line is what "next paragraph" skips
      parts.push(text);
      pos += text.length + 1;
    }
    paraStartsRef.current = starts;
    paraTextsRef.current = parts;
    return parts.join('\n');
  }

  function _findPara(absChar: number): number {
    const starts = paraStartsRef.current;
    if (!starts.length) return 0;
    for (let i = starts.length - 1; i >= 0; i--) {
      if (starts[i] <= absChar) return i;
    }
    return 0;
  }

  function stopAudio() {
    genRef.current++;
    engineRef.current.synth?.cancel();
    setAudioState("idle");
    setCurrentAudioPara(-1);
  }

  // Every chunk goes to the speech engine at once. Handing over the next one from the previous one's `end` event needs
  // this page's script to run at that moment, which a phone with its screen off does not promise (2026-11-29).
  function _reached(offset: number, word = false) {
    positionRef.current = offset;
    setProgress({ at: offset, length: lengthRef.current, word });
    const seconds = (chars: number) => chars / (CHARS_PER_SECOND * rateRef.current);
    setNoticePosition(seconds(offset), seconds(lengthRef.current));
  }

  function _speakChunks(pieces: { text: string; at: number }[], starts: number[], from: number, gen: number) {
    const { synth, app, online, cloud } = engineRef.current;
    if (!synth) return;
    const { voice, lang } = _voiceFor(pieces.map(p => p.text).join(" "));
    // The app gets the whole chapter (it can step back a paragraph) and is told where to begin; a browser gets the rest.
    const queue = app ? pieces : pieces.slice(from);
    jobRateRef.current = rateRef.current;

    utterancesRef.current = queue.map(({ text, at: thisOffset }, i) => {
      const utt: any = app || online ? new NativeUtterance(text) : new SpeechSynthesisUtterance(text);
      utt.lang = lang;
      utt.rate = rateRef.current;
      if (voice) utt.voice = voice;
      if (app && i === 0) { utt.from = from; utt.starts = starts; }
      utt.onstart = () => {
        if (gen !== genRef.current) return;
        _reached(thisOffset);
        setCurrentAudioPara(_findPara(thisOffset));
      };
      utt.onboundary = (e: SpeechSynthesisEvent) => {
        if (gen !== genRef.current) return;
        _reached(thisOffset + e.charIndex, true);
        setCurrentAudioPara(_findPara(thisOffset + e.charIndex));
      };

      utt.onend = () => {
        if (gen !== genRef.current || i < queue.length - 1) return;
        setAudioState("idle");
        setCurrentAudioPara(-1);
        saveSpot(bookId, "audio", idx < total - 1 ? { chapter: idx + 1, block: 0 } : null);
        if (idx < total - 1) {   // reading aloud always continues into the next chapter
          autoPlayPendingRef.current = true;
          onAdvanceChapter(idx + 1);
        } else if (onNextBook) {
          carry = { from: bookId, rate: rateRef.current, until: Date.now() + CARRY_LIMIT_MS };
          if (!onNextBook()) carry = null;
          else autoPlayPendingRef.current = true;
        }
      };

      utt.onerror = (e: SpeechSynthesisErrorEvent) => {
        if (gen !== genRef.current) return;
        if (e.error === 'interrupted' || e.error === 'canceled') return;
        console.error('[TTS]', e.error);
        if (cloud) {             // a used-up allowance or no network: the device's voice goes on from here
          fallbackRef.current = true;
          setVoiceNote(`Online voice unavailable (${e.error}) — using this device's voice`);
          speakOnce(positionRef.current);
          return;
        }
        stopAudio();             // the chunks still queued must not go on after a failed one
      };
      return utt;
    });

    utterancesRef.current.forEach(utt => synth.speak(utt));
    setAudioState("playing");
  }

  function _voiceFor(text: string) {
    const lang = speechLang(text);
    // the app reads with the voice chosen for the phone
    const preferred = localStorage.getItem('bc_tts_voice_name') || "";
    const { synth, app, cloud } = engineRef.current;
    if (app && cloud) return { lang, voice: { name: GEMINI_VOICE } };
    const voices: any[] = synth.getVoices();
    return { lang, voice: app ? voices.find(v => v.name === preferred) : pickVoice(voices, lang, preferred) };
  }

  function speakOnce(startOffset?: number, startBlock?: number) {
    stopAudio();
    engineRef.current = fallbackRef.current ? deviceEngine() : chosenEngine();
    if (!engineRef.current.synth) return;
    const app = engineRef.current.app;
    const gen = genRef.current;
    const spoken = _buildSpokenText();
    const { pieces, starts } = spokenPieces(spoken, pieceLimit(app ? undefined : _voiceFor(spoken).voice, CHUNK_CHARS),
      !engineRef.current.cloud);       // the online voice is asked in larger pieces: each request counts against its allowance
    if (!pieces.length) return;
    if (startBlock !== undefined) startOffset = paraStartsRef.current[startBlock] ?? 0;
    // the piece that holds the place to go on from
    let from = 0;
    while (startOffset && from + 1 < pieces.length && pieces[from + 1].at <= startOffset) from++;
    lengthRef.current = spoken.length;
    positionRef.current = pieces[from].at;
    setAudioState("loading");
    const go = () => { if (gen === genRef.current) _speakChunks(pieces, starts, from, gen); };
    // Small delay: Chrome ignores speak() called immediately after cancel(). The app has no such rule, and a timer there
    // can be held back while the screen is off.
    if (app || engineRef.current.online) go();
    else setTimeout(go, 50);
  }

  /** The paragraph before (-1) or after (+1) the one being read. */
  function skipParagraph(step: number) {
    if (audioState !== "playing" && audioState !== "paused") return;
    const { pieces, starts } = spokenPieces(_buildSpokenText(), CHUNK_CHARS, true);
    let at = 0;
    while (at + 1 < starts.length && pieces[starts[at + 1]].at <= positionRef.current) at++;
    const target = pieces[starts[Math.max(0, Math.min(at + step, starts.length - 1))]];
    if (target) speakOnce(target.at);
  }

  /** Go to a place (characters into the chapter's spoken text): reading goes on from the piece that holds it. */
  function seek(offset: number) {
    if (audioState === "idle") return;
    const at = Math.max(0, Math.min(Math.round(offset), lengthRef.current - 1));
    if (audioState !== "paused") { speakOnce(at); return; }
    genRef.current++;                    // paused: drop the held list, "Play" speaks anew from here
    engineRef.current.synth?.cancel();
    engineRef.current = deviceEngine();
    jobRateRef.current = 0;
    _reached(at);
    setCurrentAudioPara(_findPara(at));
  }

  function playAudio() {
    // The app resumes its own list (the notification may have moved it); a new list only after a speed change.
    const { synth, app, online } = engineRef.current;
    if (audioState === "paused" && (online || (app?.resume && jobRateRef.current === rateRef.current))) {
      synth.resume();
      setAudioState("playing");
      return;
    }
    if (audioState === "paused") { speakOnce(positionRef.current); return; }
    fallbackRef.current = false;                  // a new reading tries the chosen voice again
    setVoiceNote("");
    const saved = readSpot(bookId, "audio");
    const heard = saved && saved.chapter < total && (saved.chapter > 0 || saved.block > 0) ? saved : null;
    const onScreen = _blockOnScreen();
    if (heard || onScreen) setResumeAsk({ heard, onScreen });
    else speakOnce();
  }

  // the first paragraph below the header bar; null at the top of the text
  function _blockOnScreen(): number | null {
    const at = audioParagraphRefs.current.findIndex(el => el && el.getBoundingClientRect().bottom > 90);
    const first = audioParagraphRefs.current.findIndex(Boolean);
    return at > first && first >= 0 ? at : null;
  }

  /** The answer to `resumeAsk`; null closes it without reading. */
  function startFrom(spot: Spot | null) {
    setResumeAsk(null);
    if (!spot) return;
    if (spot.chapter === idx) { speakOnce(undefined, spot.block); return; }
    startBlockRef.current = spot.block;
    autoPlayPendingRef.current = true;
    onAdvanceChapter(spot.chapter);
  }

  function pauseAudio() {
    // Not speechSynthesis.pause(): on Android a paused (or screen-off) engine often stays silent after resume(). The
    // queue is dropped and "Play" speaks again from the remembered place.
    if (audioState === "playing") {
      const { synth, app, online } = engineRef.current;
      if (online || app?.pause) {      // the app and the online voice keep their place and their list
        synth.pause();
        setAudioState("paused");
        return;
      }
      genRef.current++;
      synth?.cancel();
      setAudioState("paused");
    }
  }

  function changeRate(r: number) {
    const clamped = Math.max(0.5, Math.min(2.0, Math.round(r * 10) / 10));
    setRate(clamped);
    rateRef.current = clamped;
    try { localStorage.setItem(RATE_KEY, String(clamped)); } catch { /* storage off */ }
    if (engineRef.current.online) { engineRef.current.synth.setRate(clamped); return; }
    // Web Speech API doesn't support mid-utterance rate change: restart from where reading is
    if (audioState === "playing") speakOnce(positionRef.current);
  }

  /** Another voice was chosen: reading goes on in it from the same place. */
  function changeVoice() {
    fallbackRef.current = false;
    setVoiceNote("");
    if (audioState === "playing") { speakOnce(positionRef.current); return; }
    if (audioState !== "paused") return;
    genRef.current++;
    engineRef.current.synth?.cancel();
    engineRef.current = deviceEngine();
    jobRateRef.current = 0;              // nothing to resume: "Play" speaks anew, in the new voice
  }

  // Back on screen: a phone may have silenced the engine meanwhile. Show "paused", so one tap on Play goes on.
  React.useEffect(() => {
    if (audioState !== "playing") return;
    const check = () => {
      const engine = engineRef.current.synth as any;
      if (document.visibilityState !== "visible" || engine?.speaking !== false || engine?.pending !== false) return;
      pauseAudio();
    };
    document.addEventListener("visibilitychange", check);
    return () => document.removeEventListener("visibilitychange", check);
  }, [audioState]); // eslint-disable-line

  // The notification's buttons are bound once per state, so they read the functions through a ref.
  const actionsRef = React.useRef({ play: () => {}, pause: () => {}, stop: () => {}, skip: (_step: number) => {} });
  actionsRef.current = { play: playAudio, pause: pauseAudio, stop: stopAudio, skip: skipParagraph };

  // In the app, the notification's buttons act on the engine directly; the page only follows.
  React.useEffect(() => onAppState(state => {
    if (state === "stopped") actionsRef.current.stop();
    else setAudioState(now => (now === "idle" ? now : state));
  }), []);

  // Declared before the chapter effects: while the next chapter is on its way (autoPlayPendingRef) the notification stays.
  React.useEffect(() => {
    if (audioState === "idle") {
      if (!autoPlayPendingRef.current) hideMediaNotice();
      return;
    }
    showMediaNotice({ title, artist: author, cover, avatar }, {
      play: () => actionsRef.current.play(),
      pause: () => actionsRef.current.pause(),
      stop: () => actionsRef.current.stop(),
      previous: () => actionsRef.current.skip(-1),
      next: () => actionsRef.current.skip(1),
    }, audioState === "paused");
  }, [audioState, title, author, cover, avatar]);

  // Leaving the reader stops the reading, except on the way into the next file (its reader takes over the notification).
  React.useEffect(() => () => { stopAudio(); if (!carrying()) hideMediaNotice(); }, []); // eslint-disable-line

  React.useEffect(() => {
    stopAudio();
    audioParagraphRefs.current = [];
  }, [idx, bookId]); // eslint-disable-line

  React.useEffect(() => {
    // the next file, once its text is here
    if (carrying() && carry!.from !== bookId && chapterBody) {
      carry = null;
      autoPlayPendingRef.current = false;
      speakOnce();
      return;
    }
    if (!autoPlayPendingRef.current || carrying()) return;
    autoPlayPendingRef.current = false;
    const block = startBlockRef.current;
    startBlockRef.current = null;
    speakOnce(undefined, block ?? undefined);
  }, [idx, bookId, chapterBody]); // eslint-disable-line

  React.useEffect(() => {
    if (currentAudioPara < 0) return;
    saveSpot(bookId, "audio", { chapter: idx, block: currentAudioPara });
    const el = audioParagraphRefs.current[currentAudioPara];
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [currentAudioPara]);

  // the sentence being read, and its word where the voice tells it
  React.useEffect(() => {
    const element = audioState === "idle" ? null : audioParagraphRefs.current[currentAudioPara];
    const text = paraTextsRef.current[currentAudioPara];
    if (!element || !text) { showSpoken(null, null); return; }
    const found = spokenRanges(element, text, progress.at - (paraStartsRef.current[currentAudioPara] ?? 0));
    showSpoken(found.sentence, progress.word ? found.word : null);
  }, [audioState, currentAudioPara, progress]);
  React.useEffect(() => () => showSpoken(null, null), []);

  const secondsAt = (chars: number) => chars / (CHARS_PER_SECOND * rate);

  return {
    audioState, rate, currentAudioPara, audioParagraphRefs,
    progress, seek, secondsAt,
    autoPlayPendingRef, playAudio, pauseAudio, stopAudio, changeRate, speakOnce, skipParagraph, resumeAsk, startFrom, voiceNote, changeVoice,
  };
}
