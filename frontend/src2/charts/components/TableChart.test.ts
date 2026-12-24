import { describe, expect, it } from 'vitest'
import { createSSRApp, h, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import TableChart from './TableChart.vue'
import { tableFindKey, type TableChartProps } from '../adapter/table'

// A Table is rendered outside a chart surface too: a drill level whose answer holds
// no numeric column falls back to a grid, and the dialog that renders it is
// `ChartBody`'s sibling, so nothing a surface provides is there.

const props: TableChartProps = {
	columns: [
		{ name: 'region', type: 'String' },
		{ name: 'order_date', type: 'Date' },
	],
	rows: [{ region: 'north', order_date: '2024-01-01' }],
	sortOrder: {},
}

describe('a grid rendered outside a chart surface', () => {
	// @feature charts.table-renders-outside-dashboard
	it('renders its rows instead of throwing', async () => {
		const app = createSSRApp({ render: () => h(TableChart, props) })
		// the app registers frappe-ui's components globally; this render is one
		// component and does not need them resolved
		app.config.warnHandler = () => {}
		expect(await renderToString(app)).toContain('north')
	})
})

describe('a Total row the server ran', () => {
	const averages: TableChartProps = {
		columns: [
			{ name: 'region', type: 'String' },
			{ name: 'Average', type: 'Decimal' },
		],
		rows: [
			{ region: 'north', Average: 90 },
			{ region: 'south', Average: 20 },
		],
		sortOrder: {},
		showColumnTotals: true,
		totals: { Average: 37.5 },
		nonAdditiveColumns: ['Average'],
	}

	// @feature charts.table-totals dashboard.card-find
	it('stands under every row, and is left out under the few a find keeps', async () => {
		const found = async (text: string) => {
			const app = createSSRApp({ render: () => h(TableChart, averages) })
			app.config.warnHandler = () => {}
			app.provide(tableFindKey, ref(text))
			return await renderToString(app)
		}

		expect(await found('')).toContain('37.5')
		expect(await found('north')).not.toContain('37.5')
	})
})
