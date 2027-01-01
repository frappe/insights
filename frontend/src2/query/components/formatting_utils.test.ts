import { afterEach, describe, expect, it, vi } from 'vitest'
import {
	applyDateRule,
	applyRankRule,
	applyTextRule,
	againstColumnOf,
	barWidth,
	changeColumns,
	columnBaseline,
	columnMax,
	deviationOf,
	rulesByColumn,
	type date_rules,
	type FormattingMode,
	type rank_rules,
	type text_rules,
} from './formatting_utils'

const PIVOT = ['category', 'Revenue___Men', 'Items___Men', 'Revenue___Women', 'Items___Women']

const rule = (columnName: string) =>
	({
		mode: 'color_scale',
		column: { column_name: columnName },
		value: undefined,
	}) as unknown as FormattingMode

describe('routing a rule to its columns', () => {
	// @feature charts.table-conditional-formatting
	it('names the rendered column itself', () => {
		expect(Object.keys(rulesByColumn([rule('Revenue___Women')], PIVOT))).toEqual([
			'Revenue___Women',
		])
	})

	// @feature charts.table-conditional-formatting
	it('names the measure behind every one of a pivot column', () => {
		expect(Object.keys(rulesByColumn([rule('Revenue')], PIVOT))).toEqual([
			'Revenue___Men',
			'Revenue___Women',
		])
	})

	// @feature charts.table-conditional-formatting
	it('names the dimension value one pivot column stands for', () => {
		expect(Object.keys(rulesByColumn([rule('Women')], PIVOT))).toEqual([
			'Revenue___Women',
			'Items___Women',
		])
	})

	// @feature charts.table-conditional-formatting
	it('paints nothing when it names nothing', () => {
		expect(rulesByColumn([rule('Profit')], PIVOT)).toEqual({})
		expect(rulesByColumn([rule('Revenue___Other')], PIVOT)).toEqual({})
	})

	// @feature charts.table-conditional-formatting
	it('matches a plain column when the table does not pivot', () => {
		expect(Object.keys(rulesByColumn([rule('Revenue')], ['category', 'Revenue']))).toEqual([
			'Revenue',
		])
	})

	// @feature charts.table-conditional-formatting
	it('stacks every rule that names a column', () => {
		const rules = [rule('Revenue'), rule('Revenue___Women')]
		expect(rulesByColumn(rules, PIVOT)['Revenue___Women']).toHaveLength(2)
		expect(rulesByColumn(rules, PIVOT)['Revenue___Men']).toHaveLength(1)
	})

	// @feature charts.table-conditional-formatting
	it('has nothing to route without rules', () => {
		expect(rulesByColumn(undefined, PIVOT)).toEqual({})
		expect(rulesByColumn([], PIVOT)).toEqual({})
	})
})

describe('highlighting by text', () => {
	const textRule = (operator: text_rules['operator'], value = '') =>
		({
			mode: 'text_rules',
			column: { column_name: 'x' },
			color: 'red',
			operator,
			value,
		}) as text_rules
	const highlighted = (rule: text_rules) =>
		[null, '', 'Nullify'].filter((v) => applyTextRule(v, rule))

	// @feature query.conditional-formatting
	it('reads a missing value as an empty cell, not as the word null', () => {
		expect(highlighted(textRule('is_empty'))).toEqual([null, ''])
		expect(highlighted(textRule('is_not_empty'))).toEqual(['Nullify'])
		expect(highlighted(textRule('contains', 'null'))).toEqual(['Nullify'])
		expect(highlighted(textRule('not_contains', 'null'))).toEqual([null, ''])
	})
})

