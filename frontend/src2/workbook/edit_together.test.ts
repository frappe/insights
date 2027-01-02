import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'

// The server, as far as two people saving one document can tell: a row per
// document, and a save that is refused when it read an older one.
const server = vi.hoisted(() => ({
	rows: {} as Record<string, any>,
	version: 0,
	/** The document methods called, by name. */
	methods: [] as string[],
	/** What a save of one document does to another. */
	onSave: undefined as undefined | ((name: string) => void),
	store(name: string, changes: Record<string, any>) {
		const modified = `2026-01-01 10:00:${String(++server.version).padStart(2, '0')}`
		server.rows[name] = { ...server.rows[name], ...structuredClone(changes), modified }
	},
}))

vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<object>()),
	toast: { error: () => {}, success: () => {} },
	call: async (method: string, args: any) => {
		if (method === 'insights.api.get_doc') return structuredClone(server.rows[args.name])
		if (method === 'insights.api.save_doc') {
			if (args.modified !== server.rows[args.name].modified) {
				throw Object.assign(new Error('Outdated'), {
					exc_type: 'TimestampMismatchError',
					status: 417,
				})
			}
			server.store(args.name, args.changes)
			server.onSave?.(args.name)
			return structuredClone(server.rows[args.name])
		}
		if (method === 'insights.api.run_doc_method') server.methods.push(args.method)
		return { message: undefined }
	},
}))

// the SPA's router needs a browser's history, and nothing here navigates
vi.mock('../router', () => ({ default: {} }))
vi.stubGlobal('document', { cookie: '' })

import useChart from '../charts/chart'
import useDashboard from '../dashboard/dashboard'
import { dialogs } from '../helpers/confirm_dialog'
import { connectDocUpdates } from '../helpers/doc_updates'
import useQuery from '../query/query'

const events = new Map<string, (...args: any[]) => void>()
connectDocUpdates({
	connected: true,
	on: (event: string, listener: () => void) => events.set(event, listener),
	emit: () => {},
} as any)
const announce = (name: string) => {
	const { doctype, modified } = server.rows[name]
	events.get('doc_update')!({ doctype, name, modified })
}

const settled = () => new Promise((resolve) => setTimeout(resolve, 0))
/** Past the pause a history waits for before it takes an entry. */
const recorded = () => new Promise((resolve) => setTimeout(resolve, 600))

beforeEach(() => {
	server.onSave = undefined
	dialogs.value = []
})

describe('a chart someone else changed', () => {
	// @feature workbook.edit-together
	it('keeps the type and the config they saved, and undo does not take them back', async () => {
		server.store('chart-1', {
			doctype: 'Insights Chart v3',
			name: 'chart-1',
			title: 'Sales',
			description: '',
			chart_type: 'Table',
			config: {},
		})
		const chart = useChart('chart-1')
		await settled()
		const sorted = { order_by: [{ column: { column_name: 'month' }, direction: 'asc' }] }
		server.store('chart-1', { chart_type: 'Bar', config: sorted })

		chart.doc.description = 'Booked orders'
		await chart.save()
		const both = { chart_type: 'Bar', config: sorted, description: 'Booked orders' }
		expect(server.rows['chart-1']).toMatchObject(both)

		await recorded()
		chart.history.undo()
		await chart.save()
		expect(server.rows['chart-1']).toMatchObject(both)
	})

	// @feature charts.switch-type-keeps-config
	it('still fits the config when its author switches the type back before a save', async () => {
		server.store('chart-2', {
			doctype: 'Insights Chart v3',
			name: 'chart-2',
			chart_type: 'Bar',
			config: {},
		})
		const chart = useChart('chart-2')
		await settled()

		chart.doc.chart_type = 'Table'
		await nextTick()
		chart.doc.config.order_by = [{ column: { column_name: 'city' }, direction: 'asc' }] as any
		chart.doc.chart_type = 'Bar'
		await nextTick()
		expect(chart.doc.config.order_by).toEqual([])
	})
})

