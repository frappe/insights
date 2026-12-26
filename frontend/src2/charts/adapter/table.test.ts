import { describe, expect, it } from 'vitest'
import TableChart from '../components/TableChart.vue'
import { tableChart, loadedComponent, type TableChartSpec } from './fixtures'
import { adaptChart } from './index'
import type { ChartAdapterInput } from './types'

// A Table has no plot, so what is asserted here is the table it is handed: the
// rows, the affordances, and which of them the surface may show at all.

function adapt(input: ChartAdapterInput) {
	const filler = adaptChart(input)
	if (!filler) throw new Error('the adapter rendered nothing for this Chart')
	return filler
}

const propsOf = (spec: TableChartSpec) => adapt(tableChart(spec)).props

describe('the grid', () => {
	// @feature charts.type-table
	it('renders the result as it stands, formatted for reading', async () => {
		const input = tableChart({ rows: ['region'], values: ['revenue'] })
		const { component, props } = adapt(input)

		expect(await loadedComponent(component)).toBe(TableChart)
		expect(props.columns).toBe(input.result.columns)
		expect(props.rows).toBe(input.result.formattedRows)
	})

	// @feature charts.table-rows-columns-values
	it('takes a pivot as the columns the server sent back', () => {
		// The pivot happens in SQL, so a split value reaches the table as a column
		// like any other. Nothing here re-shapes the rows.
		const props = propsOf({
			rows: ['category'],
			pivot: { dimension: 'department', into: ['Men', 'Women'] },
			values: ['revenue'],
		})
		expect(props.columns.map((column: any) => column.name)).toEqual([
			'category',
			'Men',
			'Women',
		])
	})

	// @feature charts.type-table
	it('renders nothing until the result holds a column', () => {
		const input = tableChart({ values: ['revenue'] })
		expect(adaptChart({ ...input, result: { ...input.result, columns: [] } })).toBeUndefined()
	})
})

