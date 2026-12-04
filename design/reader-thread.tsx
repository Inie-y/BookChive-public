import { kindClass } from "./data/paragraphKind"
import { IconMore } from "./icons"
import React from "react"
import { isEnglishHeavyParagraph, parseBodyBlocks, renderHighlightedBlockText, subBlockIndex } from "./reader-utils"
import { GifVideo, LazyReaderImage, YoutubeCard, HighlightableImage, usePlayOnScreen, clipLongPress, savedClipClass, type MediaLongPress } from "./reader-media"
import { useLongPress } from "./hooks/useLongPress"
import { Popover } from "./components/Popover"
import type { AudioState } from "./hooks/useReaderAudio"
import { gifVideoFor, isGifPoster } from "./gifMedia"

// Twitter/thread view components

function formatTweetDate(iso: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return (iso || '').slice(0, 10);
  return d.toLocaleDateString('ko-KR', { year: 'numeric', month: 'short', day: 'numeric' });
}

const _gifMp4 = (url: string): string => gifVideoFor(url) ?? url;
const _isGifPoster = isGifPoster;

// Viewport-gated like GifVideo (plays on enter, pauses+rewinds on exit) --
// but keeps its own "auto-replay once, then click to replay" behavior, which
// GifVideo's plain infinite `loop` doesn't have. [Bug] used to `autoPlay`
// unconditionally with no IntersectionObserver, so every gif post in a thread
// kept decoding/playing regardless of scroll position (high RAM/CPU on
// gif-heavy threads) -- see thread-video-viewport-pause.test.tsx.
function TweetVideo({ src, poster, onOpen, onLongPress, highlights }: {
  src: string; poster?: string; onOpen?: (src: string) => void; onLongPress?: MediaLongPress | null; highlights?: any[];
}) {
  const hold = clipLongPress(onLongPress, src, poster);
  const press = useLongPress(hold);
  const saved = savedClipClass(highlights, src, poster);
  const [err, setErr] = React.useState(false);
  const [plays, setPlays] = React.useState(0);
  const ref = usePlayOnScreen(src);
  function handleEnded() {
    const n = plays + 1;
    setPlays(n);
    if (n < 2 && ref.current) ref.current.play();
  }
  function handleClick() { if (ref.current) { setPlays(0); ref.current.play(); } }
  if (err) {
    if (poster) return <LazyReaderImage className={`tweet-img${saved}`} src={poster} onLongPress={hold} />;
    return <div className="tweet-video-err">Could not load the video.</div>;
  }
  return (
    <video ref={ref} className={`tweet-gif-inline${hold ? " reader-img-pressable" : ""}${saved}`} src={src} poster={poster || undefined}
      muted playsInline
      onClick={handleClick} onEnded={handleEnded} onError={() => setErr(true)}
      onDoubleClick={onOpen ? (e) => { e.stopPropagation(); onOpen(src); } : undefined}
      {...press}
    />
  );
}

function TweetImageGrid({ urls, onSetLightboxSrc, onImageLongPress, highlights = [] }: {
  urls: string[];
  onSetLightboxSrc?: ((src: string) => void) | null;
  onImageLongPress?: MediaLongPress | null;
  highlights?: any[];
}) {
  const gifs = urls.filter(u => _isGifPoster(u));
  const imgs = urls.filter(u => !_isGifPoster(u));
  // up to four share a grid; more are pages to be read, so each gets the full width
  const size = imgs.length > 4 ? "many" : imgs.length;
  return (
    <>
      {imgs.length > 0 && (
        <div className={`tweet-gallery tweet-gallery-${size}`}>
          {imgs.map((url, i) => {
            const alreadySaved = highlights.some((h: any) => h.imageUrl === url)
            return (
              <div key={i} className={`tweet-gallery-cell${alreadySaved ? " is-saved" : ""}`}>
                <LazyReaderImage
                  src={url}
                  onOpen={onSetLightboxSrc ?? undefined}
                  onLongPress={onImageLongPress ? (rect) => onImageLongPress(url, rect) : undefined}
                />
              </div>
            )
          })}
        </div>
      )}
      {gifs.map((poster, i) => (
        <GifVideo key={i} src={_gifMp4(poster)} poster={poster} className="tweet-gif-inline" onOpen={onSetLightboxSrc ?? undefined}
          onLongPress={onImageLongPress} highlights={highlights} />
      ))}
    </>
  );
}

