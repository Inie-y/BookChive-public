import React from "react"

// The search box's placeholder: ONE thing taken from a book you rated 5 -- its title, its author or one of its tags --
// instead of the word "Search". Chosen once when the box appears, never swapped while you look at it.
export function hintFrom(books: any[]): string {
  const loved = books.filter(b => Number(b?.rating) >= 5 && String(b?.title || "").trim())
  if (!loved.length) return ""
  const book = loved[Math.floor(Math.random() * loved.length)]
  const tag = Array.isArray(book.tags) ? String(book.tags.find((t: any) => typeof t === "string" && t) || "") : ""
  const options = [String(book.title).trim(), String(book.author || "").trim(), tag && `#${tag}`].filter(Boolean)
  return options[Math.floor(Math.random() * options.length)] || ""
}

/** "" while no book has 5 stars; the caller then falls back to a plain word. */
export function useSearchHint(books: any[]): string {
  const [hint, setHint] = React.useState("")
  const ready = books.length > 0
  const chosen = React.useRef(false)
  React.useEffect(() => {
    if (!ready || chosen.current) return        // once per page, as soon as the library has loaded
    chosen.current = true
    setHint(hintFrom(books))
  }, [ready])
  return hint
}
