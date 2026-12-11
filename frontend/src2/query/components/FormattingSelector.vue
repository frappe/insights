<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { __ } from '../../translation'
import { ColumnOption, GroupedColumnOption } from '../../types/query.types'
import { column } from '../helpers'
import FormatRule from './FormatRule.vue'
import { FormatGroupArgs, FormattingMode, FormatType } from './formatting_utils'

const props = defineProps<{
	initialRule?: FormattingMode | null
	columnOptions: ColumnOption[] | GroupedColumnOption[]
}>()

const emit = defineEmits<{
	close: []
	select: [formatGroup: FormatGroupArgs]
}>()

const current = reactive<FormattingMode>(
	props.initialRule
		? ({ ...props.initialRule } as FormattingMode)
		: ({
				mode: 'cell_rules',
				column: column(''),
				operator: '=',
				color: 'red',
				value: 0,
		  } as any),
)

const SCALE_MODES = ['color_scale', 'deviation_rules', 'data_bars', 'change_rules'] as const
const selectedFormatMode = ref<FormatType>(
	(SCALE_MODES as readonly string[]).includes(current.mode)
		? (current.mode as FormatType)
		: 'cell_rules',
)

// A rule of another mode is a new object, so the old mode's keys must not
// stay behind on the one that is saved.
function replaceCurrent(next: FormattingMode) {
	for (const key of Object.keys(current)) delete (current as any)[key]
	Object.assign(current, next)
}

function applyFormatting() {
	const group: FormatGroupArgs = { formats: [current], columns: [current.column] }
	emit('select', group)
}

// A change rule with nothing to compare with changes nothing in the table.
const isComplete = computed(() => current.mode !== 'change_rules' || !!current.against?.column_name)

const hasChanged = computed(() => {
	if (!props.initialRule) return true
	return JSON.stringify(props.initialRule) !== JSON.stringify(current)
})
</script>

<template>
	<div class="min-w-[20rem] rounded-6 bg-surface-base px-4 pb-6 pt-5 sm:px-6">
		<div class="flex items-center justify-between pb-4">
			<h3 class="text-3xl-semibold leading-6 text-ink-gray-8">Formatting Rule</h3>
			<Button variant="ghost" @click="() => emit('close')" icon="lucide-x" size="md">
			</Button>
		</div>

		<div class="flex flex-col gap-3">
			<FormControl
				type="select"
				v-model="selectedFormatMode"
				:label="__('Format Type')"
				:options="[
					{ label: __('Highlight cells'), value: 'cell_rules' },
					{ label: __('Color scale'), value: 'color_scale' },
					{ label: __('Above or below normal'), value: 'deviation_rules' },
					{ label: __('Data bars'), value: 'data_bars' },
					{ label: __('Change from'), value: 'change_rules' },
				]"
			>
			</FormControl>
			<FormatRule
				:modelValue="current"
				:columnOptions="props.columnOptions"
				:formatMode="selectedFormatMode"
				@update:modelValue="replaceCurrent"
			/>
		</div>
		<div class="mt-6 flex items-center justify-end gap-2">
			<Button
				label="Apply"
				variant="solid"
				:disabled="!hasChanged || !isComplete"
				@click="applyFormatting"
			/>
		</div>
	</div>
</template>