// A tweet with no Hangul / kana / Han characters is broken between words, never inside one (the article reader's "break anywhere"
// is for Korean); a mostly-English tweet with a few Korean words still counts (the article reader's own threshold).
const CJK_RE = /[぀-ヿ㄰-㆏㐀-鿿가-힯]/
function keepWordsWhole(text: string): boolean {
  return !CJK_RE.test(text || "") || isEnglishHeavyParagraph(text)
}

// The post a tweet quotes: who wrote it, its text and pictures, and the way to it on X.
function QuoteTweetCard({ quote, onOpenImage }: { quote: any; onOpenImage?: ((src: string) => void) | null }) {
  const images: string[] = quote.images || []
  return (
    <figure className="quote-tweet">
      <figcaption className="quote-tweet__who">
        <strong>{quote.name || quote.handle}</strong>
        {quote.handle && <span>{`@${quote.handle}`}</span>}
        {quote.date && <span>{formatTweetDate(quote.date)}</span>}
      </figcaption>
      {quote.text && <p className="quote-tweet__text">{quote.text}</p>}
      {images.length > 0 && <TweetImageGrid urls={images} onSetLightboxSrc={onOpenImage} />}
      {/^https:\/\/(x|twitter)\.com\//.test(quote.quotes || "") && (
        <a className="quote-tweet__link quote-tweet__link--below" href={quote.quotes} target="_blank" rel="noreferrer">
          This post quotes another one ↗
        </a>
      )}
      <a className="quote-tweet__link" href={quote.url} target="_blank" rel="noreferrer">Quoted post on X ↗</a>
    </figure>
  )
}

