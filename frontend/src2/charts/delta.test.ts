import { describe, expect, it } from 'vitest'
import { gapOf } from './delta'

describe('the gap between a number and what it is measured against', () => {
	// @feature charts.table-change-from
	it('reads a change as a percent of the earlier number, and a difference in its units', () => {
		expect(gapOf(2890, 3147)).toBeCloseTo(-8.17, 2)
		expect(gapOf(-50, -100)).toBe(50)
		expect(gapOf(2890, 3147, 'delta')).toBe(-257)
	})

	// @feature charts.table-change-from
	it('has no gap for a missing number, and no percent of 0', () => {
		expect(gapOf(null, 10)).toBe(null)
		expect(gapOf(10, null, 'delta')).toBe(null)
		expect(gapOf(10, 0)).toBe(null)
		expect(gapOf(10, 0, 'delta')).toBe(10)
	})
})
