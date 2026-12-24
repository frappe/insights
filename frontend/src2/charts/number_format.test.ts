import { afterEach, describe, expect, it } from 'vitest'
import session from '../session'
import {
	axisChart,
	bubbleChart,
	donutChart,
	funnelChart,
	heatmapChart,
	mapChart,
	sankeyChart,
} from './adapter/fixtures'
import { adaptChart } from './adapter'
import type { ChartAdapterInput } from './adapter/types'
import {
	axisFormatter,
	axisTickFormatter,
	defaultDecimals,
	printNumber,
	numberFormatOf,
	numberFormatter,
	readNumberFormat,
} from './number_format'

// The one policy, tested where it is decided. Every chart and the grid read
// their numbers through `numberFormatter`, so what holds here holds everywhere.

const measure = (name: string, format?: 'currency' | 'percent') => ({
	measure_name: name,
	format,
})

describe('what the locale says', () => {
	// @feature charts.number-format
	it('groups the digits and keeps what the number has, up to two places', () => {
		const print = numberFormatter()
		expect(print(1234567)).toBe('1,234,567')
		expect(print(1234.5)).toBe('1,234.5')
		expect(print(1.23456)).toBe('1.23')
	})

	// @feature charts.number-format
	it('says nothing about a value that is not a number', () => {
		const print = numberFormatter()
		expect(print(null as any)).toBe('')
		expect(print(undefined as any)).toBe('')
		expect(print('elsewhere' as any)).toBe('')
	})
})

describe("what the Measure's own format says", () => {
	// @feature charts.measure-unit
	it('scales a percent Measure and states the unit', () => {
		expect(numberFormatter(null, measure('rate', 'percent'))(0.42)).toBe('42%')
	})

	// @feature charts.measure-unit
	it('prints the places a percent has, not the noise its scaling adds', () => {
		const print = numberFormatter(null, measure('rate', 'percent'))
		expect(print(0.279)).toBe('27.9%')
		expect(print(0.034)).toBe('3.4%')
		expect(numberFormatter()(98765432109.99)).toBe('98,765,432,109.99')
	})

	// @feature charts.measure-unit
	it('prints the site currency where the site puts it', () => {
		session.site.currency = 'INR'
		session.site.currency_symbols = {
			INR: { symbol: '₹', symbol_on_right: false, number_format: '' },
		}
		expect(numberFormatter(null, measure('revenue', 'currency'))(1200)).toBe('₹ 1,200.00')

		session.site.currency_symbols.INR.symbol_on_right = true
		expect(numberFormatter(null, measure('revenue', 'currency'))(1200)).toBe('1,200.00 ₹')

		session.site.currency = null
		session.site.currency_symbols = {}
	})

	// @feature charts.measure-unit
	it('prints the currency the rows carry, and none when they mix', () => {
		session.site.currency = 'INR'
		session.site.currency_symbols = {
			INR: { symbol: '₹', symbol_on_right: false, number_format: '' },
			AED: { symbol: 'د.إ', symbol_on_right: true, number_format: '' },
		}
		const revenue = measure('revenue', 'currency')
		const dirhams = [{ revenue: 1200, revenue__currency: 'AED' }]
		expect(numberFormatter(null, revenue, dirhams)(1200)).toBe('1,200.00 د.إ')

		const mixed = [...dirhams, { revenue: 1200, revenue__currency: 'INR' }]
		expect(numberFormatter(null, revenue, mixed)(1200)).toBe('1,200')

		const withoutCurrency = [{ revenue: 1200 }]
		expect(numberFormatter(null, revenue, withoutCurrency)(1200)).toBe('₹ 1,200.00')

		session.site.currency = null
		session.site.currency_symbols = {}
	})
})

