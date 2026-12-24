import { describe, expect, it } from 'vitest'
import { runConfirm } from './run_confirm'

function dialog() {
	const seen: string[] = []
	return {
		seen,
		hide: () => seen.push('hide'),
		setLoading: (loading: boolean) => seen.push(loading ? 'loading' : 'idle'),
		setError: (error: unknown) =>
			seen.push(error ? `error: ${(error as Error).message}` : 'clear'),
	}
}

describe('confirming a dialog', () => {
	// @feature standard.duplicate
	it('stays open and loading until the work is done, then closes', async () => {
		let finish!: () => void
		const open = dialog()
		const running = runConfirm(() => new Promise<void>((resolve) => (finish = resolve)), open)

		await Promise.resolve()
		expect(open.seen).toEqual(['clear', 'loading'])

		finish()
		await running
		expect(open.seen).toEqual(['clear', 'loading', 'hide', 'idle'])
	})

	// @feature standard.duplicate
	it('shows the error in place when the work fails, and stays open', async () => {
		const open = dialog()
		await runConfirm(() => Promise.reject(new Error('Not permitted')), open)
		expect(open.seen).toEqual(['clear', 'loading', 'error: Not permitted', 'idle'])
	})

	// @feature standard.duplicate
	it('closes at once for work that is done when it returns', async () => {
		const open = dialog()
		await runConfirm(() => undefined, open)
		expect(open.seen).toEqual(['clear', 'hide', 'idle'])
	})
})