describe('a query someone else saves', () => {
	// @feature workbook.live-updates
	it('leaves a reader on the step they opened, unless the steps changed', async () => {
		const table = {
			type: 'source',
			table: { type: 'table', data_source: 'db', table_name: 'a' },
		}
		const limit = { type: 'limit', limit: 10 }
		server.store('query-1', {
			doctype: 'Insights Query v3',
			name: 'query-1',
			title: 'Orders',
			operations: [table, limit],
		})
		const query = useQuery('query-1')
		await settled()
		query.activeOperationIdx = 0

		server.store('query-1', { title: 'All orders' })
		announce('query-1')
		await settled()
		expect(query.doc.title).toBe('All orders')
		expect(query.activeOperationIdx).toBe(0)

		server.store('query-1', { operations: [table, limit, limit] })
		announce('query-1')
		await settled()
		expect(query.activeOperationIdx).toBe(2)
	})
})

describe('a dashboard its author edits', () => {
	const cell = (chart: string, reading: string, x: number) => ({
		type: 'chart',
		chart,
		reading,
		layout: { i: reading, x, y: 0, w: 4, h: 3 },
	})
	const text = (y: number) => ({
		type: 'text',
		text: 'Note',
		layout: { i: 'text', x: 0, y, w: 4, h: 3 },
	})
	const reading = (measure_name: string) => ({
		id: measure_name,
		column_name: measure_name,
		measure_name,
		aggregation: 'sum',
	})

	/** A dashboard with one Number chart and a text cell, both open. */
	async function opened(name: string) {
		const kpis = `${name}-kpis`
		server.store(kpis, {
			doctype: 'Insights Chart v3',
			name: kpis,
			chart_type: 'Number',
			config: { number_columns: [reading('orders')] },
		})
		server.store(name, {
			doctype: 'Insights Dashboard v3',
			name,
			title: 'Sales',
			items: [cell(kpis, 'orders', 0), text(3)],
		})
		// `keep_reading_cells` adds the cell of the new reading
		server.onSave = (saved) => {
			if (saved !== kpis) return
			server.store(name, { items: [...server.rows[name].items, cell(kpis, 'revenue', 4)] })
		}
		const dashboard = useDashboard(name)
		const chart = useChart(kpis)
		await settled()
		const addReading = async () => {
			const config = chart.doc.config as any
			config.number_columns = [reading('orders'), reading('revenue')]
			await chart.save()
			await settled()
		}
		return { dashboard, addReading }
	}

	// @feature workbook.edit-together
	it('takes the cells of a Number chart they saved without asking which grid to keep', async () => {
		const { dashboard, addReading } = await opened('dashboard-1')

		dashboard.editing = true
		dashboard.doc.items[0].layout!.y = 5
		await addReading()
		await dashboard.finishEditing()

		expect(dialogs.value).toEqual([])
		const saved = server.rows['dashboard-1'].items
		expect(saved).toHaveLength(3)
		expect(saved[0].layout.y).toBe(5)
	})

	// @feature workbook.edit-together
	it('is asked when someone else moved a cell before the Number chart was saved', async () => {
		const { dashboard, addReading } = await opened('dashboard-2')
		dashboard.editing = true
		dashboard.doc.items[0].layout!.y = 5
		const [kpi] = server.rows['dashboard-2'].items
		server.store('dashboard-2', { items: [kpi, text(9)] })

		await addReading()
		const done = dashboard.finishEditing()
		await settled()

		expect(dialogs.value).toHaveLength(1)
		dialogs.value[0].props!.secondaryAction.onClick()
		await done
		expect(dashboard.doc.items.find((item) => item.type === 'text')!.layout.y).toBe(9)
	})

	// @feature workbook.edit-together
	it('keeps a title typed just before a Number chart is saved', async () => {
		const { dashboard, addReading } = await opened('dashboard-3')

		dashboard.doc.title = 'Sales by month'
		await addReading()
		await dashboard.save()

		expect(server.rows['dashboard-3'].title).toBe('Sales by month')
		expect(dashboard.doc.items).toHaveLength(3)
	})

	// @feature workbook.live-updates
	it('does not count a view when it takes a change in', async () => {
		const { dashboard } = await opened('dashboard-4')
		server.methods = []

		server.store('dashboard-4', { title: 'Sales by month' })
		announce('dashboard-4')
		await settled()

		expect(dashboard.doc.title).toBe('Sales by month')
		expect(server.methods).not.toContain('track_view')
	})
})
