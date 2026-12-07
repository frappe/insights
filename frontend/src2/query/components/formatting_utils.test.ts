import { afterEach, describe, expect, it, vi } from 'vitest'
import {
	applyDateRule,
	applyRankRule,
	rulesByColumn,
	type date_rules,
	type FormattingMode,
	type rank_rules,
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