describe("what Frappe's number format says", () => {
	afterEach(() => {
		session.site.number_format = ''
		session.site.currency = null
		session.site.currency_symbols = {}
	})

	// @feature charts.currency-number-format
	it("groups a plain number by the site's number format", () => {
		session.site.number_format = '#,##,###.##'
		const shortened = { number_format: { shorten: true, decimals: 2 } }
		expect(numberFormatter()(15800000)).toBe('1,58,00,000')
		expect(numberFormatter(shortened)(15800000)).toBe('1.58Cr')

		session.site.number_format = '#,###.##'
		expect(numberFormatter(shortened)(15800000)).toBe('15.8M')
	})

	// @feature charts.currency-number-format
	it('groups an amount by the currency the rows carry', () => {
		session.site.number_format = '#,##,###.##'
		session.site.currency = 'INR'
		session.site.currency_symbols = {
			INR: { symbol: '₹', symbol_on_right: false, number_format: '#,##,###.##' },
			AED: { symbol: 'د.إ', symbol_on_right: true, number_format: '#,###.##' },
			SEK: { symbol: 'kr', symbol_on_right: true, number_format: '' },
		}
		const revenue = measure('revenue', 'currency')
		const shortened = { number_format: { shorten: true, decimals: 2 } }
		const rowsIn = (code: string) => [{ revenue: 15800000, revenue__currency: code }]

		expect(numberFormatter(shortened, revenue, rowsIn('AED'))(15800000)).toBe('15.8M د.إ')
		expect(numberFormatter(shortened, revenue, rowsIn('INR'))(15800000)).toBe('₹ 1.58Cr')
		// a currency that states no format groups by the site's
		expect(numberFormatter(shortened, revenue, rowsIn('SEK'))(15800000)).toBe('1.58Cr kr')
		// rows in two currencies are an amount in none, so the site's grouping holds
		const mixed = [...rowsIn('AED'), ...rowsIn('INR')]
		expect(numberFormatter(shortened, revenue, mixed)(15800000)).toBe('1.58Cr')
	})
})

describe('what the chart says', () => {
	// @feature charts.number-format
	it('shortens, fixes the places, and states its own units', () => {
		const config = {
			number_format: { shorten: true, decimals: 2, prefix: '$', suffix: '/mo' },
		}
		expect(numberFormatter(config, measure('revenue'))(1234567)).toBe('$1.23M/mo')
	})

	// @feature charts.number-format
	it('prints no decimals when it asks for none', () => {
		expect(numberFormatter({ number_format: { decimals: 0 } })(1234.56)).toBe('1,235')
	})

	// @feature charts.number-format
	it('stands in for the unit the Measure states', () => {
		const config = { number_format: { suffix: ' pts' } }
		expect(numberFormatter(config, measure('rate', 'percent'))(0.42)).toBe('42 pts')
	})

	// @feature charts.measure-unit
	it('scales a percent Measure whatever it prints around it', () => {
		expect(
			numberFormatOf({ number_format: { suffix: 'x' } }, measure('rate', 'percent')),
		).toEqual({ prefix: '', suffix: 'x', scale: 100 })
	})
})

describe('a precision the number cannot print', () => {
	// `Intl.NumberFormat` throws outside 0..20 places, which takes down the whole
	// chart rather than one value. The resolver clamps, so no config can do it.
	// @feature charts.number-format
	it('reads a negative number of places as none', () => {
		expect(numberFormatter({ number_format: { decimals: -2 } })(1234.56)).toBe('1,235')
	})

	// @feature charts.number-format
	it('reads more places than the printer holds as the most it holds', () => {
		expect(readNumberFormat({ decimals: 40 }).decimals).toBe(20)
	})

	// @feature charts.number-format
	it('reads a fractional number of places as the whole one under it', () => {
		expect(readNumberFormat({ decimals: 2.7 }).decimals).toBe(2)
	})
})

describe('a negative number', () => {
	// @feature charts.number-format
	it('keeps its sign outside the unit', () => {
		expect(printNumber(-1234, { scale: 1, prefix: '$ ', decimals: 0 })).toBe('-$ 1,234')
		expect(printNumber(-1234567, { scale: 1, prefix: '$ ', shorten: true })).toBe('-$ 1.2M')
	})

	// @feature charts.number-format
	it('prints no sign once it rounds away', () => {
		expect(printNumber(-0.004, { scale: 1, decimals: 2 })).toBe('0.00')
		expect(printNumber(-0.004, { scale: 1 })).toBe('0.00')
	})

	// @feature charts.number-format
	it('keeps its sign where the locale prints its own digits', () => {
		const locale = session.user.locale
		session.user.locale = 'fa'
		expect(printNumber(-1234, { scale: 1, decimals: 0 })).toBe('-۱٬۲۳۴')
		expect(printNumber(-1234567, { scale: 1, shorten: true }).startsWith('-')).toBe(true)
		expect(printNumber(-0.004, { scale: 1, decimals: 2 }).startsWith('-')).toBe(false)
		session.user.locale = locale
	})
})

