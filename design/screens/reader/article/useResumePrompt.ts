import React from "react"

interface UseResumePromptInput {
  book: any
  chapterIndex: number
  recentReads: any[]
  setChapterIndex: (i: number) => void
  /** True when the reader was opened at a specific spot (a saved highlight): never offer / jump to the last-read chapter. */
  suppress?: boolean
}

interface UseResumePromptResult {
  resumePrompt: { chapter: number; daysAgo: number } | null
  setResumePrompt: React.Dispatch<React.SetStateAction<{ chapter: number; daysAgo: number } | null>>
}

export function useResumePrompt({
  book, chapterIndex, recentReads, setChapterIndex, suppress = false,
}: UseResumePromptInput): UseResumePromptResult {
  const [resumePrompt, setResumePrompt] = React.useState<{ chapter: number; daysAgo: number } | null>(null)

  React.useEffect(() => {
    setResumePrompt(null)
    if (suppress || chapterIndex !== 0) return
    const entry = recentReads.find((r: any) => r.book_id === book.id && (r.chapter ?? 0) > 0)
    if (!entry?.last_read_at) return
    const daysAgo = Math.floor((Date.now() - new Date(entry.last_read_at).getTime()) / 86400000)
    if (daysAgo <= 0) setChapterIndex(entry.chapter)
    else setResumePrompt({ chapter: entry.chapter, daysAgo })
  }, [book.id]) // eslint-disable-line react-hooks/exhaustive-deps

  return { resumePrompt, setResumePrompt }
}
