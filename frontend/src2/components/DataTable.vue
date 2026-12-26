<script setup lang="ts">
import { Button } from 'frappe-ui'
import {
	deltaDirection,
	deltaTone,
	formatCardDelta,
	useChartTokens,
	type DeltaTone,
} from 'frappe-ui/charts'
import { ExternalLink, Plus, Table2Icon } from 'lucide-vue-next'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { deltaOf } from '../charts/delta'
import { usePagination } from '../composables/usePagination'
import { createHeaders } from '../helpers'
import { FIELDTYPES } from '../helpers/constants'
import {
	applyDateRule,
	applyRankRule,
	applyRule,
	applyTextRule,
	barWidth,
	cell_rules,
	changeColumns,
	columnBaseline,
	columnMax,
	date_rules,
	deviationOf,
	FormatGroupArgs,
	FormattingMode,
	rank_rules,
	rulesByColumn,
	text_rules,
} from '../query/components/formatting_utils'
import {
	colorScaleDirection,
	deepEnd,
	deviationFill,
	type ColorScaleDirection,
	fillAt,
	magnitudeScale,
	statusFill,
	type CellFill,
} from '../query/components/formatting_colors'
import { NumberFormat } from '../types/chart.types'
import {
	DataFormat,
	QueryResultColumn,
	QueryResultRow,
	SortDirection,
	SortOrder,
} from '../types/query.types'
import { __ } from '../translation'
import { RESULT_GRID_HOST } from './result_pane/result_grid'
import { useTableNumberFormats } from './table_number_formats'
import DataTableColumn from './DataTableColumn.vue'
import DataTableFooter from './DataTableFooter.vue'
import LoadingOverlay from './LoadingOverlay.vue'
import TableChange, { type CellChange } from './TableChange.vue'

const props = defineProps<{
	columns: QueryResultColumn[] | undefined
	rows: QueryResultRow[] | undefined
	showRowTotals?: boolean
	/** Leaves the row totals blank, for columns that do not add up. */
	blankRowTotals?: boolean
	showColumnTotals?: boolean
	/** The Total row, where the host has one. A column it does not name is added up. */
	totals?: QueryResultRow
	/** The columns to leave blank rather than add up. */
	nonAdditiveColumns?: string[]
	enableColorScale?: boolean
	enableNewColumn?: boolean
	replaceNullsWithZeros?: boolean
	loading?: boolean
	filtering?: boolean
	formatGroup?: FormatGroupArgs
	sortOrder?: SortOrder
	onSortChange?: (column_name: string, direction: SortDirection) => void
	onColumnRename?: (column_name: string, new_name: string) => void
	// the event too: a caller that opens a menu at the click needs the point, and
	// the cell is the only thing that knows where it was
	onDrilldown?: (column: QueryResultColumn, row: QueryResultRow, event: MouseEvent) => void
	// where a cell's value points, when it points anywhere. The table renders the
	// link and knows nothing about what is behind it
	cellLink?: (column: QueryResultColumn, row: QueryResultRow) => string | undefined
	stickyColumns?: string[]
	columnWidths?: Record<string, number>
	textWrap?: Record<string, boolean>
	columnFormats?: Record<string, DataFormat>
	/** How every cell prints, before a column says otherwise. */
	numberFormat?: NumberFormat
	/** How one column prints, by name. Overrides `numberFormat` key by key. */
	numberFormats?: Record<string, NumberFormat>
	pageSize?: number
	currentPage?: number
	/** What a column's header reads, where it is not the column's name. */
	columnLabel?: (name: string) => string
}>()

const headers = computed(() => {
	if (!visibleColumns.value.length) return []
	return createHeaders(visibleColumns.value, props.columnLabel)
})

const columnsMeta = computed(() => {
	if (!props.columns || !props.rows) return new Map()

	const meta = new Map()
	props.columns.forEach((col) => {
		const name = col.name
		const hasColorScaleFormatting = formattingRulesByColumn.value[name]?.some(
			(rule) => rule.mode === 'color_scale',
		)
		const metadata = {
			isNumber: FIELDTYPES.NUMBER.includes(col.type) || hasColorScaleFormatting,
		}

		meta.set(name, metadata)
	})
	return meta
})

const isNumberColumn = (col: string) => columnsMeta.value.get(col)?.isNumber
const isUrl = (value: any): boolean => {
	if (typeof value !== 'string') return false

	try {
		const url = new URL(value.trim())
		return url.protocol === 'http:' || url.protocol === 'https:'
	} catch {
		return false
	}
}

const linkOf = (col: QueryResultColumn, row: QueryResultRow): string | undefined => {
	const href = props.cellLink?.(col, row)
	if (href) return href
	return isUrl(row[col.name]) ? String(row[col.name]).trim() : undefined
}

