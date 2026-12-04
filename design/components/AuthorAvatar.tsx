import { useState } from "react"

type AuthorLike = {
  author?: string;
  displayName?: string;
  authorAvatar?: string;
};

function avatarSrc(author: AuthorLike | null | undefined, explicitSrc = ""): string {
  return String(explicitSrc || author?.authorAvatar || "");
}

function avatarName(author: AuthorLike | null | undefined, explicitName = ""): string {
  return String(explicitName || author?.displayName || author?.author || "");
}

// First letter or digit of the name (skips leading brackets, spaces, symbols, emoji);
// "" when the name has none.
function avatarInitial(name: string): string {
  const m = name.match(/[\p{L}\p{N}]/u);
  return m ? m[0].toUpperCase() : "";
}

export function AuthorAvatar({
  author,
  src = "",
  name = "",
  size = 36,
  className = "",
}: {
  author?: AuthorLike;
  src?: string;
  name?: string;
  size?: 20 | 28 | 36 | 48 | 56 | 64 | 72;
  className?: string;
}) {
  const resolvedSrc = avatarSrc(author, src);
  const resolvedName = avatarName(author, name);
  const classes = ["author-avatar", `author-avatar--${size}`, className].filter(Boolean).join(" ");
  const [imgFailed, setImgFailed] = useState(false);
  const initial = avatarInitial(resolvedName);

  return (
    <span className={classes}>
      {resolvedSrc && !imgFailed ? (
        <img
          src={resolvedSrc}
          alt={resolvedName}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setImgFailed(true)}
        />
      ) : initial ? (
        <span className="author-avatar__initial" aria-hidden="true">{initial}</span>
      ) : null}
    </span>
  );
}
