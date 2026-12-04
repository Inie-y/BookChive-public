import { ArticleReader } from "./article/ArticleReader"
import { ThreadReader } from "./thread/ThreadReader"
import { LinkCardLibraryContext } from "./shared/LinkCard"

function ReaderScreen(props: any) {
  const { book } = props
  const isThread = book?.content_type === 'thread' || book?.sourceType === 'twitter_thread'
  // keyed: moving to another thread of a series starts it fresh, from the top
  const library = { books: props.libraryBooks ?? [], openBook: props.openBook }
  return (
    <LinkCardLibraryContext.Provider value={library}>
      {isThread ? <ThreadReader key={book.id} {...props} /> : <ArticleReader {...props} />}
    </LinkCardLibraryContext.Provider>
  )
}

export { ReaderScreen }
