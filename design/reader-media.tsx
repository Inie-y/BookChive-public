import React from "react"
import { useLongPress } from "./hooks/useLongPress"
import { useBackLayer } from "./data/backLayers"
import { autoplayGifsOn } from "./autoplayGifs"
import { setCssVars } from "./dom-vars"

// ── Shared media components — used by article and thread readers ────────────
// Split out of reader-utils.tsx ([Cleaning] file-size TODO): these 5
// components have no dependency on the block-parsing/markdown/TTS code that
// remains there, so they were the most independent piece to extract first.

const _VIDEO_SRC_RE = /\.(mp4|webm|mov|m4v)(\?.*)?$/i;
// The chapter editor draws a [움짤:] marker by the same rule (a video file -> <video>, anything else -> <img>).
export { _VIDEO_SRC_RE as VIDEO_SRC_RE };

export function ImgLightbox({ src, onClose }: { src: string; onClose: () => void }) {
  useBackLayer(onClose);
  React.useEffect(() => {
    function onKey(e: KeyboardEvent) { if (e.key === 'Escape') onClose(); }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);
  const isVideo = _VIDEO_SRC_RE.test(src);
  return (
    <div className="img-lightbox-overlay" onClick={onClose}>
      {isVideo ? (
        <video className="img-lightbox-img" src={src}
          controls autoPlay loop muted playsInline
          onClick={(e: React.MouseEvent) => e.stopPropagation()} />
      ) : (
        <img className="img-lightbox-img" src={src} alt=""
          onClick={(e: React.MouseEvent) => e.stopPropagation()}
          referrerPolicy="no-referrer" />
      )}
      <button className="img-lightbox-close" onClick={onClose} aria-label="Close">✕</button>
    </div>
  );
}

export function LazyReaderImage({
  src,
  className = "reader-image",
  alt = "",
  onOpen,
  onLongPress,
}: {
  src: string;
  className?: string;
  alt?: string;
  onOpen?: (src: string) => void;
  onLongPress?: (rect: DOMRect) => void;
}) {
  const press = useLongPress(onLongPress);
  const [active, setActive] = React.useState(false);
  const [loaded, setLoaded] = React.useState(false);
  const [reservedHeight, setReservedHeight] = React.useState(0);
  const ref = React.useRef<HTMLImageElement>(null);

  React.useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === "undefined") {
      setActive(true);
      return;
    }
    const obs = new IntersectionObserver(
      ([entry]) => setActive(entry.isIntersecting),
      { rootMargin: "1600px 0px", threshold: 0 }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [src]);

  React.useEffect(() => {
    setLoaded(false);
    setReservedHeight(0);
  }, [src]);

  const isLoaded = active && loaded;
  // an unloaded picture that was on screen before keeps its height (reader.css .is-reserved)
  const reserved = !active && reservedHeight > 0;
  React.useLayoutEffect(() => {
    setCssVars(ref.current, { "--reserved-h": reserved ? `${reservedHeight}px` : null });
  }, [reserved, reservedHeight]);

  return (
    <img
      ref={ref}
      className={`${className}${isLoaded ? " is-loaded" : " is-pending"}${onLongPress ? " reader-img-pressable" : ""}${reserved ? " is-reserved" : ""}`}
      data-revealable="1"
      src={active ? src : undefined}
      data-src={!active ? src : undefined}
      alt={alt}
      loading="lazy"
      decoding="async"
      fetchPriority="low"
      referrerPolicy="no-referrer"
      onLoad={(e) => {
        setLoaded(true);
        const h = e.currentTarget.getBoundingClientRect().height;
        if (h > 0) setReservedHeight(Math.ceil(h));
      }}
      onDoubleClick={onOpen ? (e) => { e.stopPropagation(); onOpen(src); } : undefined}
      {...press}
    />
  );
}

// Single image in the shared `.reader-img-box` wrapper. A long press asks to save it as a highlight.
export function HighlightableImage({
  src,
  imgClassName = "reader-image",
  onOpen,
  onImageLongPress,
  alreadySaved = false,
}: {
  src: string;
  imgClassName?: string;
  onOpen?: (src: string) => void;
  onImageLongPress?: MediaLongPress | null;
  alreadySaved?: boolean;
}) {
  return (
    <div className={`reader-img-box${alreadySaved ? " is-saved" : ""}`}>
      <LazyReaderImage
        className={imgClassName}
        src={src}
        onOpen={onOpen}
        onLongPress={onImageLongPress ? (rect) => onImageLongPress(src, rect) : undefined}
      />
    </div>
  );
}

