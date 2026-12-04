import React from "react"

type Props = React.ButtonHTMLAttributes<HTMLButtonElement> & { tone?: "default" | "danger" | "primary" }

const TONE_CLASS = { default: "", danger: " action-btn--danger", primary: " action-btn--primary" }

/** The flat text button of the reader (panels, sheets, banners). A tone changes colour only, never size or weight. */
export function ActionBtn({ tone = "default", className, type = "button", ...rest }: Props) {
  return <button type={type} className={`action-btn${TONE_CLASS[tone]}${className ? ` ${className}` : ""}`} {...rest} />
}