describe('the precision an unstated one falls back on', () => {
	// One function answers this for every field that shows it, so the chart's
	// own precision and a Measure's cannot state different defaults.
	// @feature charts.number-format-shorten
	it('is the one place a shortened number prints', () => {
		expect(defaultDecimals(true)).toBe(1)
		expect(printNumber(1234.56, { scale: 1, shorten: true })).toBe('1.2K')
	})

	// @feature charts.number-format-shorten
	it('is nothing when the number does not shorten, because the locale picks it', () => {
		expect(defaultDecimals(false)).toBeUndefined()
		expect(defaultDecimals(undefined)).toBeUndefined()
	})
})

describe('what one Measure says', () => {
	// @feature charts.number-format
	it('overrides the chart, key by key', () => {
		const config = {
			number_format: { shorten: true, prefix: '$' },
			number_formats: { refunds: { prefix: '-$' } },
		}
		expect(numberFormatter(config, measure('revenue'))(1234567)).toBe('$1.2M')
		// `shorten` still comes from the chart: an override replaces one key, not all of them.
		expect(numberFormatter(config, measure('refunds'))(1234567)).toBe('-$1.2M')
	})

	// @feature charts.number-format
	it('clears an inherited affix with an empty one', () => {
		const config = {
			number_format: { prefix: '$' },
			number_formats: { refunds: { prefix: '' } },
		}
		expect(numberFormatter(config, measure('refunds'))(1200)).toBe('1,200')
	})
})

describe('the spellings an older release wrote', () => {
	// @feature charts.number-format-older-spellings
	it("reads a table's compact_numbers as the chart's own shorten", () => {
		expect(readNumberFormat({ compact_numbers: true })).toEqual({ shorten: true })
	})

	// @feature charts.number-format-older-spellings
	it("reads a Number chart's chart-level settings as its default", () => {
		const config = { shorten_numbers: true, decimal: 1, prefix: '$' }
		expect(numberFormatter(config, measure('revenue'))(1234567)).toBe('$1.2M')
	})

	// @feature charts.number-format-older-spellings
	it("reads a Number chart's per-value settings as that Measure's own", () => {
		const config = {
			shorten_numbers: true,
			number_columns: [measure('revenue'), measure('refunds')],
			number_column_options: [{}, { prefix: '-$', decimal: 2 }],
		}
		expect(numberFormatter(config, measure('refunds'))(1234567)).toBe('-$1.23M')
		expect(numberFormatter(config, measure('revenue'))(1234567)).toBe('1.2M')
	})

	// @feature charts.number-format-older-spellings
	it('is overridden by the spelling the forms write now', () => {
		const config = {
			shorten_numbers: true,
			prefix: '$',
			number_format: { shorten: false },
			number_formats: { revenue: { prefix: '€' } },
		}
		expect(numberFormatter(config, measure('revenue'))(1200)).toBe('€1,200')
	})
})

// Every type that renders a plot hands the formatter to v2 rather than printing a
// number of its own. The Number card is the exception the module states, and the
// Table hands the grid the policy instead of a function.
const plotted: Array<[string, ChartAdapterInput, string]> = [
	['Bar', axisChart({ type: 'Bar', dimension: 'month', measures: ['revenue'] }), 'yAxis'],
	['Line', axisChart({ type: 'Line', dimension: 'month', measures: ['revenue'] }), 'yAxis'],
	['Donut', donutChart({ category: 'region', measure: 'revenue' }), 'props'],
	['Funnel', funnelChart({ dimension: 'stage', measure: 'count' }), 'props'],
	['Sankey', sankeyChart({ source: 'from', target: 'to', measure: 'amount' }), 'props'],
	['Heatmap', heatmapChart({ x: 'day', y: 'hour', measure: 'orders' }), 'props'],
	['Bubble', bubbleChart({ x: 'cost', y: 'revenue', size: 'orders' }), 'props'],
	['Map', mapChart({ regions: [{ region: 'India', value: 30 }] }), 'props'],
]

