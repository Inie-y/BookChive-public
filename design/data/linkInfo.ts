// What a queued link is, read from its address alone (the PC may not have looked at it yet): which site, how much of it
// the link names, and whose page it is.
export interface LinkInfo { site: string; scope: string; handle: string }

type Rule = [RegExp, string]
const SITES: Array<[RegExp, string, Rule[]]> = [
  [/(^|\.)postype\.com$/, "Postype", [
    [/\/series\/\d+/, "Series: every post in it"], [/\/post\/\d+/, "One post"], [/^\/(?:profile\/)?(?:%40|@)?[^/]+\/?$/, "Author page: every post"]]],
  [/(^|\.)posty\.pe$/, "Postype", [[/./, "Short link"]]],
  [/(^|\.)joara\.com$/, "Joara", [[/^\/viewer/, "One chapter"], [/\/book\/\d+|book_?code=/i, "Book: every chapter"]]],
  [/(^|\.)dcinside\.com$/, "DCInside", [[/\/lists/, "Gallery: every post listed"], [/\/view|\/board\/[^/]+\/\d+/, "One post"]]],
  [/^(www\.)?(x|twitter)\.com$/, "X", [[/\/status\/\d+/, "A thread"], [/^\/[A-Za-z0-9_]+(\/(with_replies|media))?\/?$/, "Profile: their posts"]]],
  [/(^|\.)kakuyomu\.jp$/, "Kakuyomu", [[/\/episodes\/\d+/, "One episode"], [/^\/works\/\d+\/?$/, "Work: every episode"]]],
  [/(^|\.)lezhin\.com$/, "Lezhin", []],
  [/(^|\.)asianfanfics\.com$/, "AsianFanFics", []],
]

export function linkInfo(url: string): LinkInfo | null {
  let parsed: URL
  try { parsed = new URL(url) } catch { return null }
  const host = parsed.hostname.toLowerCase()
  const known = SITES.find(([re]) => re.test(host))
  if (!known) return { site: host.replace(/^www\./, ""), scope: "One page", handle: "" }
  const [, site, rules] = known
  const where = parsed.pathname + parsed.search
  const scope = rules.find(([re]) => re.test(re.source.startsWith("^") ? parsed.pathname : where))?.[1] || ""
  let handle = ""
  const at = decodeURIComponent(parsed.pathname).match(/^(?:\/[a-z]{2})?(?:\/profile)?\/@([^/]+)/)
  if (at) handle = `@${at[1]}`
  else if (site === "X") {
    const name = parsed.pathname.split("/")[1] || ""
    if (name && name !== "i") handle = `@${name}`
  } else if (site === "DCInside") handle = parsed.searchParams.get("id") || ""
  return { site, scope, handle }
}
