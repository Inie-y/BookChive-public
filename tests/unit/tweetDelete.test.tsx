import { render, screen, fireEvent, cleanup } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { ReaderOverlays } from "../../design/screens/reader/shared/ReaderOverlays"
import { TweetCard } from "../../design/reader-thread"

afterEach(cleanup)

const noop = () => {}
// jsdom has no matchMedia; the highlight hover popup asks it for a mouse
window.matchMedia ??= (() => ({ matches: false })) as any

describe("deleting one tweet", () => {
  it("passes the tweet's position to the delete call, which already knows the book", () => {
    const deleteTweet = vi.fn(() => Promise.resolve(true))
    const props: any = {
      bookId: "threads:someone:1", idx: 0,
      selBar: null, hlTarget: null, noteSheet: null, settingsOpen: false, lightboxSrc: null,
      setLightboxSrc: noop, setSettingsOpen: noop,
      tweetDeleteIdx: 1, setTweetDeleteIdx: noop, setDeletingTweet: noop, deleteTweet,
    }
    render(<ReaderOverlays {...props} />)
    fireEvent.click(screen.getByRole("button", { name: "Delete" }))
    expect(deleteTweet.mock.calls).toEqual([[1]])
  })

  it("is offered on each tweet of a thread", () => {
    const onDeleteTweet = vi.fn()
    render(<TweetCard body={"first\n\n---\n\nsecond"} bookId="threads:someone:1" imageBase="" onDeleteTweet={onDeleteTweet} />)
    const menus = screen.queryAllByRole("button", { name: "More" })
    expect(menus.length).toBeGreaterThan(0)
    fireEvent.click(menus[menus.length - 1])
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }))
    expect(onDeleteTweet).toHaveBeenCalledWith(menus.length - 1)
  })

  it("is not offered on a thread's only tweet", () => {
    render(<TweetCard body="only" bookId="threads:someone:1" imageBase="" onDeleteTweet={vi.fn()} />)
    expect(screen.queryByRole("button", { name: "More" })).toBeNull()
  })
})