// Pure render of one parsed body block. `bi` is the block's index in the
// FULL flat blocks array for the whole thread (not reset per tweet) --
// splitWithHighlights()/data-block-index rely on it being globally unique
// to disambiguate duplicate-text highlights (see [Highlight Position P3]).
function renderTweetBlock(
  block: any, bi: number, highlights: any[],
  onSetLightboxSrc?: ((src: string) => void) | null,
  onImageLongPress?: MediaLongPress | null,
  audio?: AudioState,
) {
  if (block.type === 'gap') return <div key={bi} className="tweet-gap" />;
  if (block.type === 'quote-tweet') return <QuoteTweetCard key={bi} quote={block} onOpenImage={onSetLightboxSrc} />;
  if (block.type === 'yt-card') return <YoutubeCard key={bi} videoId={block.videoId ?? ''} url={block.url ?? ''} />;
  if (block.type === 'gallery') return <TweetImageGrid key={bi} urls={block.urls} onSetLightboxSrc={onSetLightboxSrc} onImageLongPress={onImageLongPress} highlights={highlights} />;
  if (block.type === 'image') {
    const alreadySaved = highlights.some((h: any) => h.imageUrl === block.url)
    return (
      <HighlightableImage
        key={bi}
        src={block.url}
        imgClassName="tweet-img"
        onOpen={onSetLightboxSrc ?? undefined}
        onImageLongPress={onImageLongPress}
        alreadySaved={alreadySaved}
      />
    );
  }
  if (block.type === 'video') return (
    <TweetVideo key={bi} src={block.src} poster={block.poster} onOpen={onSetLightboxSrc ?? undefined}
      onLongPress={onImageLongPress} highlights={highlights} />
  );

  // ── Text blocks (audio-aware, same pattern as BodyText.tsx's renderBlock) ──
  const isAudioActive = !!audio && bi === audio.currentAudioPara && audio.audioState !== "idle"
  const audioRef = audio ? (el: HTMLElement | null) => { audio.audioParagraphRefs.current[bi] = el } : undefined

  if (block.type === 'box') return (
    <blockquote key={bi} ref={audioRef} data-block-index={bi} className={`tweet-box${isAudioActive ? " audio-para-active" : ""}`}>{renderHighlightedBlockText(block.text, highlights, bi)}</blockquote>
  );
  if (block.type === 'callout') return (
    <blockquote key={bi} ref={audioRef} data-block-index={bi} className={`tweet-callout${isAudioActive ? " audio-para-active" : ""}`}>{renderHighlightedBlockText(block.text, highlights, bi)}</blockquote>
  );
  if (block.type === 'pullquote') return (
    <blockquote key={bi} ref={audioRef} data-block-index={bi} className={`tweet-pullquote${isAudioActive ? " audio-para-active" : ""}`}>{renderHighlightedBlockText(block.text, highlights, bi)}</blockquote>
  );
  // Each ㄴ item shares this block's flat `bi` from parseBodyBlocks (they're
  // all one `{ type: 'replies', items: [...] }` block, not one block each) --
  // without a per-item sub-index, every item reports the SAME data-block-index,
  // so allBlockIndices() sees duplicates and computeHighlightBlockIndices()'s
  // position-anchoring can never engage for content inside a multi-item
  // replies block (see [Highlight Position P5]). subBlockIndex() keeps it a
  // fraction strictly between this bi and the next real block's.
  //
  // [UX, 사용자 제보] Renders as a plain paragraph (same as 'para'), not a
  // distinct reply-styled group -- see BodyText.tsx's matching change for
  // why: only a comment's ㄴ-prefixed header line ever gets grouped this
  // way, its own body text is a separate un-prefixed block, so styling just
  // the header differently from its own body read as broken, not clearer.
  if (block.type === 'replies') return (
    <React.Fragment key={bi}>
      {(block.items ?? []).map((r: any, ri: number) => {
        const itemBi = subBlockIndex(bi, ri)
        return <p key={ri} data-block-index={itemBi} className={`tweet-para ${kindClass(r.text)}${keepWordsWhole(r.text) ? " reader-para--en-heavy" : ""}`}>{renderHighlightedBlockText(r.text, highlights, itemBi)}</p>
      })}
    </React.Fragment>
  );
  return <p key={bi} ref={audioRef} data-block-index={bi} className={`tweet-para ${kindClass(block.text)}${keepWordsWhole(block.text) ? " reader-para--en-heavy" : ""}${isAudioActive ? " audio-para-active" : ""}`}>{renderHighlightedBlockText(block.text, highlights, bi)}</p>;
}

interface TweetCardRowProps {
  tweetIdx: number;
  tweetId: string;
  tweetCount: number;
  date: string;
  items: { block: any; bi: number }[];
  highlights: any[];
  onAddNote?: (() => void) | null;
  onDeleteTweet?: (() => void) | null;
  onImageLongPress?: MediaLongPress | null;
  onSetLightboxSrc?: ((src: string) => void) | null;
  audio?: AudioState;
}

