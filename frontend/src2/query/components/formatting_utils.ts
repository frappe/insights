import { Column } from '../../types/query.types'
import type { NumberComparisonShow } from '../../types/chart.types'

export type ConditionalColor = 'red' | 'amber' | 'green'

export type FormatGroupArgs = {
	formats: FormattingMode[]
	columns: Column[]
}

export type ConditionalOperator = '<' | '<=' | '=' | '>=' | '>' | '!='

export type TextOperator =
	| 'contains'
	| 'not_contains'
	| 'starts_with'
	| 'ends_with'
	| 'equals_text'
	| 'not_equals_text'
	| 'is_empty'
	| 'is_not_empty'

export type DateOperator =
	| 'is_today'
	| 'is_yesterday'
	| 'is_tomorrow'
	| 'is_this_week'
	| 'is_last_week'
	| 'is_next_week'
	| 'is_this_month'
	| 'is_last_month'
	| 'is_next_month'
	| 'is_this_year'
	| 'is_last_year'
	| 'is_next_year'
	| 'date_between'
	| 'date_before'
	| 'date_after'

export type RankOperator =
	| 'top_n'
	| 'bottom_n'
	| 'top_percent'
	| 'bottom_percent'
	| 'above_average'
	| 'below_average'

export type color_scale = {
	mode: 'color_scale'
	column: Column
	colorScale?: string
	scaleScope?: 'global' | 'local'
	value: number | undefined
}

// highlight cell rules
export type cell_rules = {
	mode: 'cell_rules'
	column: Column
	color?: string
	operator?: ConditionalOperator
	value: number | undefined
}

export type text_rules = {
	mode: 'text_rules'
	column: Column
	color: string
	operator: TextOperator
	value: string | undefined
}

export type date_rules = {
	mode: 'date_rules'
	column: Column
	color: string
	operator: DateOperator
	value?: string | Date | [Date, Date] | undefined
}

export type rank_rules = {
	mode: 'rank_rules'
	column: Column
	color: string
	operator: RankOperator
	value: number | undefined
}

/** What a column's normal is: the median by default, which one outlier cannot move. */
export type DeviationBaseline = 'median' | 'average'

/**
 * Tints a cell that sits clearly above or below its own column's normal, and
 * leaves the cells near it plain. Each threshold is a percent of the baseline.
 */
export type deviation_rules = {
	mode: 'deviation_rules'
	column: Column
	baseline?: DeviationBaseline
	/** How far from the baseline, in percent, a light tint starts. Defaults to 10. */
	threshold?: number
	/** How far from the baseline, in percent, the tint deepens. Defaults to 25. */
	strongThreshold?: number
}

/** A bar behind each number, scaled to the column's largest value. */
export type data_bars = {
	mode: 'data_bars'
	column: Column
}

/**
 * Prints a column's number with, after it, its gap to a second column the query
 * returns, such as last period's number, and hides that second column from the
 * grid. `show` and `negativeIsBetter` mean what they mean on a number card.
 */
export type change_rules = {
	mode: 'change_rules'
	column: Column
	/** The column the gap is measured from. */
	against: Column
	/** `change` as a percent of `against`, `delta` in the column's own units. Defaults to `change`. */
	show?: NumberComparisonShow
	/** Colors a fall as good news, for a number such as cost or churn. */
	negativeIsBetter?: boolean
}

/**
 * What the dialog's Format Type picks. Highlight cells covers the value, rank,
 * text and date rules a column's type allows; each of the others is one mode.
 */
export type FormatType =
	| 'cell_rules'
	| 'color_scale'
	| 'deviation_rules'
	| 'data_bars'
	| 'change_rules'

// rule and color scale based coloring of cell
export type FormattingMode =
	| color_scale
	| cell_rules
	| text_rules
	| date_rules
	| rank_rules
	| deviation_rules
	| data_bars
	| change_rules

/**
 * ibis pivots to `{measure}___{value1}___{value2}`, so the measure is the first
 * part and a dimension value is any part after it.
 */
