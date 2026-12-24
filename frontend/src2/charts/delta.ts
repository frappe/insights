import type { DeltaConfig } from 'frappe-ui/charts'
import { __ } from '../translation'
import type { NumberComparisonShow } from '../types/chart.types'
import { printNumber, type ResolvedNumberFormat } from './number_format'

/**
 * The change from what the reading is measured against, as a share of it. Signed the way
 * the data moved: v2 flips the colors for a Measure where down is better, so
 * flipping the number here too would flip it back.
 *
 * Nothing to compare with — a missing number, or one of zero — leaves the figure
 * empty.
 */
export function percentChange(current: number | null, against: number | null): number | null {
	if (current === null || against === null || against === 0) return null
	return ((current - against) / Math.abs(against)) * 100
}

/**
 * The delta props v2's number card takes, for a reading and what it is measured
 * against, printed in the reading's own format. The card and a table cell both
 * hand these to v2's delta helpers, so a change reads the same in either.
 *
 * `change` is a percent of `against`. `delta` is the gap in the reading's own
 * units, scaled as the reading is, with its prefix but not its suffix: the
 * suffix already stands on the reading, and repeating it crowds the change out
 * of its line. A percent's gap is points, not percent: the reading and what it
 * is measured against are both percentages, so the shift between them is a
 * change in percentage points, not a further percent change.
 */
export function deltaOf(
	current: number | null,
	against: number | null,
	show: NumberComparisonShow,
	format: ResolvedNumberFormat,
): DeltaConfig {
	// the reading prints its unit, so the delta's digits print bare
	const digits = { ...format, prefix: undefined, suffix: undefined, scale: 1 }
	const delta: DeltaConfig = { deltaFormat: (value) => printNumber(value, digits) }
	if (show === 'delta') {
		delta.delta =
			current === null || against === null ? null : (current - against) * format.scale
		if (format.prefix) delta.deltaPrefix = format.prefix
		if (format.scale === 100) delta.deltaSuffix = ' ' + __('pts')
	} else {
		delta.delta = percentChange(current, against)
		delta.deltaSuffix = '%'
	}
	return delta
}
