// An already saved link offers "Overwrite", behind a confirmation.
import { describe, expect, it } from "vitest"
import { isAlreadySaved } from "../../design/data/queuedOps"

const op = (result: string, status = "done", body = '{"url":"https://posty.pe/a"}') => ({ status, result, body })

describe("already saved links", () => {
  it("are the done ones the PC skipped because they are saved", () => {
    expect(isAlreadySaved(op('200 {"reason": "saved", "status": "skipped"}'))).toBe(true)
    expect(isAlreadySaved(op('200 {"reason": "blocked", "status": "skipped"}'))).toBe(false)
    expect(isAlreadySaved(op('200 {"status": "saved"}'))).toBe(false)
    expect(isAlreadySaved(op('200 {"reason": "saved"}', "failed"))).toBe(false)
    expect(isAlreadySaved(op('200 {"reason": "saved"}', "done", ""))).toBe(false)
  })
})
