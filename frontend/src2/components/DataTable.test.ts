import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import session from '../session'
import DataTable from './DataTable.vue'

async function grid(props: Record<string, any>) {
	const app = createSSRApp({ render: () => h(DataTable as any, props) })
	app.config.warnHandler = () => {}
	return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
}

const columns = [
	{ name: 'customer', type: 'String' },
	{ name: 'Overdue', type: 'Decimal' },
]
const rows = [
	{ customer: 'Agra Builders', Overdue: null },
	{ customer: null, Overdue: 28367 },
]

describe('a result grid over missing values', () => {
	// @feature query.result-blanks
	it('leaves a missing number blank, as it leaves missing text', async () => {
		const html = await grid({ columns, rows })

		expect(html).toContain('Agra Builders')
		expect(html).not.toMatch(/>\s*null\s*</)
	})
})

describe('the row totals column', () => {
	const amounts = [
		{ name: 'Revenue', type: 'Decimal' },
		{ name: 'Outstanding', type: 'Decimal' },
	]
	const formats = { Revenue: 'currency', Outstanding: 'currency' }

	// @feature charts.table-totals
	it('is headed Total and prints in the unit its columns share', async () => {
		session.site.currency = 'INR'
		session.site.currency_symbols = {
			INR: { symbol: '₹', symbol_on_right: false, number_format: '#,###.##' },
		}
		const html = await grid({
			columns: amounts,
			rows: [{ Revenue: 100, Outstanding: 20 }],
			columnFormats: formats,
			showRowTotals: true,
		})
		session.site.currency = null
		session.site.currency_symbols = {}

		expect(html).toMatch(/>\s*Total\s*</)
		expect(html).toContain('₹ 120.00')
	})

	// @feature charts.table-totals
	it('prints bare over columns in different units', async () => {
		const html = await grid({
			columns: amounts,
			rows: [{ Revenue: 100, Outstanding: 20 }],
			columnFormats: { Revenue: 'percent' },
			showRowTotals: true,
		})

		expect(html).toMatch(/>\s*120\s*</)
	})

	// @feature charts.table-totals
	it('keeps a total and its currency on one line, under a whole header', async () => {
		const html = await grid({
			columns: amounts,
			rows: [{ Revenue: 100, Outstanding: 20 }],
			columnFormats: formats,
			showRowTotals: true,
		})

		const header = html.match(/<td[^>]*>\s*<div[^>]*>\s*Total\s*<\/div>/)![0]
		expect(header).not.toContain('truncate')
		expect(header).toContain('whitespace-nowrap')
		const total = html.match(/<td[^>]*>[^<]*120[^<]*<\/td>/)![0]
		expect(total).toContain('whitespace-nowrap')
	})
})