const $header = ref<HTMLElement>()
function getColumnWidth(column: string) {
	const cell = $header.value?.querySelector(`td[data-column-name="${column}"]`)
	if (cell && 'offsetWidth' in cell) {
		return cell.offsetWidth as number
	}
	return 200
}

const stickyColumnPositions = computed(() => {
	const columns = visibleColumns.value
	const stickyColumns = props.stickyColumns || []
	const positions: Record<string, string> = {}

	const indexColumnWidth = getColumnWidth('__index')

	let cumulativeWidth = indexColumnWidth

	const orderedStickyColumns = columns.filter((col) => stickyColumns.includes(col.name))

	orderedStickyColumns.forEach((col, index) => {
		positions[col.name] = `${cumulativeWidth}px`
		const headerWidth = getColumnWidth(col.name)
		cumulativeWidth += headerWidth
	})

	return positions
})

const isStickyColumn = (column: string) => {
	return props.stickyColumns?.includes(column)
}

const getStickyColumnStyle = (column: string) => {
	if (!isStickyColumn(column)) return {}
	return {
		left: stickyColumnPositions.value[column] || '48px',
	}
}

const getColumnWidthStyle = (column: string) => {
	const width = props.columnWidths?.[column]
	if (width) {
		return {
			width: `${width}px`,
			minWidth: `${width}px`,
			maxWidth: `${width}px`,
		}
	}
	return {
		maxWidth: '400px',
	}
}

const getTextWrapClass = (column: string) => {
	if (props.textWrap?.[column]) return ''
	return 'truncate'
}

const totalPerColumn = computed(() => {
	const columns = props.columns
	const rows = props.rows
	if (!columns?.length || !rows?.length || !props.showColumnTotals) return

	const totals: Record<string, number | null> = {}
	columns.forEach((col) => {
		if (!isNumberColumn(col.name)) return
		if (props.totals && col.name in props.totals) {
			totals[col.name] = props.totals[col.name]
		} else if (!props.nonAdditiveColumns?.includes(col.name)) {
			totals[col.name] = rows.reduce((acc, row) => acc + (row[col.name] as number), 0)
		}
	})
	return totals
})

const totalPerRow = computed(() => {
	const columns = props.columns
	const rows = props.rows
	if (!columns?.length || !rows?.length || !props.showRowTotals || props.blankRowTotals) return

	const totals: Record<number, number> = {}
	rows.forEach((row, idx) => {
		totals[idx] = visibleColumns.value.reduce((acc, col) => {
			if (isNumberColumn(col.name)) {
				return acc + (row[col.name] as number)
			}
			return acc
		}, 0)
	})
	return totals
})

const totalColumnTotal = computed(() => {
	const totals = totalPerColumn.value
	if (!props.showColumnTotals || !totals || props.blankRowTotals) return
	const numbers = visibleColumns.value.filter((col) => isNumberColumn(col.name))
	// a sum that leaves out a blank total is not the total of the row
	if (numbers.some((col) => !(col.name in totals))) return
	return numbers.reduce((acc, col) => acc + (totals[col.name] ?? 0), 0)
})

// The cursor is the host's: a pane above passes the page down and slices the
// rows itself. What is left here is the row gutter: `rowDisplayOffset` is what
// makes row 1 of page 3 print as 201.
const pagination = usePagination({
	pageSize: computed(() => props.pageSize ?? 100),
	rowCount: computed(() => props.rows?.length ?? 0),
	currentPage: computed(() => props.currentPage),
})

// The grid renders in the same colors every chart does, so a scale reads the
// same whether it is a heatmap or a column of numbers. `useChartTokens`
// re-resolves when the theme flips.
const $root = ref<HTMLElement>()
const { tokens } = useChartTokens($root)

// Built once per theme rather than per cell: every cell in a column reads the
// same scale, and a grid asks for it thousands of times. The chart-wide toggle
// and a column's own rule use the same two, so they cannot disagree.
const scales = computed(() => ({
	ascending: magnitudeScale(tokens.value, 'ascending'),
	descending: magnitudeScale(tokens.value, 'descending'),
}))

const routedRules = computed(() =>
	rulesByColumn(
		props.formatGroup?.formats,
		(props.columns || []).map((col) => col.name),
	),
)

// A column a change rule reads its gap from is printed inside the column it is
// read against, so the grid leaves it out: no header, no cells, no total. The
// rows keep it, which is what the change and a drilldown read.
const againstColumns = computed(() =>
	changeColumns(
		routedRules.value,
		(props.columns || []).map((col) => col.name),
	),
)

