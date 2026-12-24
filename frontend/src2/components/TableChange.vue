<script setup lang="ts">
import type { DeltaDirection } from 'frappe-ui/charts'
import { __ } from '../translation'

export type CellChange = {
	direction: DeltaDirection
	/** The ink v2's number card prints the same tone in. */
	toneClass: string
	text: string
	/** The number the change is measured from, which the grid does not show. */
	title: string
}

// Every cell of a column holds the same width for its change, whether it has
// one or not, so the numbers line up above each other and the changes do too.
//
// A filled cell has picked the ink that reads on its fill, and a green or red
// over a fill it was not picked for can vanish (dark green on a light tint in
// the dark theme). There the change takes the cell's ink and keeps its arrow.
defineProps<{ change?: CellChange; width: string; filled?: boolean }>()
</script>

<template>
	<span
		class="inline-flex shrink-0 items-center justify-end gap-0.5 whitespace-nowrap"
		:class="filled ? '' : change?.toneClass"
		:style="{ minWidth: width }"
		:title="change?.title"
	>
		<template v-if="change">
			<span
				v-if="change.direction !== 'flat'"
				class="size-3 shrink-0"
				:class="
					change.direction === 'up' ? 'lucide-arrow-up-right' : 'lucide-arrow-down-left'
				"
				aria-hidden="true"
			/>
			<span v-if="change.direction !== 'flat'" class="sr-only">
				{{ change.direction === 'up' ? __('up') : __('down') }}
			</span>
			{{ change.text }}
		</template>
	</span>
</template>
