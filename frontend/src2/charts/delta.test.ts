import { deltaDirection, deltaTone, formatCardDelta } from 'frappe-ui/charts'
import { describe, expect, it } from 'vitest'
import { deltaOf } from './delta'
import { numberFormatOf } from './number_format'

const plain = numberFormatOf(null, { measure_name: 'Signups' })
const percent = numberFormatOf(null, { measure_name: 'Paid', format: 'percent' })
const read = (delta: ReturnType<typeof deltaOf>) => [
	deltaDirection(delta),
	deltaTone(delta),
	formatCardDelta(delta),
]

describe('a gap printed the way a number card prints it', () => {
	// @feature charts.table-change-from
	it('reads a change as a percent of the earlier number, and a difference in its units', () => {
		expect(read(deltaOf(2890, 3147, 'change', plain))).toEqual(['down', 'negative', '8.17%'])
		expect(read(deltaOf(2890, 3147, 'delta', plain))).toEqual(['down', 'negative', '257'])
	})

	// @feature charts.table-change-from
	it("reads a percent's difference in points", () => {
		expect(read(deltaOf(0.412, 0.389, 'delta', percent))).toEqual(['up', 'positive', '2.3 pts'])
	})

	// @feature charts.table-change-from
	it('has no gap for a missing number, and no percent of 0', () => {
		expect(deltaOf(null, 10, 'change', plain).delta).toBe(null)
		expect(deltaOf(10, null, 'delta', plain).delta).toBe(null)
		expect(deltaOf(10, 0, 'change', plain).delta).toBe(null)
		expect(deltaOf(10, 0, 'delta', plain).delta).toBe(10)
	})
})
