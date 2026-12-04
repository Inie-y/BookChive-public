interface Props {
  seriesTitle: string
  draftTitle?: string
  onDraftTitleChange?: (v: string) => void
  displaySub: string
  draftSubtitle?: string
  onDraftSubtitleChange?: (v: string) => void
  allTags: string[]
  draftTags?: string
  onDraftTagsChange?: (v: string) => void
}

// The title/subtitle/tags edit form shown in place of the normal title
// block when ArticleHeader is in editMode. Split out because it is a
// self-contained alternate UI, not because it shares logic with the
// display path.
export function ArticleHeaderEditForm({
  seriesTitle, draftTitle, onDraftTitleChange,
  displaySub, draftSubtitle, onDraftSubtitleChange,
  allTags, draftTags, onDraftTagsChange,
}: Props) {
  return (
    <div className="read-meta-edit">
      <label className="read-meta-edit__label">{"Title"}</label>
      <input
        className="read-meta-edit__input read-meta-edit__input--title"
        value={draftTitle ?? seriesTitle}
        onChange={e => onDraftTitleChange?.(e.target.value)}
        placeholder={"Book title"}
      />
      <label className="read-meta-edit__label">{"Subtitle"}</label>
      <input
        className="read-meta-edit__input"
        value={draftSubtitle ?? displaySub}
        onChange={e => onDraftSubtitleChange?.(e.target.value)}
        placeholder={"Subtitle (optional)"}
      />
      <label className="read-meta-edit__label">
        {"Tags (comma-separated)"}
      </label>
      <input
        className="read-meta-edit__input"
        value={draftTags ?? allTags.join(", ")}
        onChange={e => onDraftTagsChange?.(e.target.value)}
        placeholder={"completed, fandom, ..."}
      />
    </div>
  )
}
