/**
 * annotationClient.ts — pure API calls for annotations, overrides, and reader state.
 * No React, no state. Imported by useAnnotations.ts.
 */
import { writeAnnotation, type AnnotationKind, type WriteResult } from "./annotationOutbox";

export function apiSaveReaderState(grouped: Record<string, number[]>) {
  return fetch("/reader/api/state", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ readChapters: grouped }),
  }).catch(() => {});
}

export function apiPatchOverride(bookId: string, patch: Record<string, unknown>) {
  return fetch(`/api/overrides/${encodeURIComponent(bookId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  }).then(r => r.ok ? r : Promise.reject(r));
}

// Both resolve to what the server said ({ok, status}; status 0 = offline). A write the server did not accept is kept in
// the outbox (annotationOutbox.ts) and shown/re-sent later instead of being forgotten.
export function apiPostAnnotation(bookId: string, kind: string, entry: any): Promise<WriteResult> {
  return writeAnnotation({ op: "post", bookId, kind: kind as AnnotationKind, id: String(entry?.id ?? ""), entry });
}

export function apiDeleteAnnotation(bookId: string, kind: string, id: string): Promise<WriteResult> {
  return writeAnnotation({ op: "delete", bookId, kind: kind as AnnotationKind, id });
}
