import type { NumberComparisonShow } from '../types/chart.types'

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
 * The gap between a reading and what it is measured against, the way `show`
 * prints it: `change` as a percent of `against`, `delta` in the reading's own
 * units. Nothing when either number is missing.
 */
export function gapOf(
	current: number | null,
	against: number | null,
	show: NumberComparisonShow = 'change',
): number | null {
	if (show === 'delta') return current === null || against === null ? null : current - against
	return percentChange(current, against)
}
