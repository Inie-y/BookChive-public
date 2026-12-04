// Highlights and notes belong to a book: counted for the delete warning, dropped from screen state when it is deleted.

type Highlights = Record<string, any[]>;

const keyBelongsTo = (key: string, ids: Set<string>) => ids.has(key.split("::")[0]);

export function annotationCountOf(ids: string[], highlights: Highlights, notes: any[]): number {
  const set = new Set(ids);
  let n = 0;
  for (const [key, list] of Object.entries(highlights)) if (keyBelongsTo(key, set)) n += list.length;
  for (const note of notes) if (set.has(note.bookId)) n += 1;
  return n;
}

export function withoutBooks(ids: string[], highlights: Highlights, notes: any[]) {
  const set = new Set(ids);
  const kept: Highlights = {};
  for (const [key, list] of Object.entries(highlights)) if (!keyBelongsTo(key, set)) kept[key] = list;
  return { highlights: kept, notes: notes.filter(note => !set.has(note.bookId)) };
}

/** Sentence for the delete confirmation ("" when there is nothing to warn about). */
export function annotationDeleteNotice(count: number): string {
  if (count <= 0) return "";
  return `Its ${count} highlight${count === 1 ? "" : "s"} and note${count === 1 ? "" : "s"} are deleted with it (restoring it from the trash brings them back).`;
}