function measureOf(columnName: string): string {
	return columnName.includes('___') ? columnName.split('___')[0] : columnName
}

/**
 * Which rules paint which column. A rule names one of three things, and each is
 * a whole name rather than a fragment:
 *
 *   "Revenue___Women"  the rendered column itself
 *   "Revenue"          the measure behind every one of a pivot's columns
 *   "Women"            the dimension value one pivot column stands for
 *
 * A rule that names none of them paints nothing. It used to widen to every
 * numeric column, which turns one stale name into a colored table and reads as
 * a fault in the palette rather than in the rule.
 */
export function rulesByColumn(
	formats: FormattingMode[] | undefined,
	columnNames: string[],
): Record<string, FormattingMode[]> {
	const result: Record<string, FormattingMode[]> = {}
	if (!formats?.length) return result

	formats.forEach((format) => {
		const target = 'column' in format ? format.column?.column_name : null
		if (!target) return

		columnNames
			.filter(
				(name) =>
					name === target || measureOf(name) === target || name.endsWith(`___${target}`),
			)
			.forEach((name) => {
				;(result[name] ??= []).push(format)
			})
	})

	return result
}

/**
 * The rendered column a change rule measures one column's gap from, or nothing
 * when the query does not return it. A pivot renders a measure once per value,
 * `Revenue___India`, so a rule that names the measure `Revenue previous` reads
 * `Revenue previous___India` there: the measure part is swapped and the values
 * kept. A name with values of its own is a rendered column and is taken as is.
 */
export function againstColumnOf(
	columnName: string,
	rule: Pick<change_rules, 'against'>,
	columnNames: string[],
): string | undefined {
	const against = rule.against?.column_name
	if (!against) return undefined
	const values = columnName.split('___').slice(1)
	const name = against.includes('___') ? against : [against, ...values].join('___')
	if (name === columnName || !columnNames.includes(name)) return undefined
	return name
}

/**
 * Which column each change rule reads its gap from, by the column it prints in.
 * A column reads one change; a column another one reads from is not shown.
 */
export function changeColumns(
	rules: Record<string, FormattingMode[]>,
	columnNames: string[],
): Record<string, string> {
	const result: Record<string, string> = {}
	for (const [name, formats] of Object.entries(rules)) {
		const rule = formats.find((format) => format.mode === 'change_rules')
		if (!rule) continue
		const against = againstColumnOf(name, rule as change_rules, columnNames)
		if (against) result[name] = against
	}
	// a column that is hidden prints nothing, so it cannot hold a change either
	const hidden = new Set(Object.values(result))
	for (const name of Object.keys(result)) if (hidden.has(name)) delete result[name]
	return result
}

/** The columns change rules read from, which a grid leaves out. */
export function hiddenColumns(
	formats: FormattingMode[] | undefined,
	columnNames: string[],
): Set<string> {
	return new Set(Object.values(changeColumns(rulesByColumn(formats, columnNames), columnNames)))
}

// helper functions for date comparison
function isSameDay(date1: Date, date2: Date): boolean {
	return (
		date1.getDate() === date2.getDate() &&
		date1.getMonth() === date2.getMonth() &&
		date1.getFullYear() === date2.getFullYear()
	)
}

function isSameWeek(date1: Date, date2: Date): boolean {
	const week1 = getWeekNumber(date1)
	const week2 = getWeekNumber(date2)
	return week1.week === week2.week && week1.year === week2.year
}

function getWeekNumber(date: Date): { week: number; year: number } {
	const d = new Date(date)
	d.setHours(0, 0, 0, 0)
	d.setDate(d.getDate() + 4 - (d.getDay() || 7))
	const yearStart = new Date(d.getFullYear(), 0, 1)
	const weekNumber = Math.ceil(((d.getTime() - yearStart.getTime()) / 86400000 + 1) / 7)
	return { week: weekNumber, year: d.getFullYear() }
}

//convert the given input to number
export function useNumber(num: any) {
	const valueStr = String(num)
	const cleanVal = valueStr.replace(/,|\s/g, '')
	const result = parseFloat(cleanVal)
	if (isNaN(result)) {
		return null
	}
	return result
}