const visibleColumns = computed(() => {
	const hidden = new Set(Object.values(againstColumns.value))
	return (props.columns || []).filter((col) => !hidden.has(col.name))
})

// The rules of the columns the grid shows. A hidden column's values would still
// stretch a color scale shared across columns, and nothing paints its cells.
const formattingRulesByColumn = computed(() => {
	const hidden = new Set(Object.values(againstColumns.value))
	return Object.fromEntries(
		Object.entries(routedRules.value).filter(([name]) => !hidden.has(name)),
	)
})

// Every column's values, read once per grid: a scale and a rank rule both ask
// for them per cell, and a grid has thousands of cells. They are the rows the
// grid renders.
const columnValues = computed(() => {
	const values: Record<string, any[]> = {}
	const rows = props.rows || []
	for (const column of props.columns || []) {
		values[column.name] = rows.map((row) => row[column.name])
	}
	return values
})

function valuesOf(columnName: string): any[] {
	return columnValues.value[columnName] ?? (props.rows || []).map((row) => row[columnName])
}

const isEmpty = (value: any) => value === null || value === undefined

/**
 * A missing number is a 0 only where the table prints it as one. Where it is
 * left blank it is no value at all: no rule matches it and no range counts it.
 */
const emptyIsZero = computed(() => Boolean(props.replaceNullsWithZeros))

function numbersOf(columnName: string): number[] {
	return valuesOf(columnName)
		.filter((value) => emptyIsZero.value || !isEmpty(value))
		.map((value) => Number(value))
		.filter((value) => !isNaN(value))
}

const getColumnMinMax = (columnName: string) => {
	const colorScaleFormats = formattingRulesByColumn.value[columnName]?.filter(
		(rule) => rule.mode === 'color_scale',
	)

	if (!colorScaleFormats?.length) {
		const values = numbersOf(columnName)
		return {
			min: Math.min(...values),
			max: Math.max(...values),
		}
	}

	const scaleScope = colorScaleFormats[0].scaleScope || 'global'
	let columnsToConsider = [columnName]

	if (scaleScope === 'global') {
		// Find all columns that have the same color_scale format applied
		const allFormattedColumns = Object.keys(formattingRulesByColumn.value).filter((col) => {
			return formattingRulesByColumn.value[col]?.some((rule) => rule.mode === 'color_scale')
		})

		// Calculate global min/max across all columns to ensure consistent scaling.
		// this works on:
		// multi-value pivot:  [Status]___[Measure] (eg: Draft___sum_of_mrr)
		// single-pivot: [Dimension] (eg: Paid, Unpaid)
		// multi-pivot:  [Dim1]___[Dim2] (eg: INR___Draft, USD___Paid)
		if (allFormattedColumns.length > 1) {
			if (columnName.includes('___')) {
				const parts = columnName.split('___')
				const measureName = parts[parts.length - 1]

				const hasMultiValuePivot = allFormattedColumns.some((col) =>
					col.endsWith('___' + measureName),
				)

				if (hasMultiValuePivot) {
					// multi-value pivot: only include columns ending with the same measure
					columnsToConsider = allFormattedColumns.filter((col) =>
						col.endsWith('___' + measureName),
					)
				} else {
					// multi-column pivot: all formatted columns represent the same measure
					columnsToConsider = allFormattedColumns
				}
			} else {
				columnsToConsider = allFormattedColumns
			}
		}
	}

	const values: number[] = []
	columnsToConsider.forEach((col) => values.push(...numbersOf(col)))

	return {
		min: Math.min(...values),
		max: Math.max(...values),
	}
}

// A cell asks for its column's range, and a grid has thousands of them, so the
// walk happens once per column and not once per cell.
const columnRanges = computed(() => {
	const ranges: Record<string, { min: number; max: number }> = {}
	for (const column of props.columns || []) {
		if (isNumberColumn(column.name)) ranges[column.name] = getColumnMinMax(column.name)
	}
	return ranges
})

function getDefaultColorScaleFill(colName: string, val: any): CellFill | undefined {
	if (!props.enableColorScale || !isNumberColumn(colName)) return undefined
	return columnScaleFill(colName, val, 'ascending')
}

/**
 * Where a value sits in its own column, as a stop on the scale. The chart-wide
 * toggle and a column's own rule both rank through this, so the same cell is
 * never painted by two calculations.
 */
