import { defineAsyncComponent, type InjectionKey, type Ref } from 'vue'
import { column, rawRowOf } from '../../query/helpers'
import type { FormatGroupArgs } from '../../query/components/formatting_utils'
import type { NumberFormat, TableChartConfig } from '../../types/chart.types'
import { readNumberFormat } from '../number_format'
import { recordUrl } from '../record_link'
import type {
	DataFormat,
	Measure,
	OrderByArgs,
	QueryResultColumn,
	QueryResultRow,
	SortDirection,
	SortOrder,
} from '../../types/query.types'
import type { ChartAdapterInput, ChartFiller, ResultDownload, ResultPage } from './types'

const TableChart = defineAsyncComponent(() => import('../components/TableChart.vue'))

// Table is filler 3: no plot at all. A table maps no value to a visual
// property, so v2's scope rule keeps it out of the library and Insights renders
// the grid — inside the same card, and behind the same states, as every other
// type.
//
// The server has already grouped, pivoted and ordered the rows, so nothing here
// reshapes them. What is left is the display: which of the table's affordances
// this Chart asks for, and which of them this surface may show at all.

/** The stored config as the table reads it. `order_by` belongs to every Chart. */
type StoredTableConfig = TableChartConfig & { order_by: OrderByArgs[] }

/**
 * The host's find text, read by the grid it narrows. Find is the table's act
 * and client-side over the rows already shown, so it never reaches the adapter
 * or the server. A host that renders no find box provides nothing and the grid
 * shows every row it was handed.
 */
export const tableFindKey: InjectionKey<Ref<string>> = Symbol('tableFind')

/** The cell a reader asked for the rows behind. */
export type TableCellEvent = { column: QueryResultColumn; row: QueryResultRow }

export type TableChartProps = {
	title?: string
	subtitle?: string
	columns: QueryResultColumn[]
	/** Formatted for reading: a date prints at the grain it was grouped by. */
	rows: QueryResultRow[]
	/** Which way each column is sorted, as the Chart itself is ordered. */
	sortOrder: SortOrder
	/** Absent where the rows cannot be sorted, so no arrow is shown. */
	// eslint-disable-next-line no-unused-vars
	onSortChange?: (column_name: string, direction: SortDirection) => void
	/** Whether a cell may be pointed at for the rows behind it. */
	drillable?: boolean
	showColumnTotals?: boolean
	/** The Total row the server ran. A column it does not name is added up. */
	totals?: QueryResultRow
	/** The columns whose numbers do not add up, blank in the Total row without `totals`. */
	nonAdditiveColumns?: string[]
	showRowTotals?: boolean
	/** The row's numbers do not add up, so its total is left blank. */
	blankRowTotals?: boolean
	enableColorScale?: boolean
	/** Print a missing number as nothing rather than as 0. */
	blankEmptyCells?: boolean
	formatGroup?: FormatGroupArgs
	stickyColumns?: string[]
	columnWidths?: Record<string, number>
	textWrap?: Record<string, boolean>
	/** A rate Measure holds a fraction, so the table is told to print it as one. */
	columnFormats?: Record<string, DataFormat>
	/** How every cell prints, before a column says otherwise. */
	numberFormat?: NumberFormat
	/** How one column prints, by the name of the Measure behind it. */
	numberFormats?: Record<string, NumberFormat>
	/** Where a cell opens its document, for the one column that names one. */
	// eslint-disable-next-line no-unused-vars
	cellLink?: (column: QueryResultColumn, row: QueryResultRow) => string | undefined
	page?: ResultPage
	download?: ResultDownload
}