/**
 * The numbers a column holds. An empty cell holds none: it does not count
 * towards a baseline or a maximum, even where the table prints it as 0.
 */
function presentNumbers(values: any[]): number[] {
	return values
		.filter((value) => value !== null && value !== undefined && value !== '')
		.map(useNumber)
		.filter((value): value is number => value !== null)
}

export function columnBaseline(
	values: any[],
	baseline: DeviationBaseline = 'median',
): number | undefined {
	const numbers = presentNumbers(values).sort((a, b) => a - b)
	if (!numbers.length) return undefined
	if (baseline === 'average') {
		return numbers.reduce((sum, value) => sum + value, 0) / numbers.length
	}
	const middle = Math.floor(numbers.length / 2)
	return numbers.length % 2 ? numbers[middle] : (numbers[middle - 1] + numbers[middle]) / 2
}

export type Deviation = {
	direction: 'above' | 'below'
	/** 0 is near the baseline and stays plain, 1 is a light tint, 2 a deep one. */
	strength: 0 | 1 | 2
	/** How far from the baseline, as a percent of it. */
	percent: number
}

export const DEFAULT_DEVIATION_THRESHOLDS = [10, 25] as const

/**
 * How far a value sits from its column's baseline. Nothing for an empty cell, or
 * for a baseline of 0, which no distance can be a percent of.
 */
export function deviationOf(
	value: any,
	baseline: number | undefined,
	rule: Pick<deviation_rules, 'threshold' | 'strongThreshold'>,
): Deviation | undefined {
	const number = presentNumbers([value])[0]
	if (number === undefined || baseline === undefined || baseline === 0) return undefined

	const [defaultLight, defaultStrong] = DEFAULT_DEVIATION_THRESHOLDS
	const thresholds = [rule.threshold ?? defaultLight, rule.strongThreshold ?? defaultStrong]
	const [light, strong] = thresholds.map((t) => Math.max(0, t)).sort((a, b) => a - b)

	// Rounded so a value exactly on a threshold lands on it, not a float's width short.
	const percent = Math.round((Math.abs(number - baseline) / Math.abs(baseline)) * 1e6) / 1e4
	return {
		direction: number >= baseline ? 'above' : 'below',
		// a value on the baseline is normal, whatever the thresholds say
		strength: percent === 0 ? 0 : percent >= strong ? 2 : percent >= light ? 1 : 0,
		percent,
	}
}

/** The largest number in a column, which a full bar stands for. */
export function columnMax(values: any[]): number | undefined {
	const numbers = presentNumbers(values)
	return numbers.length ? Math.max(...numbers) : undefined
}

/**
 * A bar's length, as a percent of the cell. An empty cell, a value of 0 or less,
 * and a column with nothing above 0 draw no bar.
 */
export function barWidth(value: any, max: number | undefined): number | undefined {
	const number = presentNumbers([value])[0]
	if (number === undefined || max === undefined || max <= 0 || number <= 0) return undefined
	return Math.min(100, (number / max) * 100)
}

export function applyRule(value: any, rule: cell_rules): boolean {
	const numberVal = useNumber(value)
	if (numberVal === null) return false
	switch (rule.operator) {
		case '<':
			return numberVal < (rule.value as number)
		case '<=':
			return numberVal <= (rule.value as number)
		case '=':
			return numberVal === (rule.value as number)
		case '>':
			return numberVal > (rule.value as number)
		case '>=':
			return numberVal >= (rule.value as number)
		case '!=':
			return numberVal !== (rule.value as number)
		default:
			return false
	}
}

export function applyTextRule(value: any, rule: text_rules): boolean {
	// an empty cell holds no text, not the word "null"
	const textVal = String(value ?? '').toLowerCase()
	const ruleValue = String(rule.value || '').toLowerCase()

	switch (rule.operator) {
		case 'contains':
			return textVal.includes(ruleValue)
		case 'not_contains':
			return !textVal.includes(ruleValue)
		case 'starts_with':
			return textVal.startsWith(ruleValue)
		case 'ends_with':
			return textVal.endsWith(ruleValue)
		case 'equals_text':
			return textVal === ruleValue
		case 'not_equals_text':
			return textVal !== ruleValue
		case 'is_empty':
			return textVal.trim() === ''
		case 'is_not_empty':
			return textVal.trim() !== ''
		default:
			return false
	}
}

