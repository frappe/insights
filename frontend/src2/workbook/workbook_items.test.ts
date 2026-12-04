import { describe, expect, it, vi } from 'vitest'
import { duplicateWorkbookItem } from './workbook_items'

// The server copies the item as it is stored, so an edit still waiting for its
// autosave reaches the copy only if it is saved first.

vi.mock('frappe-ui', async (original) => ({
	...(await original<typeof import('frappe-ui')>()),
	toast: { success: () => {} },
}))
vi.mock('../router', () => ({ default: { push: () => {} } }))
vi.mock('./workbook', () => ({ default: () => ({ load: () => {} }) }))

type State = { isdirty: boolean; read_only?: boolean; saves?: boolean[] }

// `saves` says, save by save, whether the item is still dirty after it
function item(state: State) {
	const sent: string[] = []
	const saves = [...(state.saves || [false])]
	const it = {
		sent,
		isloaded: true,
		isdirty: state.isdirty,
		doc: { name: 'q-1', title: 'Sales', workbook: 'wb-1', read_only: state.read_only },
		save: () => {
			sent.push('save')
			it.isdirty = saves.shift() ?? it.isdirty
			return Promise.resolve()
		},
		call: (method: string) => {
			sent.push(method)
			return Promise.resolve('q-2')
		},
	}
	return it
}

describe('duplicating a workbook item', () => {
	// @feature query.duplicate charts.duplicate dashboard.duplicate
	it('saves an edit still waiting for autosave before the server copies the item', async () => {
		const edited = item({ isdirty: true })
		await duplicateWorkbookItem(edited, 'query')
		expect(edited.sent).toEqual(['save', 'duplicate'])

		const saved = item({ isdirty: false })
		await duplicateWorkbookItem(saved, 'chart')
		expect(saved.sent).toEqual(['duplicate'])

		// a reader's edits are never saved: the server would refuse them
		const read = item({ isdirty: true, read_only: true })
		await duplicateWorkbookItem(read, 'dashboard')
		expect(read.sent).toEqual(['duplicate'])
	})

	// @feature query.duplicate charts.duplicate dashboard.duplicate
	it('sends an edit made during a save in flight, and copies nothing while an edit stays unsaved', async () => {
		// the first save only waited for the one in flight
		const during = item({ isdirty: true, saves: [true, false] })
		await duplicateWorkbookItem(during, 'query')
		expect(during.sent).toEqual(['save', 'save', 'duplicate'])

		const failing = item({ isdirty: true, saves: [true, true] })
		await duplicateWorkbookItem(failing, 'chart')
		expect(failing.sent).toEqual(['save', 'save'])
	})
})
