// Which lines belong together on the page: list items, a comment's name and its replies, chat lines, quoted lines.
// Between two such lines the reader draws a small gap (setting "Tight lists and comments"), reader.css.
// "chat": a line of dialogue with its speaker in front ("지우 | …", "지민: …")
export type ParagraphKind = "bullet" | "author" | "comment" | "reply" | "chat" | "quote" | ""

const AUTHOR_CHARS = 60
const NUMBER = /^(?:\d{1,3}\s*[.)]\s*)?/.source
const NAME = /(?:익명(?:\s*\d+)?|익인\s*\d*|무명의\s*(?:더쿠|덕후)|ㅇㅇ)/.source

// a name standing alone on its line, optionally numbered, followed by a date column or "= 43덬":
// "1. 무명의 더쿠 | 24-12-14"
const ANONYMOUS = new RegExp(NUMBER + NAME + /(?:\s*\([^)]*\))?(?:\s*[|｜·=].*)?$/.source)
// the name and the comment on one line; the two spaces are where the bold name ended
const NAMED_COMMENT = new RegExp(NUMBER + NAME + /\s{2,}\S/.source)
const HANDLE = /(?:^|\s|\()@[A-Za-z0-9_]{3,20}(?=$|[\s)·|])/
const REPLY = /^(?:ㄴ|└|↳|☞)/
const BULLET = /^(?:[•·‣▪◦●○■□▶▷★☆※]|[-–]\s|\*\s|\d{1,3}[.)]\s)/
const CHAT = /^[^\s:：|｜"“'‘]{1,10}\s*[:：|｜]\s+\S/
const QUOTE = /^["“'‘「『]/

export function paragraphKind(text: string): ParagraphKind {
  const line = (text || "").replace(/\*\*/g, "").trim()
  if (!line) return ""
  // a name first: "1. 무명의 더쿠" is a comment's author, not a list item
  if (line.length <= AUTHOR_CHARS && (ANONYMOUS.test(line) || HANDLE.test(line))) return "author"
  if (REPLY.test(line)) return "reply"
  if (NAMED_COMMENT.test(line)) return "comment"
  if (CHAT.test(line)) return "chat"
  if (BULLET.test(line)) return "bullet"
  if (QUOTE.test(line)) return "quote"
  return ""
}

export const kindClass = (text: string): string => {
  const kind = paragraphKind(text)
  return kind ? `para-${kind}` : ""
}
