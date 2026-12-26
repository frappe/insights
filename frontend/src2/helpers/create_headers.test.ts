import { afterEach, describe, expect, it, vi } from 'vitest'
import session from '../session'
import { createHeaders } from './index'

const fiscalYearStart = session.site.fiscal_year_start

afterEach(() => {
	vi.unstubAllEnvs()
	session.site.fiscal_year_start = fiscalYearStart
})

/** The headers over a measure pivoted by `dates`. */
function pivotedHeaders(dates: string[]) {
	const columns = dates.map((date) => ({ name: `sales___${date}`, type: 'Decimal' as const }))
	return createHeaders(columns)[0].map((header) => header.label)
}

describe.each(['America/New_York', 'UTC', 'Asia/Kolkata'])('pivoted date headers in %s', (zone) => {
	it('names months, years and fiscal years, not their first day', () => {
		vi.stubEnv('TZ', zone)
		expect(pivotedHeaders(['2025-10-01', '2025-11-01'])).toEqual([
			'October, 2025',
			'November, 2025',
		])
		expect(pivotedHeaders(['2024-01-01', '2025-01-01'])).toEqual(['2024', '2025'])

		session.site.fiscal_year_start = '2025-04-01'
		expect(pivotedHeaders(['2024-04-01', '2025-04-01'])).toEqual(['FY 2024-25', 'FY 2025-26'])
	})
})