function columnScaleFill(
	colName: string,
	val: any,
	direction: ColorScaleDirection,
): CellFill | undefined {
	if (isEmpty(val) && !emptyIsZero.value) return undefined
	const numVal = Number(val)
	if (isNaN(numVal)) return undefined

	const { min, max } = columnRanges.value[colName] ?? getColumnMinMax(colName)
	// A column of zeros states no magnitude, so it is left unpainted rather than
	// painted as its own maximum.
	if (max === min && min === 0) return undefined
	// A column with one value has no range to rank against, so every cell reads
	// as the scale's deep end, which is the end the direction puts it at.
	const percentile =
		max === min ? deepEnd(direction) : Math.round(((numVal - min) / (max - min)) * 100)

	return fillAt(scales.value[direction], percentile)
}

function normalizeCellValue(colName: string, val: any) {
	if (isNumberColumn(colName) && isEmpty(val) && emptyIsZero.value) {
		return 0
	}
	return val
}

/** The color the first matching rule asks for, if any rule matches. */
function matchedRuleColor(colName: string, val: any, rules: FormattingMode[]): string | undefined {
	const value = normalizeCellValue(colName, val)

	for (const format of rules) {
		if (format.mode === 'cell_rules' && format.operator && format.value !== undefined) {
			const rule = { ...format, column: colName } as unknown as cell_rules
			if (applyRule(value, rule)) return format.color
		} else if (format.mode === 'text_rules') {
			if (applyTextRule(value, format as text_rules)) return format.color
		} else if (format.mode === 'date_rules') {
			if (applyDateRule(value, format as date_rules)) return format.color
		} else if (format.mode === 'rank_rules') {
			const allColumnValues = valuesOf(colName)
				.map((value) => normalizeCellValue(colName, value))
				.filter((value) => emptyIsZero.value || !isEmpty(value))
			if (applyRankRule(value, format as rank_rules, allColumnValues)) return format.color
		}
	}
	return undefined
}

function getColorScaleFillFromFormat(
	colName: string,
	val: any,
	format: FormattingMode,
): CellFill | undefined {
	if (format.mode !== 'color_scale') return undefined
	return columnScaleFill(colName, val, colorScaleDirection(format.colorScale))
}

function getColorScaleFillFromRules(
	colName: string,
	val: any,
	rules: FormattingMode[],
): CellFill | undefined {
	for (const format of rules) {
		if (format.mode === 'color_scale') {
			const fill = getColorScaleFillFromFormat(colName, val, format)
			if (fill) return fill
		}
	}
	return undefined
}

/** The first rule of a mode that names a column. A column reads one of each. */
function ruleOf<M extends FormattingMode['mode']>(
	colName: string,
	mode: M,
): Extract<FormattingMode, { mode: M }> | undefined {
	return formattingRulesByColumn.value[colName]?.find((rule) => rule.mode === mode) as
		| Extract<FormattingMode, { mode: M }>
		| undefined
}

// Each column's normal and its largest value, read once per grid for the same
// reason the ranges are. Every rendered column has its own, so each column of a
// pivot is compared with itself and not with its neighbours.
const columnNormals = computed(() => {
	const normals: Record<string, number | undefined> = {}
	for (const column of props.columns || []) {
		const rule = ruleOf(column.name, 'deviation_rules')
		if (rule) normals[column.name] = columnBaseline(valuesOf(column.name), rule.baseline)
	}
	return normals
})

const columnMaxima = computed(() => {
	const maxima: Record<string, number | undefined> = {}
	for (const column of props.columns || []) {
		if (ruleOf(column.name, 'data_bars')) maxima[column.name] = columnMax(valuesOf(column.name))
	}
	return maxima
})

// The normal as the column prints it, once per column: a cell's hover reads it,
// and formatting it walks the rows for a currency.
const formattedNormals = computed(() => {
	const formatted: Record<string, string> = {}
	for (const [name, normal] of Object.entries(columnNormals.value)) {
		formatted[name] = _formatNumber(normal, name)
	}
	return formatted
})

function cellDeviation(colName: string, val: any) {
	const rule = ruleOf(colName, 'deviation_rules')
	if (!rule) return undefined
	const deviation = deviationOf(val, columnNormals.value[colName], rule)
	return deviation ? { rule, deviation } : undefined
}

function deviationPaint(colName: string, val: any): CellFill | undefined {
	// the chart-wide scale owns every number column, its blank bottom stop too
	if (props.enableColorScale) return undefined
	const deviation = cellDeviation(colName, val)?.deviation
	if (!deviation?.strength) return undefined
	return deviationFill(deviation.direction, deviation.strength, tokens.value)
}

/**
 * Whether a cell's color is the deviation's to explain: a chart-wide scale, a
 * matched highlight and, on a cell near normal, a column's color scale all
 * paint before it or instead of it, and a hover about the median would then
 * explain a color it did not choose.
 */