describe('what the author put on the table', () => {
	// @feature charts.table-totals charts.table-column-width charts.table-wrap-text charts.table-pin-column charts.table-color-scale
	it('asks for the totals and the reading options it was set', () => {
		const props = propsOf({
			rows: ['category'],
			values: ['revenue'],
			rowTotals: true,
			columnTotals: true,
			compactNumbers: true,
			colorScale: true,
			stickyColumns: ['category'],
			columnWidths: { category: 240 },
			textWrap: { category: true },
		})

		expect(props.showRowTotals).toBe(true)
		expect(props.showColumnTotals).toBe(true)
		expect(props.numberFormat).toEqual({ shorten: true })
		expect(props.enableColorScale).toBe(true)
		expect(props.stickyColumns).toEqual(['category'])
		expect(props.columnWidths).toEqual({ category: 240 })
		expect(props.textWrap).toEqual({ category: true })
	})

	// @feature charts.number-format
	it('hands the grid the format policy, chart default and per-value alike', () => {
		const props = propsOf({
			rows: ['category'],
			values: ['revenue', 'refunds'],
			numberFormat: { shorten: true },
			numberFormats: { refunds: { prefix: '-$' } },
		})
		expect(props.numberFormat).toEqual({ shorten: true })
		expect(props.numberFormats).toEqual({ refunds: { prefix: '-$' } })
	})

	// @feature charts.table-totals
	it('names the columns that do not add up, each column of a pivot by its Measure', () => {
		const average = (input: ChartAdapterInput, name: string) => {
			const measure = (input.config as any).values.find(
				(one: any) => one.measure_name === name,
			)
			measure.aggregation = 'avg'
			return adapt(input).props
		}
		const pivot = { dimension: 'department', into: ['Men', 'Women'] }
		const asked = { rows: ['category'], rowTotals: true, columnTotals: true }

		const flat = average(tableChart({ ...asked, values: ['revenue', 'age'] }), 'age')
		expect(flat.nonAdditiveColumns).toEqual(['age'])
		expect(flat.blankRowTotals).toBe(true)

		const alone = average(tableChart({ ...asked, pivot, values: ['age'] }), 'age')
		expect(alone.nonAdditiveColumns).toEqual(['Men', 'Women'])

		const beside = average(tableChart({ ...asked, pivot, values: ['revenue', 'age'] }), 'age')
		expect(beside.nonAdditiveColumns).toEqual(['age___Men', 'age___Women'])
	})

	// @feature charts.table-totals charts.measure-expression
	it('adds expressions across a row, as columns summed by hand, unless one is a percent', () => {
		const written = (format?: string) => {
			const input = tableChart({ values: ['q1', 'q2'], rowTotals: true, columnTotals: true })
			for (const measure of (input.config as any).values) {
				delete measure.aggregation
				measure.expression = { type: 'expression', expression: 'sum(amount)' }
				measure.format = format
			}
			return adapt(input).props
		}

		expect(written().blankRowTotals).toBeUndefined()
		expect(written('percent').blankRowTotals).toBe(true)
		// down a column only the server can say what an expression adds up to
		expect(written().nonAdditiveColumns).toEqual(['q1', 'q2'])
	})

	// @feature charts.table-totals
	it('asks for nothing the Chart did not set', () => {
		const props = propsOf({ rows: ['category'], values: ['revenue'] })
		expect(props.showRowTotals).toBeUndefined()
		expect(props.showColumnTotals).toBeUndefined()
		expect(props.numberFormat).toBeUndefined()
		expect(props.numberFormats).toBeUndefined()
		expect(props.enableColorScale).toBeUndefined()
		expect(props.blankEmptyCells).toBeUndefined()
		expect(props.formatGroup).toBeUndefined()
		expect(props.columnFormats).toBeUndefined()
	})

	// @feature charts.table-conditional-formatting
	it('passes a conditional format to the column it was set on', () => {
		const props = propsOf({
			rows: ['category'],
			values: ['revenue'],
			highlight: { column: 'revenue', below: 100, color: 'red' },
		})
		expect(props.formatGroup.columns.map((column: any) => column.column_name)).toEqual([
			'revenue',
		])
	})

	// @feature charts.table-blank-empty-cells
	it('asks the grid to leave a missing number blank only when the author set it', () => {
		expect(propsOf({ values: ['revenue'], blankEmptyCells: true }).blankEmptyCells).toBe(true)
	})

	// @feature charts.measure-unit
	it('tells the table which Measure holds a rate, so it prints one', () => {
		const props = propsOf({
			rows: ['category'],
			values: ['revenue', { name: 'margin_rate', format: 'percent' }],
		})
		expect(props.columnFormats).toEqual({ margin_rate: 'percent' })
	})
})

describe('the sort', () => {
	// @feature charts.table-header-sort
	it('shows the arrows the Chart is ordered by', () => {
		const props = propsOf({
			rows: ['category'],
			values: ['revenue'],
			sortedBy: [{ column: 'revenue', direction: 'desc' }],
		})
		expect(props.sortOrder).toEqual({ revenue: 'desc' })
	})

	// @feature charts.table-header-sort
	it('writes a sort back to the Chart, which is what the next run reads', () => {
		const input = tableChart({ rows: ['category'], values: ['revenue'] })

		adapt(input).props.onSortChange('revenue', 'asc')
		expect(adapt(input).props.sortOrder).toEqual({ revenue: 'asc' })

		adapt(input).props.onSortChange('revenue', 'desc')
		expect(adapt(input).props.sortOrder).toEqual({ revenue: 'desc' })

		adapt(input).props.onSortChange('revenue', '')
		expect(adapt(input).props.sortOrder).toEqual({})
	})

	// @feature charts.table-header-sort
	it('sorts for a reader through the surface, never the config', () => {
		const input = tableChart({
			rows: ['category'],
			values: ['revenue'],
			sortedBy: [{ column: 'revenue', direction: 'desc' }],
		})
		const sorted: [string, string][] = []
		const sort = (column: string, direction: string) => sorted.push([column, direction])
		adapt({ ...input, readonly: true, sort }).props.onSortChange('category', 'asc')

		expect(sorted).toEqual([['category', 'asc']])
		expect(adapt(input).props.sortOrder).toEqual({ revenue: 'desc' })
	})

	// @feature charts.table-header-sort
	it('shows no arrow on a read-only surface that cannot sort', () => {
		const input = tableChart({
			rows: ['category'],
			values: ['revenue'],
			sortedBy: [{ column: 'revenue', direction: 'desc' }],
		})
		const props = adapt({ ...input, readonly: true }).props

		expect(props.onSortChange).toBeUndefined()
		expect(props.sortOrder).toEqual({ revenue: 'desc' })
	})
})

