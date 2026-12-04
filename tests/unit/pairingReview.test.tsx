import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { PairingReview } from '../../design/screens/admin/components/PairingReview'

const candidates = [{ key: 'ab', forms: ['AB', 'BA'], authors: 2, books: 4, status: 'pending' }]
const reply = (ok: boolean, body: unknown) => ({ ok, status: ok ? 200 : 500, json: async () => body })

describe('PairingReview', () => {
  it('adds a waiting pairing and moves it to the used list', async () => {
    const fetch = vi.fn().mockResolvedValue(reply(true, { candidates }))
    vi.stubGlobal('fetch', fetch)
    render(<PairingReview />)
    fireEvent.click(await screen.findByText('New pairings (1)'))
    fireEvent.click(screen.getByText('Add'))
    await waitFor(() => expect(screen.getByText('Learned pairings (1)')).toBeTruthy())
    expect(fetch).toHaveBeenLastCalledWith('/api/pairings/ab', expect.objectContaining({ body: '{"decision":"approved"}' }))
    vi.unstubAllGlobals()
  })

  it('puts the row back when the request fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(reply(true, { candidates })).mockResolvedValue(reply(false, { error: 'no' })))
    const toast = vi.fn()
    render(<PairingReview setToast={toast} />)
    fireEvent.click(await screen.findByText('New pairings (1)'))
    fireEvent.click(screen.getByText('Skip'))
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Failed: no'))
    expect(screen.getByText('New pairings (1)')).toBeTruthy()
    vi.unstubAllGlobals()
  })
})
