import React from "react"
import { IconStar, IconStarFill, IconStarHalf } from "./icons"

// Star rating component — 5 stars, half-step support.

function StarRating({ value, onChange, size = 18, readOnly = false, showText = false }: any) {
  // value can be float 0..5. Rounded to nearest 0.5 on click; clicking the left half
  // sets .5, right half sets full. If readonly, only render.
  function setFromEvent(idx: number, e: React.MouseEvent) {
    if (readOnly || !onChange) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const half = (e.clientX - rect.left) < rect.width / 2;
    const next = idx + (half ? 0.5 : 1);
    onChange(next === value ? 0 : next); // tap same → clear
  }

  return (
    <div className={`star-rating ${readOnly ? "is-readonly" : ""}`} role={readOnly ? undefined : "slider"} aria-valuenow={value || 0} aria-valuemin={0} aria-valuemax={5}>
      {[0,1,2,3,4].map(i => {
        const full = (value || 0) >= i + 1;
        const half = !full && (value || 0) >= i + 0.5;
        return (
          <button
            key={i}
            className="star-slot"
            onClick={(e) => setFromEvent(i, e)}
            tabIndex={readOnly ? -1 : 0}
            disabled={readOnly}
            aria-label={`${i+1} stars`}
          >
            {full
              ? <IconStarFill size={size} />
              : half
                ? <IconStarHalf size={size} />
                : <IconStar size={size} />}
          </button>
        );
      })}
      {showText && (
        <span className="star-value tnum">{value > 0 ? value.toFixed(1) : "—"}</span>
      )}
    </div>
  );
}

export { StarRating }
