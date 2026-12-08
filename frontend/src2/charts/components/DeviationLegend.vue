<script setup lang="ts">
import { useChartTokens } from 'frappe-ui/charts'
import { computed, ref } from 'vue'
import { __ } from '../../translation'
import { deviationFill } from '../../query/components/formatting_colors'
import type { FormatGroupArgs } from '../../query/components/formatting_utils'

// The key to the two tints a column compared with its normal can take. It sits
// in space a footer already has, so it renders nothing of its own around it, and
// it names the baseline only when every rule shares one.
const props = defineProps<{ formatGroup?: FormatGroupArgs }>()

const $root = ref<HTMLElement>()
const { tokens } = useChartTokens($root)

const baselines = computed(() => {
	const names = new Set<string>()
	for (const format of props.formatGroup?.formats || []) {
		if (format.mode === 'deviation_rules') names.add(format.baseline ?? 'median')
	}
	return [...names]
})

const LABELS = {
	median: { above: __('Above median'), below: __('Below median') },
	average: { above: __('Above average'), below: __('Below average') },
	mixed: { above: __('Above normal'), below: __('Below normal') },
}

const items = computed(() => {
	if (!baselines.value.length) return []
	const labels =
		LABELS[baselines.value.length > 1 ? 'mixed' : (baselines.value[0] as 'median' | 'average')]
	return (['above', 'below'] as const).map((direction) => ({
		label: labels[direction],
		fills: [
			deviationFill(direction, 1, tokens.value),
			deviationFill(direction, 2, tokens.value),
		],
	}))
})
</script>

<template>
	<span v-if="items.length" ref="$root" class="flex items-center gap-3 text-sm text-ink-gray-5">
		<span v-for="item in items" :key="item.label" class="flex items-center gap-1.5">
			<span class="flex h-2.5 overflow-hidden rounded-[2px]">
				<span
					v-for="(fill, i) in item.fills"
					:key="i"
					class="w-2"
					:style="{ backgroundColor: fill?.backgroundColor }"
				/>
			</span>
			{{ item.label }}
		</span>
	</span>
</template>
