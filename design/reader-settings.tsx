import { compactSpacing, setCompactSpacing } from "./data/compactSpacing";
import { IconClose } from "./icons"
﻿import React from "react"
import { Sheet } from "./components/Sheet"
import { ConfirmSheet } from "./components/ConfirmSheet"
import { Modal, ModalBody, ModalFoot } from "./components/Modal"
import { numericOptions, numKey } from "./components/SettingField"
import { SettingRow } from "./components/SettingRow"
import { AdultMark, tocLabel, cleanAdultLabel, threadCountLabel } from "./components/LibraryCommon"
// Each component manages its own local state and communicates via callbacks.

function CompactField() {
  const [value, setValue] = React.useState(compactSpacing);
  return <SettingRow label="Tight lists and comments" value={value} options={[["on", "On"], ["off", "Off"]]}
    onChange={v => { const next = v === "off" ? "off" : "on"; setCompactSpacing(next); setValue(next); }} />;
}

// ── Reading settings modal ────────────────────────────────────────────────────
function ReadingSettingsSheet({
  onClose,
  fontScale, setFontScale,
  pageMode, setPageMode,
  readerPad, setReaderPad,
  readerParaGap, setReaderParaGap,
  readerLineHeight, setReaderLineHeight,
  readerLetterSpacing, setReaderLetterSpacing,
  readerAlign, setReaderAlign,
  theme, setTheme,
  readerFont, setReaderFont,
}: any) {
  return (
    <Modal title="Reading" size="tall" onClose={onClose}>
      <ModalBody>
        <div className="settings-rows">
          <SettingRow label="Font size" value={numKey(fontScale)}
            options={numericOptions({ min: 0.82, max: 1.42, step: 0.08, anchor: 1, current: fontScale, format: n => `${Math.round(n * 100)}%` })}
            onChange={v => setFontScale(parseFloat(v))} />
          <SettingRow label="Layout" value={pageMode}
            options={[["scroll", "Scroll"], ["page", "Pages"]]}
            onChange={setPageMode} />
          <SettingRow label="Side margin" value={numKey(readerPad)}
            options={numericOptions({ min: 12, max: 96, step: 4, current: readerPad, format: n => `${n}px` })}
            onChange={v => setReaderPad?.(parseFloat(v))} />
          <SettingRow label="Paragraph gap" value={numKey(readerParaGap)}
            options={numericOptions({ min: 0.4, max: 2.4, step: 0.1, current: readerParaGap, format: n => n.toFixed(1) })}
            onChange={v => setReaderParaGap?.(parseFloat(v))} />
          <CompactField />
          <SettingRow label="Line height" value={numKey(readerLineHeight)}
            options={numericOptions({ min: 1.3, max: 2.4, step: 0.05, current: readerLineHeight, format: n => n.toFixed(2) })}
            onChange={v => setReaderLineHeight?.(parseFloat(v))} />
          <SettingRow label="Letter spacing" value={numKey(readerLetterSpacing)}
            options={numericOptions({ min: -0.05, max: 0.06, step: 0.005, current: readerLetterSpacing, format: n => n.toFixed(3) })}
            onChange={v => setReaderLetterSpacing?.(parseFloat(v))} />
          <SettingRow label="Text align" value={readerAlign || "left"}
            options={[["left", "Left"], ["justify", "Justify"]]}
            onChange={v => setReaderAlign?.(v)} />
          <SettingRow label="Theme" value={theme}
            options={[["light", "Light"], ["dark", "Dark"]]}
            onChange={setTheme} />
          <SettingRow label="Font" value={readerFont || "chirp"}
            options={[["chirp", "Chirp"], ["gothic", "Gothic"], ["serif", "Serif"], ["nanum", "Nanum"]]}
            onChange={setReaderFont} />
        </div>
      </ModalBody>
      <ModalFoot>
        <button type="button" className="btn btn--strong" onClick={onClose}>Done</button>
      </ModalFoot>
    </Modal>
  );
}

// ── TOC sheet ─────────────────────────────────────────────────────────────────
// Mobile bottom-sheet style TOC. Designed for mobile reader where the sidebar
// toc-panel is too wide. Wired in ArticleReader.tsx (mobile TOC).
function TocSheet({ book, total, idx, readChapters, lang, recentReads, setChapterIndex, deleteChapter, onClose }: any) {
  // Chapter-only: TocSheet only mounts inside ArticleReader, which reader
  // routing never opens for thread books (see LibraryCommon.tsx chapterLabel).
  const [chapterDeleteIdx, setChapterDeleteIdx] = React.useState<number | null>(null);
  const chapterDeleteTitle = chapterDeleteIdx == null ? "" : tocLabel(book, chapterDeleteIdx);
  return (
    <Sheet onClose={onClose}>
        <div className="sheet-head">
          <div>
            <div className="sheet-title">{book.title}</div>
            <div className="p p--soft p--sm sheet-sub">{book.author} · {threadCountLabel(book, lang)}</div>
          </div>
          <button className="icon-btn" onClick={onClose}><IconClose /></button>
        </div>

        {recentReads.filter((r: any) => r.book_id === book.id).length > 0 && (
          <div className="sheet-recent">
            {recentReads.filter((r: any) => r.book_id === book.id).slice(0, 3).map((entry: any) => (
              <button key={entry.id || `${entry.book_id}:${entry.chapter}`}
                className="sheet-recent-row"
                onClick={() => { setChapterIndex(entry.chapter || 0); onClose(); }}>
                <span>
                  <span className="sheet-recent-title">{entry.chapter_title}</span>
                  {entry.preview && <span className="sheet-recent-preview">{entry.preview}</span>}
                </span>
                <span className="tnum">{Math.round((entry.progress || 0) * 100)}%</span>
              </button>
            ))}
          </div>
        )}

        <ol className="sheet-toc">
          {Array.from({ length: total }, (_, i) => {
            const k = `${book.id}::${i}`;
            const read = readChapters.has(k);
            const cur  = i === idx;
            return (
              <li key={i} className="toc-item-row">
                <button className={`sheet-row ${cur ? "is-cur" : ""} ${read ? "is-read" : ""}`}
                  onClick={() => { setChapterIndex(i); onClose(); }}>
                  <span className="chapter-num tnum">{String(i+1).padStart(2,"0")}</span>
                  <span className="chapter-label">
                    {Boolean(book.chapters?.[i]?.adult || book.chapterAdult?.[i]) && <AdultMark small />}
                    {cleanAdultLabel(tocLabel(book, i))}
                  </span>
                  {read && <span className="chapter-read">Read</span>}
                  {cur && !read && <span className="chapter-read">Now</span>}
                </button>
                {deleteChapter && (
                  <button className="toc-del-btn"
                    title={"Delete chapter"}
                    onClick={e => {
                      e.stopPropagation();
                      setChapterDeleteIdx(i);
                    }}>
                    Delete
                  </button>
                )}
              </li>
            );
          })}
        </ol>
    <ConfirmSheet
      open={chapterDeleteIdx != null}
      title={"Delete chapter"}
      message={`Delete chapter "${chapterDeleteTitle}"?`}
      detail={"This will also remove it from the raw file. Server errors will be shown if the delete fails."}
      confirmLabel={"Delete"}
      cancelLabel={"Cancel"}
      onCancel={() => setChapterDeleteIdx(null)}
      onConfirm={() => {
        const target = chapterDeleteIdx;
        setChapterDeleteIdx(null);
        if (target != null) deleteChapter(target).then((ok: any) => ok && onClose());
      }}
    />
    </Sheet>
  );
}

export { ReadingSettingsSheet, TocSheet }

