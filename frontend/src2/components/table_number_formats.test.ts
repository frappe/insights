import { describe, expect, it } from 'vitest'
import { effectScope, reactive } from 'vue'
import { numberFormatter } from '../charts/number_format'
import { useTableNumberFormats, type TableNumberFormatSource } from './table_number_formats'

describe('the numbers of a grid', () => {
	// @feature charts.table-totals
	it('print under the settings the author changed them to', () => {
		const source = reactive<TableNumberFormatSource>({
			numberFormat: { decimals: 0 },
			rows: [{ Revenue: 100.25, Outstanding: 20 }],
			numberColumns: ['Revenue', 'Outstanding'],
		})
		const scope = effectScope()
		const formats = scope.run(() => useTableNumberFormats(() => source))!
		const row = source.rows![0]
		expect(formats.cell.value('Revenue', row)(100.25)).toBe('100')
		expect(formats.rowTotal.value(row)(120.25)).toBe('120')

		source.numberFormat = { decimals: 1, prefix: '~' }

		expect(formats.cell.value('Revenue', row)(100.25)).toBe('~100.3')
		expect(formats.rowTotal.value(row)(120.25)).toBe('~120.3')
		expect(formats.plain.value(120.25)).toBe('~120.3')
		scope.stop()
	})

	// @feature charts.number-format
	it('print every number of a column, and its totals, to the same places', () => {
		const rows = [
			{ Share: 0.279, Count: 3, Rate: 2 },
			{ Share: 0.28, Count: 4, Rate: 2.5 },
			{ Share: 0.242, Count: 5, Rate: 1.25 },
		]
		const source = reactive<TableNumberFormatSource>({
			rows,
			columnFormats: { Share: 'percent' },
			numberColumns: ['Count', 'Rate'],
		})
		const scope = effectScope()
		const formats = scope.run(() => useTableNumberFormats(() => source))!
		const share = (row: (typeof rows)[number]) => formats.cell.value('Share', row)(row.Share)
		expect(rows.map(share)).toEqual(['27.9%', '28.0%', '24.2%'])
		expect(formats.cell.value('Count')(12)).toBe('12')
		expect(formats.cell.value('Rate', rows[0])(2)).toBe('2.00')
		expect(formats.rowTotal.value(rows[0])(5)).toBe('5.00')
		scope.stop()
	})

	// @feature charts.number-format
	it('keep the places a column states, or the shortening it asks for, over its own longest', () => {
		const rows = [{ Rate: 2.25, Count: 1250.5 }]
		const numberFormats = { Rate: { decimals: 0 }, Count: { shorten: true } }
		const source = reactive<TableNumberFormatSource>({
			rows,
			numberFormats,
			numberColumns: ['Rate', 'Count'],
		})
		const scope = effectScope()
		const formats = scope.run(() => useTableNumberFormats(() => source))!
		const config = { number_formats: numberFormats }
		expect(formats.cell.value('Rate')(2.25)).toBe('2')
		expect(formats.cell.value('Count')(1250.5)).toBe(
			numberFormatter(config, { measure_name: 'Count' })(1250.5),
		)
		// Columns that print differently leave a row total to the table's own default.
		expect(formats.rowTotal.value(rows[0])(1252.75)).toBe(formats.plain.value(1252.75))
		scope.stop()
	})
})
