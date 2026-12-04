import { IconLibrary, IconNotes, IconSearch, IconSliders } from "../icons"
import { appBridge } from "../data/nativeSpeech"

// The Android app's way between the three sections, one tap each (user, 2026-12-01: the header menu took two). A browser, on a
// phone too, keeps the header's menu; the reader, the editor and the full search page have the whole screen to themselves.
const SECTIONS = [
  { id: "library", label: "Library", Icon: IconLibrary },
  { id: "notes", label: "Notes", Icon: IconNotes },
  { id: "management", label: "Manage", Icon: IconSliders },
]
const WITHOUT_BAR = new Set(["reader", "edit", "search"])

export function hasBottomNav(screen: string): boolean {
  return !!appBridge() && !WITHOUT_BAR.has(screen)
}

export function BottomNav({ section, onNav, onSearch }: { section: string; onNav: (screen: string) => void; onSearch: () => void }) {
  const item = ({ id, label, Icon }: (typeof SECTIONS)[number]) => (
    <button key={id} type="button" className={`bottom-nav__item${id === section ? " is-active" : ""}`}
      aria-current={id === section ? "page" : undefined} onClick={() => onNav(id)}>
      <Icon size={20} />
      <span>{label}</span>
    </button>
  )
  return (
    <nav className="bottom-nav" aria-label="Sections">
      {item(SECTIONS[0])}
      {/* Search is not a section: it opens the search bar in the header (it used to be a button there) */}
      <button type="button" className="bottom-nav__item" onClick={onSearch}>
        <IconSearch size={20} />
        <span>Search</span>
      </button>
      {SECTIONS.slice(1).map(item)}
    </nav>
  )
}