describe('highlighting by date', () => {
	const dateRule = (operator: date_rules['operator']) =>
		({ mode: 'date_rules', column: { column_name: 'd' }, color: 'red', operator }) as date_rules

	afterEach(() => {
		vi.useRealTimers()
	})

	// @feature query.conditional-formatting
	it('finds last month on the last day of a longer month', () => {
		vi.useFakeTimers()
		vi.setSystemTime(new Date(2026, 2, 31, 12))
		expect(applyDateRule(new Date(2026, 1, 15), dateRule('is_last_month'))).toBe(true)
		expect(applyDateRule(new Date(2026, 2, 10), dateRule('is_last_month'))).toBe(false)
	})

	// @feature query.conditional-formatting
	it('finds next month on the last day of a longer month', () => {
		vi.useFakeTimers()
		vi.setSystemTime(new Date(2026, 0, 31, 12))
		expect(applyDateRule(new Date(2026, 1, 15), dateRule('is_next_month'))).toBe(true)
		expect(applyDateRule(new Date(2026, 2, 10), dateRule('is_next_month'))).toBe(false)
	})

	// @feature query.conditional-formatting
	it('leaves a missing date out of a before rule', () => {
		const before = { ...dateRule('date_before'), value: '2026-01-01' }
		expect(applyDateRule('2025-12-31 00:00:00', before)).toBe(true)
		expect(applyDateRule(null, before)).toBe(false)
	})
})

describe('highlighting by rank', () => {
	const VALUES = [10, 20, 30, 40, 50]
	const rankRule = (operator: rank_rules['operator'], value: number | undefined) =>
		({
			mode: 'rank_rules',
			column: { column_name: 'x' },
			color: 'red',
			operator,
			value,
		}) as rank_rules
	const highlighted = (rule: rank_rules) => VALUES.filter((v) => applyRankRule(v, rule, VALUES))

	// @feature query.conditional-formatting
	it('highlights nothing when a bottom rule has no count', () => {
		for (const operator of ['bottom_n', 'bottom_percent'] as const) {
			expect(highlighted(rankRule(operator, 0))).toEqual([])
			expect(highlighted(rankRule(operator, undefined))).toEqual([])
		}
	})

	// @feature query.conditional-formatting
	it('reads a negative or fractional count as whole rows in the column', () => {
		expect(highlighted(rankRule('top_n', -2))).toEqual([])
		expect(highlighted(rankRule('top_percent', -20))).toEqual([])
		expect(highlighted(rankRule('bottom_n', 0.5))).toEqual([])
		expect(highlighted(rankRule('bottom_n', 2.7))).toEqual([10, 20])
		expect(highlighted(rankRule('top_n', 9))).toEqual(VALUES)
	})

	// @feature query.conditional-formatting
	it('highlights the lowest values for a bottom rule', () => {
		expect(highlighted(rankRule('bottom_n', 2))).toEqual([10, 20])
		expect(highlighted(rankRule('bottom_percent', 40))).toEqual([10, 20])
	})
})

describe("comparing a cell with its column's normal", () => {
	// A week of rates with one outlier, as a signup table has: 16.3 is the week
	// a campaign brought in sites that never came back.
	const RATES = [24.2, 23.2, 25.7, 26.2, 24.4, 25.7, 24.7, 22.5, 16.3, 24.6, 24.9]
	const defaults = {}

	// @feature charts.table-deviation-formatting
	it('takes the median, which one outlier does not move', () => {
		expect(columnBaseline(RATES)).toBe(24.6)
		expect(columnBaseline(RATES, 'average')).toBeCloseTo(23.85, 2)
		expect(columnBaseline([1, 2, 3, 100])).toBe(2.5)
	})

	// @feature charts.table-deviation-formatting
	it('tints only what is clearly away, light from 10% and deep from 25%', () => {
		const median = columnBaseline(RATES)
		const strengths = RATES.map((value) => deviationOf(value, median, defaults)!.strength)
		expect(strengths).toEqual([0, 0, 0, 0, 0, 0, 0, 0, 2, 0, 0])
		expect(deviationOf(16.3, median, defaults)).toEqual({
			direction: 'below',
			strength: 2,
			percent: 33.7398,
		})
		expect(deviationOf(27.5, 25, defaults)).toMatchObject({ direction: 'above', strength: 1 })
		expect(deviationOf(22.5, 25, defaults)).toMatchObject({ direction: 'below', strength: 1 })
		expect(deviationOf(31.25, 25, defaults)).toMatchObject({ direction: 'above', strength: 2 })
		expect(deviationOf(27.4, 25, defaults)!.strength).toBe(0)
	})

	// @feature charts.table-deviation-formatting
	it('reads the thresholds the author set, in either order', () => {
		const wide = { threshold: 25, strongThreshold: 50 }
		expect(deviationOf(30, 25, wide)!.strength).toBe(0)
		expect(deviationOf(32, 25, wide)!.strength).toBe(1)
		expect(deviationOf(38, 25, wide)!.strength).toBe(2)
		expect(deviationOf(38, 25, { threshold: 50, strongThreshold: 25 })!.strength).toBe(2)
		expect(deviationOf(25, 25, { threshold: -5 })!.strength).toBe(0)
		expect(deviationOf(25.5, 25, { threshold: -5 })!.strength).toBe(1)
	})

	// @feature charts.table-deviation-formatting
	it('leaves an empty cell out of the baseline and gives it no tint', () => {
		expect(columnBaseline([10, null, undefined, '', 20, 30])).toBe(20)
		expect(columnBaseline([null, undefined])).toBeUndefined()
		expect(deviationOf(null, 20, defaults)).toBeUndefined()
		expect(deviationOf(undefined, 20, defaults)).toBeUndefined()
		expect(deviationOf(0, 20, defaults)).toMatchObject({ direction: 'below', strength: 2 })
	})

	// @feature charts.table-deviation-formatting
	it('tints nothing in a column of one value or one row', () => {
		const same = [5, 5, 5]
		expect(same.map((v) => deviationOf(v, columnBaseline(same), defaults)!.strength)).toEqual([
			0, 0, 0,
		])
		expect(deviationOf(7, columnBaseline([7]), defaults)!.strength).toBe(0)
	})

	// @feature charts.table-deviation-formatting
	it('measures nothing against a baseline of 0', () => {
		expect(deviationOf(3, 0, defaults)).toBeUndefined()
		expect(deviationOf(0, columnBaseline([0, 0, 0]), defaults)).toBeUndefined()
	})

	// @feature charts.table-deviation-formatting
	it('reads a loss below a negative baseline as below it', () => {
		expect(deviationOf(-150, -100, defaults)).toMatchObject({ direction: 'below', strength: 2 })
		expect(deviationOf(-80, -100, defaults)).toMatchObject({ direction: 'above', strength: 1 })
	})
})