function deviationExplains(colName: string, val: any, strength: number): boolean {
	if (props.enableColorScale) return false
	const rules = formattingRulesByColumn.value[colName] || []
	if (matchedRuleColor(colName, val, rules)) return false
	return Boolean(strength) || !getColorScaleFillFromRules(colName, val, rules)
}

/** Why a cell is tinted, or why it is not, for a column compared with its normal. */
function cellTitle(colName: string, val: any): string | undefined {
	const found = cellDeviation(colName, val)
	if (!found) return undefined
	const { rule, deviation } = found
	if (!deviationExplains(colName, val, deviation.strength)) return undefined
	const normal = formattedNormals.value[colName]
	const percent = `${Math.round(deviation.percent)}%`
	const average = rule.baseline === 'average'

	if (!deviation.strength) {
		return average
			? __("Close to this column's average ({0})", normal)
			: __("Close to this column's median ({0})", normal)
	}
	if (deviation.direction === 'above') {
		return average
			? __("{0} above this column's average ({1})", percent, normal)
			: __("{0} above this column's median ({1})", percent, normal)
	}
	return average
		? __("{0} below this column's average ({1})", percent, normal)
		: __("{0} below this column's median ({1})", percent, normal)
}

/**
 * A bar in its own track, left of the number. The number is held at the width
 * of the column's widest one, so every row's track is the same length, a bar
 * is comparable from row to row, and no bar ever runs under a digit. A semantic
 * surface rather than a chart stop: the bar sits on the theme's own ground.
 */
const barLabelWidths = computed(() => {
	const widths: Record<string, number> = {}
	for (const name of Object.keys(columnMaxima.value)) {
		const lengths = valuesOf(name).map((value) => _formatNumber(value, name).length)
		widths[name] = Math.max(0, ...lengths)
	}
	return widths
})

function cellBar(colName: string, val: any): { width: number; labelWidth: string } | undefined {
	if (!ruleOf(colName, 'data_bars') || isEmpty(val)) return undefined
	return {
		width: barWidth(val, columnMaxima.value[colName]) ?? 0,
		labelWidth: `${barLabelWidths.value[colName] ?? 0}ch`,
	}
}

// The `-7` inks v2's number card prints a change in: the stops that clear text
// contrast on a bare cell, in both themes.
const TONE_CLASSES: Record<DeltaTone, string> = {
	positive: 'text-ink-green-7',
	negative: 'text-ink-red-7',
	neutral: 'text-ink-gray-6',
}

function presentNumber(value: any): number | null {
	if (isEmpty(value) || value === '') return null
	const number = Number(value)
	return isNaN(number) ? null : number
}

/**
 * A number's change from the column its change rule reads, printed through v2's
 * delta helpers so it reads as a number card's does: the arrow, its ink, and the
 * gap without a sign. An empty number has none, and neither has one with nothing
 * to compare with: the number prints alone.
 */
function changeOf(
	colName: string,
	current: any,
	against: any,
	row?: QueryResultRow,
): CellChange | undefined {
	const againstName = againstColumns.value[colName]
	const rule = ruleOf(colName, 'change_rules')
	if (!againstName || !rule) return undefined
	const show = rule.show ?? 'change'
	const format = numberFormats.resolved.value(colName, row)
	// A difference prints in the column's own places and shortens where the
	// column does. A percent change has places of its own: one, in every row, so
	// the changes line up whatever the column's numbers take.
	const changeFormat = show === 'change' ? { ...format, decimals: 1, shorten: false } : format
	const delta = {
		...deltaOf(presentNumber(current), presentNumber(against), show, changeFormat),
		negativeIsBetter: rule.negativeIsBetter,
	}
	const text = formatCardDelta(delta)
	if (!text) return undefined
	// A pivot column's name is measure___value1___value2; the title reads it as
	// the headers above the cell do, "Signups previous (CRM)".
	const [measure, ...values] = againstName.split('___')
	const label = values.length
		? `${measure} (${values.join(', ')})`
		: props.columnLabel?.(againstName) ?? againstName
	return {
		direction: deltaDirection(delta),
		toneClass: TONE_CLASSES[deltaTone(delta)],
		text,
		title: `${label}: ${_formatNumber(against, againstName, row)}`,
	}
}

// Each row's changes, worked out once per grid: a cell reads its own twice, and
// the column's width is read off all of them.
const rowChanges = computed(() =>
	(props.rows || []).map((row) => {
		const changes: Record<string, CellChange | undefined> = {}
		for (const [name, against] of Object.entries(againstColumns.value)) {
			changes[name] = changeOf(name, row[name], row[against], row)
		}
		return changes
	}),
)