describe.each(plotted)('the %s chart', (_type, input, where) => {
	// @feature charts.number-format
	it('prints its numbers through the resolver', () => {
		const filler = adaptChart(input)
		if (!filler) throw new Error('the adapter rendered nothing for this Chart')

		const format = where === 'yAxis' ? filler.props.yAxis?.format : filler.props.format
		expect(typeof format).toBe('function')
		expect(format(1234567)).toBe('1,234,567')
	})
})

describe('the places an amount prints', () => {
	afterEach(() => {
		session.site.number_format = ''
		session.site.currency = null
		session.site.currency_symbols = {}
		session.site.currency_precision = null
	})

	// @feature charts.currency-decimals
	it("prints the places of the currency's number format, as Desk does", () => {
		session.site.number_format = '#,##,###.##'
		session.site.currency = 'INR'
		session.site.currency_symbols = {
			INR: { symbol: '₹', symbol_on_right: false, number_format: '#,##,###.##' },
			KWD: { symbol: 'KD', symbol_on_right: false, number_format: '#,###.###' },
			JPY: { symbol: '¥', symbol_on_right: false, number_format: '#,###' },
		}
		const revenue = measure('revenue', 'currency')
		const rowsIn = (code: string) => [{ revenue: 1, revenue__currency: code }]

		expect(numberFormatter(null, revenue)(6254980.1)).toBe('₹ 62,54,980.10')
		expect(numberFormatter(null, revenue)(5272090)).toBe('₹ 52,72,090.00')
		expect(numberFormatter(null, revenue, rowsIn('KWD'))(12.5)).toBe('KD 12.500')
		expect(numberFormatter(null, revenue, rowsIn('JPY'))(1200.4)).toBe('¥ 1,200')
	})

	// @feature charts.currency-decimals
	it("prints the site's currency precision over the format's, and the author's over both", () => {
		session.site.currency = 'INR'
		session.site.currency_symbols = {
			INR: { symbol: '₹', symbol_on_right: false, number_format: '#,###.##' },
		}
		const revenue = measure('revenue', 'currency')
		session.site.currency_precision = 3
		expect(numberFormatter(null, revenue)(12.5)).toBe('₹ 12.500')
		expect(numberFormatter({ number_format: { decimals: 1 } }, revenue)(12.5)).toBe('₹ 12.5')
		expect(numberFormatter({ number_format: { shorten: true } }, revenue)(1250000)).toBe(
			'₹ 1.3M',
		)
	})

	// @feature charts.currency-decimals
	it('prints none where the site states zero places', () => {
		session.site.currency = 'INR'
		session.site.currency_symbols = {
			INR: { symbol: '₹', symbol_on_right: false, number_format: '#,###.##' },
		}
		session.site.currency_precision = 0
		expect(numberFormatter(null, measure('revenue', 'currency'))(12.5)).toBe('₹ 13')
	})

	// @feature charts.currency-decimals
	it("keeps an axis's round ticks free of the currency's places", () => {
		session.site.currency = 'INR'
		session.site.currency_symbols = {
			INR: { symbol: '₹', symbol_on_right: false, number_format: '#,###.##' },
		}
		expect(axisFormatter(null, measure('revenue', 'currency'))(200000)).toBe('₹ 200,000')
	})

	// @feature charts.axis-short-numbers
	it("shortens an axis's ticks of a thousand and over, whatever places the author kept unshortened", () => {
		const whole = axisTickFormatter({ number_format: { decimals: 0 } }, measure('revenue'))
		expect([0, 2500000, 7500000].map(whole)).toEqual(['0', '2.5M', '7.5M'])
		expect([0.02, 0.05, 1500].map(axisTickFormatter(null, measure('rate')))).toEqual([
			'0.02',
			'0.05',
			'1.5K',
		])
	})

	// @feature charts.currency-decimals
	it('leaves a plain number its own places', () => {
		expect(numberFormatter()(6254980.1)).toBe('6,254,980.1')
	})
})
