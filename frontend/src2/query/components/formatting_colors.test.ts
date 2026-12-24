import { describe, expect, it } from 'vitest'
import type { ChartTokens } from 'frappe-ui/charts'
import {
	colorScaleDirection,
	deepEnd,
	deviationFill,
	fillAt,
	magnitudeScale,
	statusFill,
} from './formatting_colors'

const tokens = {
	categorical: [
		'#2283c3',
		'#84c5f9',
		'#289e60',
		'#84d4a1',
		'#753cbb',
		'#bb9df1',
		'#c98c28',
		'#f5ca8e',
		'#bd2040',
		'#fc8e94',
	],
	sequential: [
		'#095895',
		'#2283c3',
		'#4eacdf',
		'#71bde5',
		'#91ccec',
		'#9cd1ee',
		'#b8def2',
		'#dceef9',
		'#edf7fc',
	],
	diverging: [
		'#366ea3',
		'#5b8ec1',
		'#81b0de',
		'#a9d2fb',
		'#fbf1c7',
		'#eec88c',
		'#e09e62',
		'#ce7249',
		'#b5473f',
	],
	insideLabel: '#2d2d2d',
} as ChartTokens

describe('color scale direction', () => {
	// @feature query.conditional-formatting
	it('reads the two names the option held when the scale ran red to green', () => {
		expect(colorScaleDirection('Green-Red')).toBe('ascending')
		expect(colorScaleDirection('Red-Green')).toBe('descending')
	})

	// @feature query.conditional-formatting
	it('falls back to deeper for higher values', () => {
		expect(colorScaleDirection(undefined)).toBe('ascending')
		expect(colorScaleDirection('nonsense')).toBe('ascending')
	})
})

describe('the magnitude scale', () => {
	const scale = magnitudeScale(tokens, 'ascending')

	// @feature query.conditional-formatting
	it('shows nothing at the bottom of the range', () => {
		expect(scale[0]).toBeUndefined()
		expect(scale.slice(1).every(Boolean)).toBe(true)
	})

	// @feature query.conditional-formatting
	it('spends one hue and every stop of it', () => {
		expect(scale.slice(1).map((f) => f!.backgroundColor)).toEqual(
			tokens.sequential.slice().reverse(),
		)
	})

	// @feature query.conditional-formatting
	it('runs pale to deep', () => {
		expect(scale[1]!.backgroundColor).toBe('#edf7fc')
		expect(scale[scale.length - 1]!.backgroundColor).toBe('#095895')
	})

	// @feature query.conditional-formatting
	it('puts the deep end at the bottom when the rule asks', () => {
		const down = magnitudeScale(tokens, 'descending')
		expect(down[0]!.backgroundColor).toBe('#095895')
		expect(down[down.length - 1]).toBeUndefined()
	})

	// A column of one value ranks against nothing, and it still shows the heavy
	// end. Which end that is, the direction decides.
	// @feature query.conditional-formatting
	it('names the deep end of either direction', () => {
		expect(fillAt(scale, deepEnd('ascending'))!.backgroundColor).toBe('#095895')
		expect(
			fillAt(magnitudeScale(tokens, 'descending'), deepEnd('descending'))!.backgroundColor,
		).toBe('#095895')
	})

	// @feature query.conditional-formatting
	it('turns the ink white only where a fill is dark', () => {
		const inks = scale.slice(1).map((f) => f!.color)
		expect(inks.filter((c) => c === '#ffffff')).toHaveLength(2)
		expect(inks[0]).toBe(tokens.insideLabel)
	})
})

describe('picking a stop', () => {
	const scale = magnitudeScale(tokens, 'ascending')

	// @feature query.conditional-formatting
	it('lands on the ends', () => {
		expect(fillAt(scale, 0)).toBeUndefined()
		expect(fillAt(scale, 100)).toBe(scale[scale.length - 1])
	})

	// @feature query.conditional-formatting
	it('clamps a percentile outside the range', () => {
		expect(fillAt(scale, -20)).toBeUndefined()
		expect(fillAt(scale, 180)).toBe(scale[scale.length - 1])
	})

	// @feature query.conditional-formatting
	it('has nothing to pick from an empty scale', () => {
		expect(fillAt([], 50)).toBeUndefined()
	})
})

describe('rule fills', () => {
	// @feature query.conditional-formatting
	it("picks each Jewel family's light partner, because a cell is a ground", () => {
		expect(statusFill('red', tokens).backgroundColor).toBe(tokens.categorical[9])
		expect(statusFill('green', tokens).backgroundColor).toBe(tokens.categorical[3])
		expect(statusFill('amber', tokens).backgroundColor).toBe(tokens.categorical[7])
	})

	// @feature query.conditional-formatting
	it('inks a rule fill by the one rule every fill follows', () => {
		for (const name of ['red', 'green', 'amber']) {
			expect(statusFill(name, tokens).color).toBe(tokens.insideLabel)
		}
	})

	// @feature query.conditional-formatting
	it('reads a color name whatever case it was written in', () => {
		expect(statusFill('Green', tokens)).toEqual(statusFill('green', tokens))
	})

	// @feature query.conditional-formatting
	it('falls back to a neutral fill for a name it does not know', () => {
		expect(statusFill('chartreuse', tokens).backgroundColor).toBe('var(--surface-gray-4)')
		expect(statusFill('', tokens).backgroundColor).toBe('var(--surface-gray-4)')
	})

	// @feature query.conditional-formatting
	it('falls back when the ramp is too short to hold the slot', () => {
		const short = { ...tokens, categorical: ['#2283c3', '#84c5f9'] } as typeof tokens
		expect(statusFill('red', short).backgroundColor).toBe('var(--surface-gray-4)')
	})
})

describe("fills against a column's normal", () => {
	// @feature charts.table-deviation-formatting
	it('takes the stops either side of the neutral middle, cool above and warm below', () => {
		expect(deviationFill('above', 1, tokens)!.backgroundColor).toBe('#a9d2fb')
		expect(deviationFill('above', 2, tokens)!.backgroundColor).toBe('#81b0de')
		expect(deviationFill('below', 1, tokens)!.backgroundColor).toBe('#eec88c')
		expect(deviationFill('below', 2, tokens)!.backgroundColor).toBe('#e09e62')
	})

	// @feature charts.table-deviation-formatting
	it('keeps the dark ink on every shade, so the number stays readable', () => {
		for (const direction of ['above', 'below'] as const) {
			for (const strength of [1, 2] as const) {
				expect(deviationFill(direction, strength, tokens)!.color).toBe(tokens.insideLabel)
			}
		}
	})

	// @feature charts.table-deviation-formatting
	it('paints nothing from a ramp too short to have two shades each side', () => {
		const short = { ...tokens, diverging: ['#366ea3', '#fbf1c7', '#b5473f'] } as typeof tokens
		expect(deviationFill('above', 2, short)).toBeUndefined()
	})
})