const totalChanges = computed(() => {
	const totals = totalPerColumn.value
	const changes: Record<string, CellChange | undefined> = {}
	if (!totals) return changes
	for (const [name, against] of Object.entries(againstColumns.value)) {
		// A row with only one of the two numbers adds to one total and not the
		// other, so the totals no longer measure the same rows: no change then.
		const unpaired = (props.rows ?? []).some(
			(row) => (presentNumber(row[name]) === null) !== (presentNumber(row[against]) === null),
		)
		if (unpaired) continue
		changes[name] = changeOf(name, totals[name], totals[against], props.totals)
	}
	return changes
})

/** The room a column holds for its widest change, so every row's change lines up. */
const changeWidths = computed(() => {
	const widths: Record<string, string> = {}
	for (const name of Object.keys(againstColumns.value)) {
		const changes = [...rowChanges.value.map((row) => row[name]), totalChanges.value[name]]
		const longest = Math.max(0, ...changes.map((change) => change?.text.length ?? 0))
		// the arrow and its gap beside the text
		widths[name] = `calc(${longest}ch + 1rem)`
	}
	return widths
})

type CellPaint = Partial<CellFill> & { borderColor?: string }

/**
 * A filled cell renders its gridline in its own fill. The table's border is an
 * outline gray that separates two bare cells, and any other color over a fill
 * still cuts the block. Painting the border in the fill keeps the cell edge
 * where it was, so nothing reflows, and a run of filled cells reads as one block.
 */
function paint(fill: CellFill): CellPaint {
	return { ...fill, borderColor: fill.backgroundColor }
}

/**
 * What paints a cell. A rule verdict is a semantic class, a scale stop is a
 * resolved color, and one call hands back whichever applies so the cell binds
 * both the same way. A cell that nothing paints keeps the table's own grid.
 */
function getCellPaint(colName: string, val: any): CellPaint {
	const defaultScale = getDefaultColorScaleFill(colName, val)
	if (defaultScale) return paint(defaultScale)

	const rules = formattingRulesByColumn.value[colName]
	if (!rules?.length) return {}

	const ruleColor = matchedRuleColor(colName, val, rules)
	if (ruleColor) return paint(statusFill(ruleColor, tokens.value))

	const deviation = deviationPaint(colName, val)
	if (deviation) return paint(deviation)

	const scale = getColorScaleFillFromRules(colName, val, rules)
	if (scale) return paint(scale)

	return {}
}

const numberFormats = useTableNumberFormats(() => ({
	numberFormat: props.numberFormat,
	numberFormats: props.numberFormats,
	columnFormats: props.columnFormats,
	// a total prints to the places its column does, and an average may need more
	// of them than the rows above it
	rows: props.totals ? [...(props.rows || []), props.totals] : props.rows,
	numberColumns: visibleColumns.value.map((col) => col.name).filter(isNumberColumn),
}))

function _formatNumber(value: any, columnName?: string, row?: QueryResultRow) {
	const format = columnName
		? numberFormats.cell.value(columnName, row)
		: numberFormats.plain.value
	// A zero standing in for a missing number is still a number of this column,
	// so it prints in the column's own units.
	if (value === null || value === undefined) {
		return props.replaceNullsWithZeros ? format(0) : ''
	}
	return format(value)
}

function formatTotal(columnName: string) {
	const totals = totalPerColumn.value
	if (!totals || !(columnName in totals)) return ''
	return _formatNumber(totals[columnName], columnName, props.totals)
}

/**
 * Bring a column into view and mark it for a moment.
 *
 * The pane around the grid owns the find and asks for this. The grid owns where
 * a column sits, which is why the pane asks rather than reaching for the cell
 * itself. A grid rendered outside a pane registers with nobody and is never asked.
 */
function scrollToColumn(column_name: string) {
	nextTick(() => {
		const cell = $root.value?.querySelector(
			`td[data-column-name="${column_name}"]`,
		) as HTMLElement | null
		if (!cell) return
		cell.scrollIntoView({ inline: 'center', block: 'nearest' })
		cell.classList.add('bg-surface-gray-3')
		setTimeout(() => cell.classList.remove('bg-surface-gray-3'), 600)
	})
}

const pane = inject(RESULT_GRID_HOST, null)
onMounted(() => pane?.setGrid({ scrollToColumn }))
onBeforeUnmount(() => pane?.setGrid(undefined))

const showNewColumn = ref(false)
function toggleNewColumn() {
	showNewColumn.value = !showNewColumn.value
	// scroll towards the far right of the datatable
	nextTick(() => {
		if ($header.value) {
			const lastColumn = $header.value.querySelector('tr:last-child')
			if (lastColumn) {
				lastColumn.scrollIntoView({ behavior: 'smooth', inline: 'end' })
			}
		}
	})
}
</script>