/** A GIF clip saved as a highlight is filed under its still picture (`poster`) so it shows wherever a picture does;
 *  `video` is the clip itself. Without a poster the clip stands for both. */
export type MediaLongPress = (src: string, rect: DOMRect, video?: string) => void;

export function clipLongPress(onLongPress: MediaLongPress | null | undefined, src: string, poster?: string) {
  return onLongPress ? (rect: DOMRect) => onLongPress(poster || src, rect, src) : undefined;
}

export const savedClipClass = (highlights: any[] | undefined, src: string, poster?: string): string =>
  (highlights || []).some((h: any) => h.imageUrl === (poster || src)) ? " is-saved" : "";

/** A <video> ref that plays while a quarter of it is on screen (and autoplay is on), and rewinds once it leaves. */
export function usePlayOnScreen(src: string) {
  const ref = React.useRef<HTMLVideoElement>(null);
  React.useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const obs = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) { if (autoplayGifsOn()) el.play().catch(() => {}); }
        else { el.pause(); el.currentTime = 0; }
      },
      { threshold: 0.25 }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [src]);
  return ref;
}

// GifVideo: viewport-aware GIF/video player (plays on enter, pauses+rewinds on exit).
// Handles error state with poster image fallback.
export function GifVideo({ src, poster = "", className = "", onOpen, onLongPress, highlights }: {
  src: string; poster?: string; className?: string; onOpen?: (src: string) => void;
  onLongPress?: MediaLongPress | null; highlights?: any[];
}) {
  const [err, setErr] = React.useState(false);
  const ref = usePlayOnScreen(src);
  const hold = clipLongPress(onLongPress, src, poster);
  const press = useLongPress(hold);
  const saved = savedClipClass(highlights, src, poster);
  // core/image_store.py transcodes an animated gif to mp4+poster at crawl
  // time so the reader never has to hold a raw GIF in the DOM (see that
  // module's own comment) -- but transcoding needs ffmpeg, which isn't
  // guaranteed to be present, so `src` can still be a raw .gif here. A
  // <video src="*.gif"> can't decode it at all (GIF isn't a video
  // container), so fall back to a plain lazy-loaded <img> -- same
  // IntersectionObserver-based lazy-loading every other reader image gets,
  // instead of eagerly fetching a <video> that will only ever error.
  // [Bug, user-reported 2026-08-25, "예시 작품" lag/freeze report]
  if (!_VIDEO_SRC_RE.test(src)) {
    // a raw .gif is a picture: saved as one
    return <LazyReaderImage className={`${className || "thread-media"}${savedClipClass(highlights, src)}`} src={src} onOpen={onOpen}
      onLongPress={onLongPress ? (rect) => onLongPress(src, rect) : undefined} />;
  }
  if (err) {
    if (poster) return <LazyReaderImage className={`${className || "thread-media"}${saved}`} src={poster} onLongPress={hold} />;
    return <div className="thread-broken"><span>Could not load the GIF</span></div>;
  }
  return (
    <video ref={ref} className={`${className || "tweet-gif-inline"}${hold ? " reader-img-pressable" : ""}${saved}`} src={src}
      poster={poster || undefined} loop muted playsInline
      onClick={() => ref.current?.play()}
      onDoubleClick={onOpen ? (e) => { e.stopPropagation(); onOpen(src); } : undefined}
      onError={() => setErr(true)}
      {...press}
    />
  );
}

// YouTube embed — rendered for bare YouTube URL lines in body text.
export function YoutubeCard({ videoId }: { videoId: string; url: string }) {
  const embed = `https://www.youtube-nocookie.com/embed/${videoId}`;
  return (
    <div className="yt-card">
      <iframe
        src={embed}
        title="YouTube"
        loading="lazy"
        allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
        allowFullScreen
      />
    </div>
  );
}

export function SoundcloudCard({ url, embedUrl = "", height }: { url: string; embedUrl?: string; height?: number }) {
  const embed = embedUrl || `https://w.soundcloud.com/player/?url=${encodeURIComponent(url)}&auto_play=false&hide_related=true&show_comments=false&show_user=true&show_reposts=false&show_teaser=false&visual=false`;
  const frameHeight = Math.max(120, Math.min(720, Number(height) || (embedUrl ? 400 : 166)));
  return (
    <div className="soundcloud-card">
      <iframe
        src={embed}
        title="SoundCloud"
        loading="lazy"
        allow="autoplay"
        ref={el => setCssVars(el, { "--frame-h": `${frameHeight}px` })}
      />
    </div>
  );
}
