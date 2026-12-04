// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"
import { ArticleHeaderMeta } from "../../design/screens/reader/article/ArticleHeaderMeta"

const URL_ = "https://www.hani.co.kr/arti/1.html"
const meta = (book: any, sourceLabel: string) => render(
  <ArticleHeaderMeta book={book} sourceUrl={URL_} sourceLabel={sourceLabel} dateStr="" views={0} />,
)

describe("the source of a book in the reader", () => {
  afterEach(cleanup)

  it("is one link named after the site", () => {
    const view = meta({ author: "a", sourceType: "web", sourceStatus: "ok" }, "한겨레")
    const link = view.container.querySelector("a.platform-tag-link") as HTMLAnchorElement
    expect(link.textContent).toBe("한겨레")
    expect(link.href).toBe(URL_)
    expect(view.container.querySelector(".reader-author-meta")!.textContent).toBe("한겨레")
  })

  it("tags a saved thread as X", () => {
    expect(meta({ author: "a", sourceType: "twitter_thread" }, "").container.querySelector("a")!.textContent).toBe("X")
  })

  it("falls back to the address, and keeps a platform's own tag beside its name", () => {
    expect(meta({ author: "a", sourceType: "web" }, "").container.querySelector("a")!.textContent).toBe("hani.co.kr")
    cleanup()
    const dc = meta({ author: "a", sourceType: "dcinside" }, "문학 갤러리").container.querySelector(".reader-author-meta")!
    expect(dc.textContent).toBe("DC·문학 갤러리")
  })
})