<template>
	<div
		v-if="columns?.length || rows?.length"
		ref="$root"
		class="flex h-full w-full flex-col overflow-hidden text-sm"
	>
		<div class="w-full flex-1 overflow-y-auto">
			<table class="relative h-full w-full border-separate border-spacing-0">
				<thead ref="$header" class="sticky top-0 z-10 bg-surface-gray-1">
					<tr v-for="headerRow in headers">
						<td
							class="sticky left-0 z-[1] h-8 whitespace-nowrap border-b border-r bg-surface-gray-1 px-3"
							data-column-name="__index"
							width="1px"
						></td>
						<td
							v-for="(header, idx) in headerRow"
							:key="idx"
							class="h-8 border-b border-r"
							:class="[
								header.isLast && isNumberColumn(header.column.name)
									? 'text-right'
									: 'text-left',
								isStickyColumn(header.column.name)
									? 'sticky z-[1] bg-surface-gray-1'
									: '',
							]"
							:style="{
								...getStickyColumnStyle(header.column.name),
								...getColumnWidthStyle(header.column.name),
							}"
							:colspan="header.colspan"
							:data-column-name="header.column.name"
						>
							<DataTableColumn
								v-if="header.isLast"
								:label="header.label"
								:on-rename="
									props.onColumnRename
										? (newName) =>
												props.onColumnRename?.(header.column.name, newName)
										: undefined
								"
								:sort-order="props.sortOrder?.[header.column.name]"
								:on-sort-change="
									props.onSortChange
										? (direction) =>
												props.onSortChange?.(header.column.name, direction)
										: undefined
								"
							>
								<template #prefix>
									<slot name="header-prefix" :column="header.column" />
								</template>
								<template #suffix>
									<slot name="header-suffix" :column="header.column" />
								</template>
							</DataTableColumn>

							<div v-else class="flex items-center truncate px-2">
								{{ header.label }}
							</div>
						</td>

						<td v-if="props.enableNewColumn" class="h-8 border-b border-r">
							<Button
								v-if="!showNewColumn"
								variant="ghost"
								class="!min-w-10 !w-full"
								@click="toggleNewColumn"
							>
								<template #icon>
									<Plus class="size-4 text-ink-gray-6" :stroke-width="1.5" />
								</template>
							</Button>
							<slot
								v-if="showNewColumn"
								name="new-column-editor"
								:toggle="toggleNewColumn"
							/>
						</td>

						<td
							v-if="props.showRowTotals"
							class="h-8 border-b border-r px-3 text-right"
							width="1px"
						>
							<div class="whitespace-nowrap pl-3 text-sm-medium text-ink-gray-7">
								{{ __('Total') }}
							</div>
						</td>
					</tr>
				</thead>
				<tbody
					:class="
						props.filtering ? 'opacity-60 transition-opacity' : 'transition-opacity'
					"
				>
					<tr
						v-for="(row, idx) in props.rows?.slice(0, pagination.endIndex.value)"
						:key="idx"
					>
						<td
							class="tnum sticky left-0 z-[1] h-8 whitespace-nowrap border-b border-r bg-surface-base px-3 text-right text-xs"
							width="1px"
							height="30px"
						>
							{{ idx + pagination.rowDisplayOffset.value + 1 }}
						</td>

						<td
							v-for="col in visibleColumns"
							class="group/cell h-8 border-b border-r px-3 text-ink-gray-7 leading-5 py-1.5"
							:class="[
								getTextWrapClass(col.name),
								isNumberColumn(col.name) ? 'tnum text-right' : 'text-left',
								isNumberColumn(col.name) && props.onDrilldown
									? 'cursor-pointer hover:ring-1 hover:ring-inset hover:ring-outline-gray-4'
									: '',
								isStickyColumn(col.name) ? 'sticky z-[1] bg-surface-base' : '',
							]"
							:style="{
								...getStickyColumnStyle(col.name),
								...getColumnWidthStyle(col.name),
								...getCellPaint(col.name, row[col.name]),
							}"
							:title="cellTitle(col.name, row[col.name])"
							height="30px"
							@click="
								isNumberColumn(col.name) && props.onDrilldown?.(col, row, $event)
							"
						>
							<div
								v-if="cellBar(col.name, row[col.name])"
								class="flex items-center gap-2"
							>
								<span class="h-4 min-w-8 flex-1">
									<span
										class="block h-full rounded-r-[2px]"
										:style="{
											width: `${cellBar(col.name, row[col.name])!.width}%`,
											backgroundColor: 'var(--surface-blue-3)',
										}"
									></span>
								</span>
								<span
									class="shrink-0"
									:style="{
										minWidth: cellBar(col.name, row[col.name])!.labelWidth,
									}"
								>
									{{ _formatNumber(row[col.name], col.name, row) }}
								</span>
								<TableChange
									v-if="changeWidths[col.name]"
									:change="rowChanges[idx][col.name]"
									:width="changeWidths[col.name]"
									:filled="
										!!getCellPaint(col.name, row[col.name]).backgroundColor
									"
								/>
							</div>
							<div
								v-else-if="changeWidths[col.name]"
								class="flex items-center justify-end gap-2"
							>
								<span class="truncate">
									{{ _formatNumber(row[col.name], col.name, row) }}
								</span>
								<TableChange
									:change="rowChanges[idx][col.name]"
									:width="changeWidths[col.name]"
									:filled="
										!!getCellPaint(col.name, row[col.name]).backgroundColor
									"
								/>
							</div>
							<template v-else-if="isNumberColumn(col.name)">
								{{ _formatNumber(row[col.name], col.name, row) }}
							</template>
							<!-- the whole value is the control, so a link needs no column
							     of its own. The icon marks the one that leaves, and it
							     is shown only under the pointer: a column where every
							     row links would otherwise be a column of icons. Its
							     space is held either way, so nothing shifts on hover.

							     The cell is what is pointed at, not the text: a value
							     short of the column's width would otherwise leave the
							     icon out of reach of most of the cell. The group is
							     named for it, because a card names a hover group of
							     its own around the whole table and a bare
							     `group-hover` answers whichever ancestor has the
							     class. -->
							<a
								v-else-if="linkOf(col, row)"
								:href="linkOf(col, row)"
								target="_blank"
								rel="noopener noreferrer"
								class="inline-flex max-w-full items-center gap-1 hover:underline"
							>
								<span class="truncate">{{ row[col.name] }}</span>
								<ExternalLink
									class="size-3 shrink-0 text-ink-gray-5 opacity-0 transition-opacity group-hover/cell:opacity-100"
									stroke-width="1.5"
								/>
							</a>

							<template v-else>
								{{ row[col.name] }}
							</template>
						</td>

						<td v-if="props.enableNewColumn" class="h-8 border-b border-r px-3"></td>

						<td
							v-if="props.showRowTotals"
							class="tnum h-8 whitespace-nowrap border-b border-r px-3 text-right font-bold"
						>
							{{
								totalPerRow
									? numberFormats.rowTotal.value(row)(totalPerRow[idx])
									: ''
							}}
						</td>
					</tr>

					<!-- The cells hold the closing rule, not the row: under
					     `border-separate` a border on a `tr` is never painted. -->
					<tr
						v-if="props.showColumnTotals && totalPerColumn"
						class="sticky bottom-0 bg-surface-base"
					>
						<td class="h-8 whitespace-nowrap border-b border-r border-t px-3"></td>
						<td
							v-for="col in visibleColumns"
							class="h-8 truncate border-b border-r border-t px-3 font-bold text-ink-gray-7"
							:class="[
								isNumberColumn(col.name) ? 'tnum text-right' : 'text-left',
								isStickyColumn(col.name) ? 'sticky z-[1] bg-surface-base' : '',
							]"
							:style="{
								...getStickyColumnStyle(col.name),
								...getColumnWidthStyle(col.name),
							}"
						>
							<div
								v-if="changeWidths[col.name]"
								class="flex items-center justify-end gap-2"
							>
								<span class="truncate">
									{{ formatTotal(col.name) }}
								</span>
								<TableChange
									:change="totalChanges[col.name]"
									:width="changeWidths[col.name]"
								/>
							</div>
							<template v-else>
								{{ formatTotal(col.name) }}
							</template>
						</td>

						<td
							v-if="props.showRowTotals"
							class="tnum h-8 whitespace-nowrap border-b border-r border-t px-3 text-right font-bold"
						>
							{{
								totalColumnTotal === undefined
									? ''
									: numberFormats.rowTotal.value()(totalColumnTotal)
							}}
						</td>
					</tr>

					<tr height="99%" class="border-b"></tr>
				</tbody>
			</table>
		</div>
		<slot name="footer">
			<DataTableFooter>
				<template v-if="$slots['footer-left']" #left>
					<slot name="footer-left" />
				</template>
			</DataTableFooter>
		</slot>
	</div>

	<div v-else class="flex h-full w-full items-center justify-center">
		<div class="flex flex-col items-center gap-2">
			<Table2Icon class="h-16 w-16 text-ink-gray-2" stroke-width="1.5" />
			<p class="text-center text-ink-gray-4">No data to display.</p>
		</div>
	</div>

	<LoadingOverlay v-if="props.loading && !props.filtering" />
</template>
