import { describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'

// The document autosaves, so a value the server refuses must be removed from it.
// Otherwise the watcher resends the refused payload on every later edit, and no
// later edit reaches the server.

const answers: {
	get?: () => Promise<any>
	update?: (args: any) => Promise<any>
	call?: () => Promise<any>
} = {}
const toasted = vi.hoisted(() => [] as string[])
let inserted = 0

vi.mock('frappe-ui', async () => ({
	...((await vi.importActual('frappe-ui')) as object),
	call: (method: string, args: any) => {
		if (method === 'insights.api.get_doc') {
			if (answers.get) return answers.get()
			return Promise.resolve({
				doctype: 'Insights Chart v3',
				name: 'chart-1',
				owner: 'alice@test.com',
				title: 'Sales',
				visibility: 'Private',
			})
		}
		if (method === 'frappe.client.insert') {
			return Promise.resolve({ ...args.doc, name: `chart-${++inserted}` })
		}
		if (method === 'frappe.client.set_value') {
			return answers.update!(args)
		}
		if (method === 'insights.api.run_doc_method' && answers.call) {
			return answers.call()
		}
		return Promise.resolve({})
	},
	toast: { error: (message: string) => toasted.push(message) },
}))

import { dropShownRejection } from './index'
import useDocumentResource from './resource'

async function settled() {
	for (let i = 0; i < 12; i++) await nextTick()
}

/** How `frappeRequest` rejects when the server refuses a write. */
function refusal(exc_type = 'PermissionError', status = 403) {
	return Object.assign(new Error('You do not have permission'), { exc_type, status })
}

/** A write that never reached the server: offline, aborted, or a bench restart. */
function transportFailure() {
	return new TypeError('Failed to fetch')
}

async function autosavedChart() {
	const chart = useDocumentResource<any>('Insights Chart v3', 'chart-1', {
		initialDoc: { doctype: 'Insights Chart v3', name: 'chart-1', owner: '' },
		enableAutoSave: true,
		disableLocalStorage: true,
	})
	await settled()
	return chart
}

describe('a document the server refuses', () => {
	// @feature permissions.visibility
	it('takes back the refused value and keeps what the author typed since', async () => {
		let refuse!: (error: Error) => void
		answers.update = () => new Promise((_, reject) => (refuse = reject))
		const chart = await autosavedChart()

		chart.doc.visibility = 'Public'
		const saving = chart.save()
		await settled()
		// typed while the write was in flight, so the refused write did not include it
		chart.doc.title = 'Sales — Q4 rework'
		refuse(refusal())
		await expect(saving).rejects.toThrow()
		await settled()

		// the refused Visibility is removed, so the next write does not resend it
		expect(chart.doc.visibility).toBe('Private')
		expect(chart.doc.title).toBe('Sales — Q4 rework')
		expect(chart.isdirty).toBe(true)
	})

	// @feature workbook.save
	it('keeps every edit when the write never reached the server', async () => {
		answers.update = () => Promise.reject(transportFailure())
		const chart = await autosavedChart()

		chart.doc.title = 'Sales — Q4 rework'
		await expect(chart.save()).rejects.toThrow()
		await settled()

		// still dirty, so the next autosave sends it again
		expect(chart.doc.title).toBe('Sales — Q4 rework')
		expect(chart.isdirty).toBe(true)
	})

	// @feature alerts.condition
	it('keeps every edit on a document its author saves by hand', async () => {
		// `alert.ts` opens an alert without autosave; `InsightsAlert.validate`
		// refuses an invalid condition with a ValidationError
		answers.update = () => Promise.reject(refusal('ValidationError', 417))
		const alert = useDocumentResource<any>('Insights Alert', 'alert-1', {
			initialDoc: { doctype: 'Insights Alert', name: 'alert-1', owner: '' },
			enableAutoSave: false,
			disableLocalStorage: true,
		})
		await settled()

		alert.doc.title = 'Sales dropped'
		await expect(alert.save()).rejects.toThrow()
		await settled()

		expect(alert.doc.title).toBe('Sales dropped')
		expect(alert.isdirty).toBe(true)
	})
})

describe('a document the server will not hand over', () => {
	// @feature workbook.not-found
	it('keeps why, for the page to say in place of a toast', async () => {
		for (const [exc_type, status, failure] of [
			['DoesNotExistError', 404, 'notFound'],
			['PermissionError', 403, 'noAccess'],
			['OperationalError', 500, 'failed'],
		] as const) {
			toasted.length = 0
			answers.get = () =>
				Promise.reject(Object.assign(new Error('refused'), { exc_type, status }))
			const workbook = useDocumentResource<any>('Insights Workbook', 'wb-1', {
				initialDoc: { doctype: 'Insights Workbook', name: 'wb-1', owner: '' },
				disableLocalStorage: true,
				showsLoadFailure: true,
			})
			await settled()

			expect(workbook.loadFailure).toBe(failure)
			expect(workbook.pending).toBe(true)
			expect(toasted).toEqual([])
		}
		answers.get = undefined
	})
})

describe('two documents opened from one default', () => {
	// @feature workbook.add-items
	it('keep their own objects once both are inserted', async () => {
		// a shallow copy of one default, as `chart.ts` opens a new chart
		const EMPTY_CHART = { doctype: 'Insights Chart v3', name: '', owner: '', config: {} }
		const newChart = (name: string) =>
			useDocumentResource<any>('Insights Chart v3', name, {
				initialDoc: { ...EMPTY_CHART, name },
				disableLocalStorage: true,
			})
		const first = newChart('new-chart-a')
		const second = newChart('new-chart-b')
		await first.insert()
		await second.insert()

		first.doc.config.x_axis = { dimension: { column_name: 'status' } }

		expect(second.doc.config).toEqual({})
	})
})

describe('a doc method the server refuses', () => {
	// @feature workbook.refused-action
	it('shows the refusal as one toast and nothing else', async () => {
		const chart = await autosavedChart()
		toasted.length = 0
		answers.call = () => Promise.reject(refusal())

		const failure = await chart.call('duplicate').catch((e: unknown) => e)

		expect(toasted).toEqual(['You do not have permission'])
		// the caller's next step must not run, so it still rejects, and the page
		// drops the rejection instead of logging it as uncaught
		const event = { reason: failure, preventDefault: vi.fn() }
		dropShownRejection(event as unknown as PromiseRejectionEvent)
		expect(event.preventDefault).toHaveBeenCalled()
	})

	// @feature workbook.refused-action
	it('still reports a bug in the client as uncaught', async () => {
		const chart = await autosavedChart()
		answers.call = () => Promise.reject(new TypeError('Cannot read properties of undefined'))

		const failure = await chart.call('duplicate').catch((e: unknown) => e)

		const event = { reason: failure, preventDefault: vi.fn() }
		dropShownRejection(event as unknown as PromiseRejectionEvent)
		expect(event.preventDefault).not.toHaveBeenCalled()
	})
})