// One addressable card per tweet -- `data-tweet-idx` is real per row (used
// by ThreadReader's selection/highlight handling and by the "..." menu
// below), unlike the old single whole-thread card where it was pinned to 0.
function TweetCardRow({ tweetIdx, tweetId, tweetCount, date, items, highlights, onAddNote = null, onDeleteTweet = null, onImageLongPress = null, onSetLightboxSrc = null, audio }: TweetCardRowProps) {
  // Matching preference, migration step ④ (see DEVLOG [UX]
  // tweetIdx-is-positional-not-stable): a highlight's `.tweetId` (stable,
  // set by ThreadReader's selection handler from this row's own
  // data-tweet-id) is authoritative when present -- survives a tweet delete
  // shifting tweetIdx out from under it. Highlights saved before this field
  // existed (or with no tweetId available at selection time) fall back to
  // the old `.chapter === tweetIdx` positional match; `chapter == null`
  // (legacy data / unit-test fixtures predating per-tweet cards, or image
  // highlights which never set .chapter) is shown on every row, matching
  // the old single-card behavior.
  const rowHighlights = highlights.filter((h: any) =>
    h.tweetId != null ? h.tweetId === tweetId : (h.chapter == null || h.chapter === tweetIdx)
  );

  return (
    <div className="tweet-card" data-tweet-idx={tweetIdx} data-tweet-id={tweetId || undefined}>
      <div className="tweet-divider">
        <span className="tweet-divider__num tnum">
          {tweetIdx + 1}/{tweetCount}
          {date && <span className="tweet-divider__date">{` · ${formatTweetDate(date)}`}</span>}
        </span>
        {(onAddNote || onDeleteTweet) && (
          <Popover
            label="More"
            align="end"
            variant="menu"
            renderTrigger={p => (
              <button {...p} className="tweet-card-more-btn" aria-label="More">
                <IconMore size={14} />
              </button>
            )}
          >
            {close => (
              <>
                {onAddNote && (
                  <button className="dropdown__item" role="menuitem"
                    onClick={() => { close(); onAddNote(); }}>
                    <span>Add note</span>
                  </button>
                )}
                {onDeleteTweet && (
                  <button className="dropdown__item dropdown__item--danger" role="menuitem"
                    onClick={() => { close(); onDeleteTweet(); }}>
                    <span>Delete</span>
                  </button>
                )}
              </>
            )}
          </Popover>
        )}
      </div>
      {items.map(({ block, bi }) => renderTweetBlock(block, bi, rowHighlights, onSetLightboxSrc, onImageLongPress, audio))}
    </div>
  );
}

interface TweetCardProps {
  body: string;
  bookId: string;
  imageBase: string;
  date?: string;
  tweetId?: string;
  highlights?: any[];
  onAddNote?: ((tweetIdx: number) => void) | null;
  onDeleteTweet?: ((tweetIdx: number) => void) | null;
  onImageLongPress?: MediaLongPress | null;
  onSetLightboxSrc?: ((src: string) => void) | null;
  audio?: AudioState;
}

export function TweetCard({ body, bookId, imageBase, date = '', tweetId = '', highlights = [], onAddNote = null, onDeleteTweet = null, onImageLongPress = null, onSetLightboxSrc = null, audio }: TweetCardProps) {
  const blocks = parseBodyBlocks(body || '', bookId, imageBase);
  // hr blocks = tweet boundaries; total tweets = 1 + number of hr dividers
  const tweetCount = 1 + blocks.filter(b => b.type === 'hr').length;

  // Group the flat block list into one entry per tweet at `hr` boundaries.
  // Each block keeps its original global `bi` (see renderTweetBlock above).
  // tweetId: step ③ of the tweetIdx-is-positional-not-stable migration (see
  // DEVLOG [UX] TODO) -- carried alongside tweetIdx so a future step can key
  // highlights/notes by it instead. Not consumed anywhere yet.
  const groups: { tweetIdx: number; tweetId: string; date: string; items: { block: any; bi: number }[] }[] = [{ tweetIdx: 0, tweetId, date, items: [] }];
  blocks.forEach((block, bi) => {
    if (block.type === 'hr') {
      groups.push({ tweetIdx: groups.length, tweetId: (block as any).tweetId || '', date: block.date || '', items: [] });
      return;
    }
    groups[groups.length - 1].items.push({ block, bi });
  });

  return (
    <>
      {groups.map(group => {
        return (
          <TweetCardRow
            key={group.tweetIdx}
            tweetIdx={group.tweetIdx}
            tweetId={group.tweetId}
            tweetCount={tweetCount}
            date={group.date}
            items={group.items}
            highlights={highlights}
            onAddNote={onAddNote ? () => onAddNote(group.tweetIdx) : null}
            // the server keeps a thread's only tweet: that one goes with the whole thread (top menu)
            onDeleteTweet={onDeleteTweet && tweetCount > 1 ? () => onDeleteTweet(group.tweetIdx) : null}
            onImageLongPress={onImageLongPress}
            onSetLightboxSrc={onSetLightboxSrc}
            audio={audio}
          />
        );
      })}
    </>
  );
}