describe('the total row over columns that do not add up', () => {
	const columns = [
		{ name: 'status', type: 'String' },
		{ name: 'Amount', type: 'Integer' },
		{ name: 'Average', type: 'Decimal' },
	]
	const rows = [
		{ status: 'Closed', Amount: 90, Average: 90 },
		{ status: 'Open', Amount: 60, Average: 20 },
	]
	const totalRow = (html: string) =>
		[...html.split('sticky bottom-0')[1].matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map((cell) =>
			cell[1].replace(/<[^>]*>/g, '').trim(),
		)
	const totalsOf = async (props: Record<string, any>) =>
		totalRow(
			await grid({
				columns,
				rows,
				showColumnTotals: true,
				replaceNullsWithZeros: true,
				...props,
			}),
		)

	// @feature charts.table-totals
	it('prints the total the host has, to the places it needs, and not the sum of the page', async () => {
		const totals = { Amount: 1500, Average: 37.5 }

		// the gutter and the text column first
		expect(await totalsOf({ totals })).toEqual(['', '', '1,500', '37.5'])
	})

	// @feature charts.table-totals
	it('leaves a total nobody has blank, where a missing number would print 0', async () => {
		expect(await totalsOf({ nonAdditiveColumns: ['Average'], showRowTotals: true })).toEqual([
			'',
			'',
			'150',
			'',
			// 150 alone is not the total of a row that also holds an average
			'',
		])
	})

	// @feature charts.table-totals
	it('leaves the row totals blank where a row holds an average', async () => {
		const html = await grid({ columns, rows, showRowTotals: true, blankRowTotals: true })

		expect(html).toMatch(/>\s*Total\s*</)
		expect(html).not.toMatch(/>\s*180\s*</)
	})

	// @feature charts.table-totals charts.table-change-from
	it('prints no change beside a total it leaves blank', async () => {
		const change = {
			mode: 'change_rules',
			column: { column_name: 'Average' },
			against: { column_name: 'Amount' },
		}
		const cells = await totalsOf({
			nonAdditiveColumns: ['Average'],
			formatGroup: { formats: [change] },
		})

		expect(cells).toEqual(['', '', ''])
	})
})

describe('a column compared with its normal', () => {
	const pivot = [
		{ name: 'week', type: 'String' },
		{ name: 'rate___India', type: 'Decimal' },
		{ name: 'rate___Egypt', type: 'Decimal' },
		{ name: 'signups', type: 'Integer' },
	]
	const weeks = [
		{ week: 'W1', rate___India: 25, rate___Egypt: 10, signups: 3000 },
		{ week: 'W2', rate___India: 25, rate___Egypt: 10, signups: 1500 },
		{ week: 'W3', rate___India: 15, rate___Egypt: 13, signups: null },
		{ week: 'W4', rate___India: null, rate___Egypt: 10, signups: 0 },
	]
	const formats = [
		{ mode: 'deviation_rules', column: { column_name: 'rate' } },
		{ mode: 'data_bars', column: { column_name: 'signups' } },
	]
	const cellsOf = (html: string, value: string) =>
		[...html.matchAll(/<td[^>]*>\s*([^<]*?)\s*<\/td>/g)]
			.filter((match) => match[1] === value)
			.map((match) => match[0])

	// @feature charts.table-deviation-formatting
	it('compares each column of a pivot with itself, and says why on hover', async () => {
		const html = await grid({ columns: pivot, rows: weeks, formatGroup: { formats } })

		// India's normal is 25, so its 15 is 40% under it. Egypt's is 10, so its
		// 13 is 30% over, while the same 10 sits at Egypt's normal, untinted.
		const [low] = cellsOf(html, '15')
		expect(low).toContain('40% below this column&#39;s median (25)')
		expect(low).toContain('background-color')
		const [high] = cellsOf(html, '13')
		expect(high).toContain('30% above this column&#39;s median (10)')
		for (const plain of cellsOf(html, '10')) {
			expect(plain).toContain('Close to this column&#39;s median (10)')
			expect(plain).not.toContain('background-color')
		}
	})

	// @feature charts.table-deviation-formatting charts.table-data-bars
	it('gives an empty cell no tint, no bar and no reason', async () => {
		const html = await grid({ columns: pivot, rows: weeks, formatGroup: { formats } })
		const empty = [...html.matchAll(/<td[^>]*>\s*<\/td>/g)]
			.map((match) => match[0])
			.filter((cell) => cell.includes('group/cell'))

		expect(empty).toHaveLength(2)
		for (const cell of empty) {
			expect(cell).not.toContain('title=')
			expect(cell).not.toContain('background')
		}
	})

	// @feature charts.table-deviation-formatting
	it('says nothing about the median on a cell another rule or the chart-wide scale paints', async () => {
		const redUnder20 = {
			mode: 'cell_rules',
			column: { column_name: 'rate___India' },
			operator: '<',
			value: 20,
			color: 'red',
		}
		const ruled = await grid({
			columns: pivot,
			rows: weeks,
			formatGroup: { formats: [redUnder20, ...formats] },
		})
		expect(cellsOf(ruled, '15')[0]).not.toContain('title=')
		expect(cellsOf(ruled, '25')[0]).toContain('title=')

		const scaled = await grid({
			columns: pivot,
			rows: weeks,
			formatGroup: { formats },
			enableColorScale: true,
		})
		expect(scaled).not.toContain('median')
	})

	// @feature charts.table-data-bars
	it("draws a bar beside each number, as long as its share of the column's largest", async () => {
		const html = await grid({ columns: pivot, rows: weeks, formatGroup: { formats } })
		const cellOf = (value: string) =>
			html.match(
				new RegExp(`<td(?:(?!</td>).)*?>\\s*${value}\\s*</span></div></td>`, 's'),
			)![0]

		// The bar has a track of its own, and the number sits right of it in a box
		// as wide as the column's widest number, so the two never overlap and every
		// row's track is the same length.
		const largest = cellOf('3,000')
		expect(largest).toMatch(/width:100%;[^"]*"><\/span><\/span><span[^>]*min-width:5ch/)
		expect(cellOf('1,500')).toContain('width:50%')
		expect(cellOf('0')).toContain('width:0%')
	})
})

describe('a table that prints a missing number as 0', () => {
	const amounts = [{ name: 'Overdue', type: 'Decimal' }]
	const rows = [{ Overdue: 5 }, { Overdue: null }]
	const zeroIsRed = {
		formats: [
			{
				mode: 'cell_rules',
				column: { column_name: 'Overdue' },
				operator: '=',
				value: 0,
				color: 'red',
			},
		],
	}

	// @feature charts.table-blank-empty-cells
	it('prints and matches the 0 it stands for, as every table did before', async () => {
		const html = await grid({
			columns: amounts,
			rows,
			formatGroup: zeroIsRed,
			replaceNullsWithZeros: true,
		})
		const [zero] = [...html.matchAll(/<td[^>]*>\s*0\s*<\/td>/g)].map((match) => match[0])
		expect(zero).toContain('background-color')
	})

	// @feature charts.table-blank-empty-cells
	it('leaves the cell blank and unmatched once the chart asks for that', async () => {
		const html = await grid({
			columns: amounts,
			rows,
			formatGroup: zeroIsRed,
			replaceNullsWithZeros: false,
		})
		expect(html).not.toMatch(/>\s*0\s*</)
		const [empty] = [...html.matchAll(/<td[^>]*>\s*<\/td>/g)]
			.map((match) => match[0])
			.filter((cell) => cell.includes('group/cell'))
		expect(empty).not.toContain('background-color')
	})
})

describe('a column printed with its change from another', () => {
	const columns = [
		{ name: 'country', type: 'String' },
		{ name: 'Signups', type: 'Integer' },
		{ name: 'Signups previous', type: 'Integer' },
		{ name: 'Trials', type: 'Integer' },
	]
	const rows = [
		{ country: 'India', Signups: 2890, 'Signups previous': 3147, Trials: 40 },
		{ country: 'Egypt', Signups: 410, 'Signups previous': 399, Trials: 7 },
	]
	const formats = [
		{
			mode: 'change_rules',
			column: { column_name: 'Signups' },
			against: { column_name: 'Signups previous' },
		},
	]

	// @feature charts.table-change-from
	it('leaves the compared column out of the header, the cells and the row total', async () => {
		const html = await grid({ columns, rows, formatGroup: { formats }, showRowTotals: true })

		expect(html).not.toContain('data-column-name="Signups previous"')
		expect(html).not.toMatch(/>\s*3,147\s*</)
		// 2,890 + 40, not 2,890 + 3,147 + 40
		expect(html).toMatch(/>\s*2,930\s*</)
	})

	const changeOf = (html: string, value: string) =>
		html.match(
			new RegExp(`>\\s*${value}\\s*</span>\\s*(<span[^>]*>[\\s\\S]*?</span>)\\s*</div>`),
		)?.[1]

	// @feature charts.table-change-from
	it('prints the change beside the number, as a number card prints it', async () => {
		const html = await grid({ columns, rows, formatGroup: { formats } })

		// 2,890 against 3,147 fell 8.17%: a red down arrow and the gap unsigned,
		// to one place
		const fall = changeOf(html, '2,890')!
		expect(fall).toContain('text-ink-red-7')
		expect(fall).toContain('lucide-arrow-down-left')
		expect(fall).toMatch(/>\s*8\.2%\s*</)
		expect(fall).toContain('title="Signups previous: 3,147"')
		const rise = changeOf(html, '410')!
		expect(rise).toContain('text-ink-green-7')
		expect(rise).toContain('lucide-arrow-up-right')
	})

	// @feature charts.table-change-from
	it('prints a difference in the column’s own units, and flips the colors where lower is better', async () => {
		const html = await grid({
			columns,
			rows,
			formatGroup: { formats: [{ ...formats[0], show: 'delta', negativeIsBetter: true }] },
		})

		const fall = changeOf(html, '2,890')!
		expect(fall).toMatch(/>\s*257\s*</)
		expect(fall).toContain('text-ink-green-7')
		expect(fall).toContain('lucide-arrow-down-left')
	})

	// @feature charts.table-change-from
	it("prints a percent's difference in points, not shortened", async () => {
		const html = await grid({
			columns: [
				{ name: 'app', type: 'String' },
				{ name: 'Paid', type: 'Decimal' },
				{ name: 'Paid before', type: 'Decimal' },
			],
			rows: [{ app: 'CRM', Paid: 0.412, 'Paid before': 0.389 }],
			columnFormats: { Paid: 'percent', 'Paid before': 'percent' },
			formatGroup: {
				formats: [
					{
						mode: 'change_rules',
						column: { column_name: 'Paid' },
						against: { column_name: 'Paid before' },
						show: 'delta',
					},
				],
			},
		})

		expect(changeOf(html, '41.2%')).toMatch(/>\s*2\.3 pts\s*</)
	})

	// @feature charts.table-change-from charts.table-blank-empty-cells
	it('prints no change for an empty number or one with nothing to compare with', async () => {
		const html = await grid({
			columns,
			rows: [
				{ country: 'India', Signups: null, 'Signups previous': 3147, Trials: 40 },
				{ country: 'Egypt', Signups: 410, 'Signups previous': null, Trials: 7 },
			],
			formatGroup: { formats },
			replaceNullsWithZeros: false,
		})

		expect(html).not.toContain('lucide-arrow')
		expect(html).toMatch(/>\s*410\s*</)
	})

	// @feature charts.table-change-from charts.table-totals
	it("prints the total's change from the compared column's total", async () => {
		const html = await grid({ columns, rows, formatGroup: { formats }, showColumnTotals: true })

		// 3,300 against 3,546
		const total = changeOf(html, '3,300')!
		expect(total).toContain('lucide-arrow-down-left')
		expect(total).toMatch(/>\s*6\.9%\s*</)
	})

	// @feature charts.table-change-from
	it('prints a change on a tinted cell in the ink the tint picked, with its arrow', async () => {
		const html = await grid({
			columns,
			rows,
			formatGroup: {
				formats: [
					...formats,
					{ mode: 'deviation_rules', column: { column_name: 'Signups' } },
				],
			},
		})

		const fall = changeOf(html, '2,890')!
		expect(fall).not.toContain('text-ink-red-7')
		expect(fall).toContain('lucide-arrow-down-left')
		expect(html).toContain('background-color')
	})

	// @feature charts.table-change-from charts.table-totals
	it('prints no change on a total when a row has only one of the two numbers', async () => {
		const html = await grid({
			columns,
			rows: [...rows, { country: 'Peru', Signups: 90, 'Signups previous': null, Trials: 1 }],
			formatGroup: { formats },
			showColumnTotals: true,
			replaceNullsWithZeros: false,
		})

		// 3,390 against 3,546 would count Peru's 90 against nothing
		expect(html).toMatch(/>\s*3,390\s*</)
		expect(changeOf(html, '3,390')).not.toContain('lucide-arrow')
		expect(changeOf(html, '3,390')).not.toMatch(/%/)
	})

	// @feature charts.table-change-from charts.table-color-scale
	it("leaves the compared column's numbers out of a color scale shared across columns", async () => {
		const scale = { mode: 'color_scale', column: { column_name: 'India' } }
		const cellOf = (html: string, value: string) =>
			html.match(
				new RegExp(`<td[^>]*>\\s*<div[^>]*>\\s*<span[^>]*>\\s*${value}\\s*<`),
			)?.[0] ?? html.match(new RegExp(`<td[^>]*>\\s*${value}\\s*<`))?.[0]
		const shown = await grid({
			columns: [
				{ name: 'week', type: 'String' },
				{ name: 'Signups___India', type: 'Integer' },
			],
			rows: [
				{ week: 'W1', Signups___India: 100 },
				{ week: 'W2', Signups___India: 200 },
			],
			formatGroup: { formats: [scale] },
		})
		const hidden = await grid({
			columns: [
				{ name: 'week', type: 'String' },
				{ name: 'Signups___India', type: 'Integer' },
				{ name: 'Signups previous___India', type: 'Integer' },
			],
			rows: [
				{ week: 'W1', Signups___India: 100, 'Signups previous___India': 1000 },
				{ week: 'W2', Signups___India: 200, 'Signups previous___India': 2000 },
			],
			formatGroup: { formats: [scale, ...formats] },
		})

		const style = (html: string) => cellOf(html, '200')?.match(/style="([^"]*)"/)?.[1]
		expect(style(shown)).toContain('background-color')
		expect(style(hidden)).toBe(style(shown))
	})

	// @feature charts.table-change-from
	it('reads each pivot column against the compared measure under the same value', async () => {
		const html = await grid({
			columns: [
				{ name: 'week', type: 'String' },
				{ name: 'Signups___India', type: 'Integer' },
				{ name: 'Signups previous___India', type: 'Integer' },
				{ name: 'Signups___Egypt', type: 'Integer' },
				{ name: 'Signups previous___Egypt', type: 'Integer' },
			],
			rows: [
				{
					week: 'W1',
					Signups___India: 200,
					'Signups previous___India': 100,
					Signups___Egypt: 50,
					'Signups previous___Egypt': 100,
				},
			],
			formatGroup: { formats },
		})

		expect(html).not.toContain('data-column-name="Signups previous___India"')
		expect(changeOf(html, '200')).toMatch(/>\s*100\.0%\s*</)
		expect(changeOf(html, '50')).toMatch(/>\s*50\.0%\s*</)
		expect(changeOf(html, '200')).toContain('title="Signups previous (India): 100"')
	})
})
