<script setup lang="ts">
import { LoadingIndicator } from 'frappe-ui'
import { __ } from '../translation'

// Dims what is under it and never blurs it: a reload keeps the old content
// readable. z-20 lifts it over a DataTable's sticky header (z-10) and row
// numbers (z-[1]), which would otherwise show through.
const props = defineProps<{ label?: string }>()
</script>

<template>
	<div
		class="absolute inset-0 z-20 flex items-center justify-center rounded-[inherit] bg-surface-base/50"
	>
		<LoadingIndicator size="lg" class="text-ink-gray-4" :label="props.label ?? __('Loading')" />
	</div>
</template>
