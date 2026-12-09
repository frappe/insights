import { computed } from 'vue'
import {
	carriedCurrency,
	numberFormatOf,
	numberFormatter,
	printNumber,
	type NumberFormatter,
	type ResolvedNumberFormat,
} from '../charts/number_format'
import { guessPrecision } from '../helpers'
import type { NumberFormat } from '../types/chart.types'
import type { DataFormat, QueryResultRow } from '../types/query.types'

export type TableNumberFormatSource = {
	numberFormat?: NumberFormat
	numberFormats?: Record<string, NumberFormat>
	columnFormats?: Record<string, DataFormat>
	rows?: QueryResultRow[]
	numberColumns: string[]
}

/**
 * How a grid prints its numbers, the way every chart does: it states the policy
 * and the one resolver answers it. A column is looked up by name, which is what
 * the Measure behind it is called. A cell reads its currency off its own row, and
 * a column total off every row it sums, so a total over rows in different
 * currencies prints bare. A row total sums every number column, so it prints the
 * way they all do, and under the table's own default when they differ.
 *
 * A column whose places nobody states prints every number to the places its
 * longest one needs, so `27.9%` and `28%` read `27.9%` and `28.0%`, the way a
 * column lines up. The places come from the rows the grid is given, such as
 * one page or the rows a search found.
 *
 * Each formatter is kept per currency, so every reactive read happens where the
 * computed runs: one read inside a returned function would keep a formatter of
 * the settings it first saw.
 */
export function useTableNumberFormats(source: () => TableNumberFormatSource) {
	const plain = computed(() => numberFormatter(source().numberFormat))

	const places = computed(() => {
		const { rows = [] } = source()
		const cache = new Map<string, number>()
		const placesOf = (columnName: string, scale: number) => {
			const key = `${columnName}\0${scale}`
			let found = cache.get(key)
			if (found === undefined) {
				found = 0
				for (const row of rows) {
					const value = row[columnName]
					if (value === null || value === undefined || value === '') continue
					found = Math.max(found, guessPrecision(Math.abs(Number(value) * scale)))
				}
				cache.set(key, found)
			}
			return found
		}
		return (format: ResolvedNumberFormat, columnNames: string[]): NumberFormatter => {
			const stated =
				format.shorten ||
				format.decimals !== undefined ||
				format.unit_decimals !== undefined
			if (stated) return (value: any) => printNumber(value, format)
			const decimals = Math.max(0, ...columnNames.map((name) => placesOf(name, format.scale)))
			return (value: any) => printNumber(value, { ...format, decimals })
		}
	})

	const cell = computed(() => {
		const { numberFormat, numberFormats, columnFormats = {}, rows = [] } = source()
		const config = { number_format: numberFormat, number_formats: numberFormats }
		const formatterOf = places.value
		const cache = new Map<string, NumberFormatter>()
		return (columnName: string, row?: QueryResultRow): NumberFormatter => {
			const over = row ? [row] : rows
			const key = `${columnName}\0${carriedCurrency(over, columnName)}`
			let format = cache.get(key)
			if (!format) {
				format = formatterOf(
					numberFormatOf(
						config,
						{ measure_name: columnName, format: columnFormats[columnName] },
						over,
					),
					[columnName],
				)
				cache.set(key, format)
			}
			return format
		}
	})

	const rowTotal = computed(() => {
		const {
			numberFormat,
			numberFormats,
			columnFormats = {},
			rows = [],
			numberColumns,
		} = source()
		const config = { number_format: numberFormat, number_formats: numberFormats }
		const formatterOf = places.value
		const fallback = plain.value
		const cache = new Map<string, NumberFormatter>()
		return (row?: QueryResultRow): NumberFormatter => {
			const over = row ? [row] : rows
			const key = numberColumns.map((name) => carriedCurrency(over, name)).join('\0')
			let format = cache.get(key)
			if (!format) {
				const resolved = numberColumns.map((name) =>
					numberFormatOf(
						config,
						{ measure_name: name, format: columnFormats[name] },
						over,
					),
				)
				const printed = new Set(resolved.map((one) => JSON.stringify(one)))
				// A row total sums every column, so it keeps the places of the longest.
				format = printed.size === 1 ? formatterOf(resolved[0], numberColumns) : fallback
				cache.set(key, format)
			}
			return format
		}
	})

	return { plain, cell, rowTotal }
}
