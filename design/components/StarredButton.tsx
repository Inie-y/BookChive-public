import React from "react"
import { IconBookmark, IconBookmarkFill } from "../icons"

interface StarredButtonProps {
  starred: boolean
  className?: string
  ariaLabel?: string
  onToggle?: () => void
  /** a bookmark icon (the filled one sweeps in on toggle) instead of the "Mark" / "Marked" text */
  icon?: boolean
}

export function StarredButton({
  starred,
  className = "",
  ariaLabel,
  onToggle,
  icon = false,
}: StarredButtonProps) {
  const [draining, setDraining] = React.useState(false)
  const timerRef = React.useRef<ReturnType<typeof setTimeout> | null>(null)

  React.useEffect(() => {
    if (starred) setDraining(false)
  }, [starred])

  React.useEffect(() => () => {
    if (timerRef.current) clearTimeout(timerRef.current)
  }, [])

  function handleClick(e: React.MouseEvent<HTMLButtonElement>) {
    e.stopPropagation()
    if (starred) {
      setDraining(true)
      if (timerRef.current) clearTimeout(timerRef.current)
      timerRef.current = setTimeout(() => setDraining(false), 360)
    }
    onToggle?.()
  }

  const active = starred || draining
  const classes = [
    "starred-button",
    icon ? "starred-button--star" : "",
    className,
    active ? "is-on is-on--heart" : "",
    draining ? "is-draining" : "",
  ].filter(Boolean).join(" ")

  return (
    <button className={classes} aria-label={ariaLabel} onClick={handleClick}>
      {icon
        ? (
          <span className="starred-button__icon">
            <IconBookmark size={16} className="starred-button__outline" />
            <IconBookmarkFill size={16} className="starred-button__fill" />
          </span>
        )
        : (starred ? "Marked" : "Mark")}
    </button>
  )
}
