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
defineProps<{ change?: CellChange; width: string }>()
</script>

<template>
	<span
		class="inline-flex shrink-0 items-center justify-end gap-0.5 whitespace-nowrap"
		:class="change?.toneClass"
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
