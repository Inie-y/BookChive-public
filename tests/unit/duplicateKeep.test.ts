import { act, renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { useDuplicateKeep } from '../../design/screens/admin/duplicatesHooks'

const unit = (id: string) => ({ kind: 'file' as const, rep: { id, title: id } as any, books: [{ id } as any] })

describe('Dupes "Keep"', () => {
  it('hides the other copy at the click and trashes it only after the server answered', async () => {
    let answer!: (v: { adopted: string[] }) => void
    const onDelete = vi.fn()
    const { result } = renderHook(() => useDuplicateKeep(onDelete, () => new Promise(r => { answer = r })))
    act(() => { void result.current.keepOnly(unit('a'), unit('b')) })
    expect(result.current.removed.has('b')).toBe(true)
    expect(onDelete).not.toHaveBeenCalled()
    await act(async () => answer({ adopted: [] }))
    expect(onDelete).toHaveBeenCalledWith(['b'])
  })

  it('brings the pair back and trashes nothing when moving the data fails', async () => {
    const onDelete = vi.fn()
    const { result } = renderHook(() => useDuplicateKeep(onDelete, () => Promise.reject(new Error('busy'))))
    await act(async () => { await result.current.keepAndFill(unit('a'), unit('b')) })
    expect(result.current.removed.has('b')).toBe(false)
    expect(result.current.notice).toBe('Failed: b: busy')
    expect(onDelete).not.toHaveBeenCalled()
  })
})