export function applyDateRule(value: any, rule: date_rules): boolean {
	// `new Date(null)` is 1 January 1970, which is before most dates a rule names
	if (value === null) return false
	const dateVal = new Date(value)
	if (isNaN(dateVal.getTime())) return false

	const today = new Date()
	const yesterday = new Date(today)
	yesterday.setDate(today.getDate() - 1)
	const tomorrow = new Date(today)
	tomorrow.setDate(today.getDate() + 1)

	switch (rule.operator) {
		case 'is_today':
			return isSameDay(dateVal, today)
		case 'is_yesterday':
			return isSameDay(dateVal, yesterday)
		case 'is_tomorrow':
			return isSameDay(dateVal, tomorrow)
		case 'is_this_week':
			return isSameWeek(dateVal, today)
		case 'is_last_week':
			const lastWeek = new Date(today)
			lastWeek.setDate(today.getDate() - 7)
			return isSameWeek(dateVal, lastWeek)
		case 'is_next_week':
			const nextWeek = new Date(today)
			nextWeek.setDate(today.getDate() + 7)
			return isSameWeek(dateVal, nextWeek)
		case 'is_this_month':
			return (
				dateVal.getMonth() === today.getMonth() &&
				dateVal.getFullYear() === today.getFullYear()
			)
		case 'is_last_month':
			const lastMonth = new Date(today.getFullYear(), today.getMonth() - 1, 1)
			return (
				dateVal.getMonth() === lastMonth.getMonth() &&
				dateVal.getFullYear() === lastMonth.getFullYear()
			)
		case 'is_next_month':
			const nextMonth = new Date(today.getFullYear(), today.getMonth() + 1, 1)
			return (
				dateVal.getMonth() === nextMonth.getMonth() &&
				dateVal.getFullYear() === nextMonth.getFullYear()
			)
		case 'is_this_year':
			return dateVal.getFullYear() === today.getFullYear()
		case 'is_last_year':
			return dateVal.getFullYear() === today.getFullYear() - 1
		case 'is_next_year':
			return dateVal.getFullYear() === today.getFullYear() + 1
		case 'date_between':
			if (Array.isArray(rule.value) && rule.value.length === 2) {
				const [start, end] = rule.value.map((date) => new Date(date))
				return dateVal >= start && dateVal <= end
			}
			return false
		case 'date_before':
			const beforeDate = new Date(rule.value as string)
			return dateVal < beforeDate
		case 'date_after':
			const afterDate = new Date(rule.value as string)
			return dateVal > afterDate
		default:
			return false
	}
}

export function applyRankRule(value: any, rule: rank_rules, allValues: number[]): boolean {
	const numVal = useNumber(value)
	if (numVal === null) return false
	const numericValues = [...allValues].sort((a, b) => b - a)

	if (numericValues.length === 0) return false

	const n = rule.value || 0
	const average = numericValues.reduce((sum, val) => sum + val, 0) / numericValues.length
	// The "How many" box takes any number, so a count keeps to 0..length rows.
	const length = numericValues.length
	const rows = (count: number) => Math.max(0, Math.min(length, Math.floor(count)))
	const percentRows = rows(Math.ceil((n / 100) * length))
	// todo: use custom expression
	switch (rule.operator) {
		case 'top_n':
			return numericValues.slice(0, rows(n)).includes(numVal)
		case 'bottom_n':
			return numericValues.slice(length - rows(n)).includes(numVal)
		case 'top_percent':
			return numericValues.slice(0, percentRows).includes(numVal)
		case 'bottom_percent':
			return numericValues.slice(length - percentRows).includes(numVal)
		case 'above_average':
			return numVal > average
		case 'below_average':
			return numVal < average
		default:
			return false
	}
}