describe('a bar in each cell', () => {
	// @feature charts.table-data-bars
	it("scales each bar to the column's largest value", () => {
		const signups = [2890, 4752, 3147, null]
		const max = columnMax(signups)
		expect(max).toBe(4752)
		expect(barWidth(4752, max)).toBe(100)
		expect(barWidth(2376, max)).toBe(50)
	})

	// @feature charts.table-data-bars
	it('draws no bar for an empty cell, a value of 0 or less, or a column with nothing above 0', () => {
		expect(barWidth(null, 10)).toBeUndefined()
		expect(barWidth(0, 10)).toBeUndefined()
		expect(barWidth(-4, 10)).toBeUndefined()
		expect(barWidth(5, columnMax([0, -2, null]))).toBeUndefined()
		expect(columnMax([null, undefined])).toBeUndefined()
	})
})

describe('a column read against another', () => {
	const names = ['country', 'Signups___India', 'Signups previous___India', 'Signups___Egypt']
	const against = (name: string) => ({ against: { column_name: name } }) as any

	// @feature charts.table-change-from
	it('reads each pivot column against the compared measure under the same values', () => {
		expect(againstColumnOf('Signups___India', against('Signups previous'), names)).toBe(
			'Signups previous___India',
		)
		// Egypt has no previous column, so it shows its number alone
		expect(againstColumnOf('Signups___Egypt', against('Signups previous'), names)).toBe(
			undefined,
		)
	})

	// @feature charts.table-change-from
	it('takes a rendered column as it is named, and never a column against itself', () => {
		expect(againstColumnOf('Signups___Egypt', against('Signups previous___India'), names)).toBe(
			'Signups previous___India',
		)
		expect(againstColumnOf('Signups', against('Signups'), ['Signups'])).toBe(undefined)
	})

	// @feature charts.table-change-from
	it('hides a compared column, and prints no change in a column that is hidden', () => {
		const rule = (column: string, from: string) =>
			({
				mode: 'change_rules',
				column: { column_name: column },
				against: { column_name: from },
			}) as FormattingMode
		const columns = ['This week', 'Last week', 'Two weeks ago']
		const rules = rulesByColumn(
			[rule('This week', 'Last week'), rule('Last week', 'Two weeks ago')],
			columns,
		)
		expect(changeColumns(rules, columns)).toEqual({ 'This week': 'Last week' })
	})
})