describe('a run in flight', () => {
	// The card renders the one veil, over the whole card. A second one inside the
	// grid rendered two over a table.
	// @feature charts.table-loading
	it('is not the grid to say: the card veils it', () => {
		const input = tableChart({ rows: ['category'], values: ['revenue'] })
		expect(adapt({ ...input, executing: true }).props).not.toHaveProperty('loading')
	})
})

describe('the record a row names', () => {
	// The server says which column names a document. The grid renders the link in
	// that column's own cells, and nowhere else.
	const withLink = (input: ChartAdapterInput) => ({
		...input,
		recordLinks: { category: 'Sales Order' },
	})

	// @feature charts.table-record-link
	it('links the named column to the document the raw row names', () => {
		const input = tableChart({ rows: ['category'], values: ['revenue'] })
		const props = adapt(withLink(input)).props

		expect(props.cellLink(input.result.columns[0], input.result.formattedRows[0])).toBe(
			`/app/sales-order/${encodeURIComponent(input.result.rows[0].category as string)}`,
		)
	})

	// @feature charts.table-record-link
	it('leaves every other column a value', () => {
		const input = tableChart({ rows: ['category'], values: ['revenue'] })
		const props = adapt(withLink(input)).props

		expect(
			props.cellLink(input.result.columns[1], input.result.formattedRows[0]),
		).toBeUndefined()
	})

	// @feature charts.table-record-link
	it('shows no link at all where the server named no column', () => {
		expect(propsOf({ rows: ['category'], values: ['revenue'] }).cellLink).toBeUndefined()
	})

	// @feature charts.table-record-link
	it('names no record from a row the result does not include', () => {
		const input = tableChart({ rows: ['category'], values: ['revenue'] })
		const props = adapt(withLink(input)).props

		expect(props.cellLink(input.result.columns[0], { category: 'elsewhere' })).toBeUndefined()
	})
})

describe('drilling into a cell', () => {
	// @feature charts.drill-segment
	it('names the column and the row behind it', () => {
		const input = tableChart({ rows: ['category'], values: ['revenue'] })
		const filler = adapt(input)

		expect(filler.props.drillable).toBe(true)
		// The table renders the formatted rows and a drill names a raw one.
		expect(
			filler.drillDown!.cellClick({
				column: input.result.columns[1],
				row: input.result.formattedRows[1],
			}),
		).toEqual({ column: 'revenue', row: input.result.rows[1] })
	})

	// Only the rows the table was handed have a raw row behind them, so `rawRowOf`
	// returns nothing for any other row.
	// @feature charts.drill-segment
	it('drills into nothing from a row the result does not include', () => {
		const input = tableChart({ rows: ['category'], values: ['revenue'] })
		const filler = adapt(input)

		expect(
			filler.drillDown!.cellClick({
				column: input.result.columns[1],
				row: { category: 'Total', revenue: 999 },
			}),
		).toBeUndefined()
	})

	// Inspecting a cell changes nothing about the Chart, so a reader is allowed it
	// too — unlike the sort beside it, which rewrites the config.
	// @feature charts.drill-segment
	it('is allowed for a reader too, who inspects without rewriting anything', () => {
		const props = adapt({ ...tableChart({ values: ['revenue'] }), readonly: true }).props
		expect(props.drillable).toBe(true)
		expect(props.onSortChange).toBeUndefined()
	})

	// A public link has no drill endpoint, so a drill control would do nothing.
	// @feature charts.drill-segment
	it('is not allowed where the source answers no drill', () => {
		const props = adapt({ ...tableChart({ values: ['revenue'] }), drillable: false }).props
		expect(props.drillable).toBeUndefined()
	})
})
