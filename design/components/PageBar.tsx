import React from "react";
import { IconBack } from "../icons";

export function PageBar({
  title,
  onBack,
  actions = null,
  children = null,
  className = "",
}: {
  title?: React.ReactNode;
  onBack?: () => void;
  actions?: React.ReactNode;
  children?: React.ReactNode;
  className?: string;
}) {
  const classes = ["page-bar", className].filter(Boolean).join(" ");

  return (
    <header className={classes}>
      {onBack && (
        <button className="icon-btn" onClick={onBack} aria-label="Back">
          <IconBack size={18} />
        </button>
      )}
      {children ?? (
        <>
          {title != null && <span className="page-bar__title">{title}</span>}
          {actions && <span className="page-bar__spacer" />}
          {actions}
        </>
      )}
    </header>
  );
}