export function adaptTableChart(input: ChartAdapterInput): ChartFiller | undefined {
	const config = input.config as StoredTableConfig
	const result = input.result
	if (!result.columns.length) return

	const props: TableChartProps = {
		title: input.title,
		subtitle: input.description,
		columns: result.columns,
		rows: result.formattedRows,
		sortOrder: sortOrderOf(config),
	}

	// An author's sort is a config edit. A reader's is the surface's own, so it
	// arrives as `sort`, and a surface that has none shows no arrow.
	props.onSortChange = input.readonly
		? input.sort
		: (column_name, direction) => sortBy(config, column_name, direction)
	if (input.drillable ?? true) props.drillable = true
	if (input.page) props.page = input.page
	if (input.download) props.download = input.download

	if (config.show_column_totals) {
		props.showColumnTotals = true
		if (input.totals) props.totals = input.totals
		const nonAdditive = nonAdditiveColumnsOf(config, result.columns)
		if (nonAdditive.length) props.nonAdditiveColumns = nonAdditive
	}
	if (config.show_row_totals) {
		props.showRowTotals = true
		if (config.values?.some(doesNotAddAcross)) props.blankRowTotals = true
	}
	if (config.enable_color_scale) props.enableColorScale = true
	if (config.blank_empty_cells) props.blankEmptyCells = true
	if (config.conditional_formatting) props.formatGroup = config.conditional_formatting
	if (config.sticky_columns?.length) props.stickyColumns = config.sticky_columns
	if (config.column_widths) props.columnWidths = config.column_widths
	if (config.text_wrap) props.textWrap = config.text_wrap

	const columnFormats = columnFormatsOf(config)
	if (Object.keys(columnFormats).length) props.columnFormats = columnFormats

	// The grid formats its own cells, so it is handed the policy rather than a
	// formatter per column: it renders a total row the config names no Measure for.
	const numberFormat = readNumberFormat({ ...config, ...config.number_format })
	if (Object.keys(numberFormat).length) props.numberFormat = numberFormat
	if (config.number_formats) props.numberFormats = config.number_formats

	// A cell of a grid holds a document as often as it holds a value, and only
	// the server can tell which. The link is rendered in the cell itself: a grid has
	// no room for a column of controls, and no row to put one on when the row is
	// a group.
	const links = input.recordLinks
	if (links && Object.keys(links).length) {
		props.cellLink = (column, formattedRow) => {
			const doctype = links[column.name]
			if (!doctype) return
			const row = rawRowOf(result, formattedRow)
			return row ? recordUrl(doctype, row[column.name]) : undefined
		}
	}

	return {
		component: TableChart,
		props,
		drillDown: {
			// The one type rendered from the formatted rows, so the one resolver that
			// crosses back to the raw one a drill reads.
			cellClick: (event: TableCellEvent) => {
				const row = rawRowOf(result, event.row)
				return row ? { column: event.column.name, row } : undefined
			},
		},
	}
}

/** Which way each column is sorted, read off the order the Chart asks for. */
function sortOrderOf(config: StoredTableConfig): SortOrder {
	const order: SortOrder = {}
	for (const entry of config.order_by || []) {
		if (entry?.column?.column_name) order[entry.column.column_name] = entry.direction
	}
	return order
}

/**
 * The one thing a table writes back. It is the same mapping read the other way,
 * so it sits beside it rather than in the component, and it writes to the config
 * it was handed — the Chart's own, which is what makes the next run keep it.
 *
 * The builder's result pane sorts the same config from its own header, so it
 * calls this rather than saying the three branches a second time.
 */
export function sortBy(
	config: { order_by?: OrderByArgs[] },
	column_name: string,
	direction: SortDirection,
) {
	if (!direction) {
		config.order_by = (config.order_by || []).filter(
			(entry) => entry?.column?.column_name !== column_name,
		)
		return
	}

	const existing = (config.order_by || []).find(
		(entry) => entry?.column?.column_name === column_name,
	)
	if (existing) {
		existing.direction = direction
		return
	}
	config.order_by = [...(config.order_by || []), { column: column(column_name), direction }]
}

// `ADDITIVE_AGGREGATIONS` in `ibis_utils.py`: the only ones whose groups add up
// to the whole. An expression names none, so it is never one of them.
const ADDITIVE_AGGREGATIONS = ['sum', 'count']

const aggregationOf = (measure?: Measure) =>
	measure && 'aggregation' in measure ? measure.aggregation : undefined

/**
 * The columns a Total row may not add up. A pivot renders a Measure once per
 * value, as `Average___Open`, or as `Open` when it is the only Measure.
 */
function nonAdditiveColumnsOf(config: StoredTableConfig, columns: QueryResultColumn[]): string[] {
	const measures = (config.values || []).filter((measure) => measure?.measure_name)
	const names = measures
		.filter((measure) => !ADDITIVE_AGGREGATIONS.includes(aggregationOf(measure) || ''))
		.map((measure) => measure.measure_name)
	if (!names.length) return []

	const pivoted = Boolean(config.columns?.some((dimension) => dimension?.column_name))
	const rows = (config.rows || []).map((row) => row?.dimension_name || row?.column_name)
	return columns
		.map((column) => column.name)
		.filter((name) => {
			if (rows.includes(name)) return false
			if (!pivoted) return names.includes(name)
			return (
				measures.length === 1 || names.some((measure) => name.startsWith(`${measure}___`))
			)
		})
}

/**
 * Whether a row total may not include this Measure. An expression may be a sum
 * the author wrote by hand, one column per quarter say, so it is still added
 * unless it prints as a percent.
 */
function doesNotAddAcross(measure?: Measure): boolean {
	const aggregation = aggregationOf(measure)
	if (aggregation) return !ADDITIVE_AGGREGATIONS.includes(aggregation)
	return measure?.format === 'percent'
}

/** A Measure that has a unit says so once, and every column of it prints it. */
function columnFormatsOf(config: StoredTableConfig): Record<string, DataFormat> {
	const formats: Record<string, DataFormat> = {}
	for (const measure of config.values || []) {
		if (measure?.measure_name && measure.format) {
			formats[measure.measure_name] = measure.format
		}
	}
	return formats
}
