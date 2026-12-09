<script setup lang="ts">
import { DatePicker } from 'frappe-ui'
import { useChartTokens } from 'frappe-ui/charts'
import { computed, onMounted, ref, watch } from 'vue'
import FormControl from '../../components/FormControl.vue'
import NumberInput from '../../components/NumberInput.vue'
import RadioGroup from '../../components/ui/Radio.vue'
import RadioGroupItem from '../../components/ui/RadioGroupItem.vue'
import { flattenOptions } from '../../helpers'
import { ColumnOption, GroupedColumnOption } from '../../types/query.types'
import { column } from '../helpers'
import { __ } from '../../translation'
import {
	cell_rules,
	change_rules,
	color_scale,
	ConditionalOperator,
	data_bars,
	date_rules,
	DateOperator,
	DEFAULT_DEVIATION_THRESHOLDS,
	deviation_rules,
	DeviationBaseline,
	FormattingMode,
	FormatType,
	rank_rules,
	RankOperator,
	text_rules,
	TextOperator,
} from './formatting_utils'
import { colorScaleDirection, deviationFill, magnitudeScale } from './formatting_colors'
const format = defineModel<FormattingMode>({ required: true })
const props = defineProps<{
	columnOptions: ColumnOption[] | GroupedColumnOption[]
	formatMode: FormatType
}>()

onMounted(() => {
	if (format.value.column?.column_name) {
		return
	}
	const ruleType = getRuleTypeForColumn('')
	createNewFormat(ruleType, '')
})

watch(
	() => props.formatMode,
	(newMode) => {
		const currentColumn = format.value.column
		if (newMode === 'cell_rules') {
			const ruleType = getRuleTypeForColumn(currentColumn.column_name)
			createNewFormat(ruleType, currentColumn.column_name)
		} else {
			format.value = newScaleFormat(newMode, currentColumn)
		}
	},
)

/** A fresh format of one of the modes that colors a column as a whole. */
function newScaleFormat(
	mode: Exclude<FormatType, 'cell_rules'>,
	formatColumn: FormattingMode['column'],
): FormattingMode {
	if (mode === 'deviation_rules') {
		const [threshold, strongThreshold] = DEFAULT_DEVIATION_THRESHOLDS
		return {
			mode,
			column: formatColumn,
			baseline: 'median',
			threshold,
			strongThreshold,
		} satisfies deviation_rules
	}
	if (mode === 'data_bars') {
		return { mode, column: formatColumn } satisfies data_bars
	}
	if (mode === 'change_rules') {
		return {
			mode,
			column: formatColumn,
			against: column(''),
			show: 'change',
		} satisfies change_rules
	}
	return {
		mode: 'color_scale',
		column: formatColumn,
		colorScale: colorScaleOptions[0].value,
		scaleScope: 'global',
		value: undefined,
	} satisfies color_scale
}

function getRuleTypeForColumn(
	columnName: string,
): 'cell_rules' | 'text_rules' | 'date_rules' | 'rank_rules' {
	const options = flattenOptions(props.columnOptions) as ColumnOption[]
	const col = options.find((c) => c.value === columnName)

	if (!col) return 'cell_rules'

	if (['Date', 'Datetime', 'Time'].includes(col.data_type)) {
		return 'date_rules'
	} else if (['String', 'Text'].includes(col.data_type)) {
		return 'text_rules'
	} else if (['Decimal', 'Number', 'Integer'].includes(col.data_type)) {
		return 'cell_rules'
	}

	return 'cell_rules'
}

function createNewFormat(ruleType: string, columnName: string) {
	switch (ruleType) {
		case 'text_rules':
			const textFormat: text_rules = {
				mode: 'text_rules',
				column: column(columnName),
				operator: textOperatorOptions[0].value,
				color: highlightColorOptions[0].value,
				value: '',
			}
			format.value = textFormat
			break
		case 'date_rules':
			const dateFormat: date_rules = {
				mode: 'date_rules',
				column: column(columnName),
				operator: dateOperatorOptions[0].value,
				color: highlightColorOptions[0].value,
				value: undefined,
			}
			format.value = dateFormat
			break
		case 'rank_rules':
			const rankFormat: rank_rules = {
				mode: 'rank_rules',
				column: column(columnName),
				operator: rankOperatorOptions[0].value,
				color: highlightColorOptions[0].value,
				value: 5,
			}
			format.value = rankFormat
			break
		default:
			const cellFormat: cell_rules = {
				mode: 'cell_rules',
				column: column(columnName),
				operator: operatorOptions[0].value,
				color: highlightColorOptions[0].value,
				value: 0,
			}
			format.value = cellFormat
	}
}

function onColumnChange(column_name: string) {
	if (props.formatMode === 'cell_rules') {
		const ruleType = getRuleTypeForColumn(column_name)
		createNewFormat(ruleType, column_name)
	} else if (props.formatMode === 'change_rules') {
		// The comparison still holds for another column, unless that column is
		// the one it was compared with.
		const kept = format.value as change_rules
		const against = kept.against?.column_name === column_name ? column('') : kept.against
		format.value = { ...kept, column: column(column_name), against } satisfies change_rules
	} else {
		format.value = newScaleFormat(props.formatMode, column(column_name))
	}
}

const columnType = computed(() => {
	if (!props.columnOptions?.length) return
	if (!format.value.column.column_name) return
	const options = flattenOptions(props.columnOptions) as ColumnOption[]
	const col = options.find((c) => c.value === format.value.column.column_name)
	if (!col) return
	return col.data_type
})

const availableColumns = computed(() => {
	const options = flattenOptions(props.columnOptions) as ColumnOption[]

	// a scale, a normal and a bar are all read off numbers
	if (props.formatMode !== 'cell_rules') {
		return options.filter((option) =>
			['Decimal', 'Number', 'Integer'].includes(option.data_type),
		)
	}

	return options
})

// The column a change is read from is any other number column: the one the
// change prints in cannot be measured against itself.
const againstColumns = computed(() =>
	availableColumns.value.filter((option) => option.value !== format.value.column?.column_name),
)

const changeShowOptions = [
	{ label: __('% change'), value: 'change' },
	{ label: __('Difference'), value: 'delta' },
]

const highlightColorOptions = [
	{ label: __('Red'), value: 'red' },
	{ label: __('Green'), value: 'green' },
	{ label: __('Amber'), value: 'amber' },
]

const operatorOptions = [
	{ label: __('equals'), value: '=' as ConditionalOperator },
	{ label: __('not equals'), value: '!=' as ConditionalOperator },
	{ label: __('greater than'), value: '>' as ConditionalOperator },
	{ label: __('greater than or equals'), value: '>=' as ConditionalOperator },
	{ label: __('less than'), value: '<' as ConditionalOperator },
	{ label: __('less than or equals'), value: '<=' as ConditionalOperator },
]

const textOperatorOptions = [
	{ label: __('contains'), value: 'contains' as TextOperator },
	{ label: __('does not contain'), value: 'not_contains' as TextOperator },
	{ label: __('starts with'), value: 'starts_with' as TextOperator },
	{ label: __('ends with'), value: 'ends_with' as TextOperator },
	{ label: __('equals'), value: 'equals_text' as TextOperator },
	{ label: __('does not equal'), value: 'not_equals_text' as TextOperator },
	{ label: __('is empty'), value: 'is_empty' as TextOperator },
	{ label: __('is not empty'), value: 'is_not_empty' as TextOperator },
]

const dateOperatorOptions = [
	{ label: __('is today'), value: 'is_today' as DateOperator },
	{ label: __('is yesterday'), value: 'is_yesterday' as DateOperator },
	{ label: __('is tomorrow'), value: 'is_tomorrow' as DateOperator },
	{ label: __('is this week'), value: 'is_this_week' as DateOperator },
	{ label: __('is last week'), value: 'is_last_week' as DateOperator },
	{ label: __('is this month'), value: 'is_this_month' as DateOperator },
	{ label: __('is last month'), value: 'is_last_month' as DateOperator },
	{ label: __('is this year'), value: 'is_this_year' as DateOperator },
	{ label: __('before date'), value: 'date_before' as DateOperator },
	{ label: __('after date'), value: 'date_after' as DateOperator },
	{ label: __('between dates'), value: 'date_between' as DateOperator },
]

const rankOperatorOptions = [
	{ label: __('Top N values'), value: 'top_n' as RankOperator },
	{ label: __('Bottom N values'), value: 'bottom_n' as RankOperator },
	{ label: __('Top N percent'), value: 'top_percent' as RankOperator },
	{ label: __('Bottom N percent'), value: 'bottom_percent' as RankOperator },
	{ label: __('Above average'), value: 'above_average' as RankOperator },
	{ label: __('Below average'), value: 'below_average' as RankOperator },
]

// The swatches show the ramp they pick, so the option cannot name a color the
// scale does not paint. `useChartTokens` needs an element to scope the lookup;
// an empty ref reads the document, which is where the ramps are defined.
const { tokens } = useChartTokens(ref<HTMLElement>())

const colorScaleOptions = [
	{
		label: __('Higher values'),
		value: 'ascending',
		swatches: computed(() => magnitudeScale(tokens.value, 'ascending')),
	},
	{
		label: __('Lower values'),
		value: 'descending',
		swatches: computed(() => magnitudeScale(tokens.value, 'descending')),
	},
]

// filter out
const ruleTypeOptions = computed(() => {
	const options = []

	if (['Decimal', 'Number', 'Integer'].includes(columnType.value || '')) {
		options.push(
			{ label: __('Value'), value: 'cell_rules' },
			{ label: __('Rank'), value: 'rank_rules' },
		)
	}

	if (['String', 'Text'].includes(columnType.value || '')) {
		options.push({ label: __('Text'), value: 'text_rules' })
	}

	if (['Date', 'Datetime', 'Time'].includes(columnType.value || '')) {
		options.push({ label: __('Date'), value: 'date_rules' })
	}

	return options
})

function onRuleTypeChange(newRuleType: string) {
	createNewFormat(newRuleType, format.value.column.column_name)
}

function onOperatorChange(operator: any) {
	if (format.value.mode === 'cell_rules') {
		;(format.value as cell_rules).operator = operator
	} else if (format.value.mode === 'text_rules') {
		;(format.value as text_rules).operator = operator
	} else if (format.value.mode === 'date_rules') {
		;(format.value as date_rules).operator = operator
	} else if (format.value.mode === 'rank_rules') {
		;(format.value as rank_rules).operator = operator
	}
}

function onColorScaleChange(newColor: string) {
	if (props.formatMode === 'color_scale' && format.value.mode === 'color_scale') {
		format.value.colorScale = newColor
	}
}

function onScaleScopeChange(newScope: 'global' | 'local') {
	if (props.formatMode === 'color_scale' && format.value.mode === 'color_scale') {
		format.value.scaleScope = newScope
	}
}

function onBaselineChange(baseline: string) {
	if (format.value.mode === 'deviation_rules') {
		format.value.baseline = baseline as DeviationBaseline
	}
}

// Each threshold beside the two shades it turns on, above and below normal.
const deviationThresholds = computed(() =>
	(['threshold', 'strongThreshold'] as const).map((key, i) => {
		const strength = (i + 1) as 1 | 2
		return {
			key,
			label: strength === 1 ? __('Light shade') : __('Dark shade'),
			swatches: [
				deviationFill('above', strength, tokens.value),
				deviationFill('below', strength, tokens.value),
			],
		}
	}),
)

function onHighlightColorChange(newColor: string) {
	if (format.value.mode === 'cell_rules') {
		;(format.value as cell_rules).color = newColor
	} else if (format.value.mode === 'text_rules') {
		;(format.value as text_rules).color = newColor
	} else if (format.value.mode === 'date_rules') {
		;(format.value as date_rules).color = newColor
	} else if (format.value.mode === 'rank_rules') {
		;(format.value as rank_rules).color = newColor
	}
}

const isValueRule = computed(() => format.value.mode === 'cell_rules')
const isTextRule = computed(() => format.value.mode === 'text_rules')
const isDateRule = computed(() => format.value.mode === 'date_rules')
const isRankRule = computed(() => format.value.mode === 'rank_rules')

const currentColor = computed(() => {
	if (format.value.mode === 'cell_rules') {
		return (format.value as cell_rules).color
	} else if (format.value.mode === 'text_rules') {
		return (format.value as text_rules).color
	} else if (format.value.mode === 'date_rules') {
		return (format.value as date_rules).color
	} else if (format.value.mode === 'rank_rules') {
		return (format.value as rank_rules).color
	}
	return ''
})

// can use better naming
const isTextValueRule = computed(() => {
	if (!isTextRule.value) return false
	const op = (format.value as text_rules).operator
	return !['is_empty', 'is_not_empty'].includes(op)
})

const isDateValueRule = computed(() => {
	if (!isDateRule.value) return false
	const op = (format.value as date_rules).operator
	return ['date_before', 'date_after', 'date_between'].includes(op)
})

const isRankValueRule = computed(() => {
	if (!isRankRule.value) return false
	const op = (format.value as rank_rules).operator
	return ['top_n', 'bottom_n', 'top_percent', 'bottom_percent'].includes(op)
})

const isInvalidAgainst = computed(() => {
	if (props.formatMode !== 'change_rules') return false
	const against = (format.value as change_rules).against?.column_name
	return !!(against && !againstColumns.value.find((col) => col.value === against))
})

const isInvalidColumn = computed(() => {
	return !!(
		format.value.column.column_name &&
		!availableColumns.value.find((col) => col.value === format.value.column.column_name)
	)
})
</script>

<template>
	<div class="flex flex-col gap-1.5 relative">
		<Combobox
			:label="__('Column')"
			:placeholder="__('Column')"
			:modelValue="format.column?.column_name"
			:options="availableColumns"
			@update:modelValue="onColumnChange($event)"
		/>
		<p v-if="isInvalidColumn" class="text-xs text-ink-red-5">
			{{ __('This column is not in the chart any more. Pick another one.') }}
		</p>
	</div>

	<template v-if="!isInvalidColumn">
		<div v-if="props.formatMode === 'color_scale'" class="w-full flex flex-col gap-4">
			<div>
				<h3 class="text-sm text-ink-gray-5 mb-3">{{ __('Darker shade for') }}</h3>
				<RadioGroup
					name="color-scale"
					:modelValue="colorScaleDirection((format as color_scale).colorScale)"
					@update:modelValue="onColorScaleChange($event)"
				>
					<RadioGroupItem
						v-for="option in colorScaleOptions"
						:key="option.value"
						:value="option.value"
						class="[&_label]:w-full"
					>
						<div class="flex items-center justify-between gap-2 w-full">
							<span class="text-sm">{{ option.label }}</span>
							<!-- the empty slot is shown too: a scale that starts at
							     nothing should show that it does -->
							<div
								class="flex h-2 w-32 overflow-hidden rounded-1 ring-1 ring-outline-gray-1"
							>
								<div
									v-for="(fill, i) in option.swatches.value"
									:key="i"
									class="flex-1"
									:style="{ backgroundColor: fill?.backgroundColor }"
								></div>
							</div>
						</div>
					</RadioGroupItem>
				</RadioGroup>
			</div>

			<div>
				<div class="flex items-center gap-2 mb-3">
					<h3 class="text-sm text-ink-gray-5">{{ __('Compare against') }}</h3>
				</div>
				<RadioGroup
					name="scale-scope"
					:modelValue="(format as color_scale).scaleScope || 'global'"
					@update:modelValue="onScaleScopeChange($event)"
				>
					<RadioGroupItem value="global" class="[&_label]:w-full">
						<div class="flex flex-col gap-0.5">
							<span class="text-sm-medium">{{ __('All columns with a scale') }}</span>
							<span class="text-xs text-ink-gray-4">
								{{ __('One shared range, so the columns read side by side') }}
							</span>
						</div>
					</RadioGroupItem>
					<RadioGroupItem value="local" class="[&_label]:w-full">
						<div class="flex flex-col gap-0.5">
							<span class="text-sm-medium">{{ __('This column only') }}</span>
							<span class="text-xs text-ink-gray-4">
								{{ __('The column gets its own range') }}
							</span>
						</div>
					</RadioGroupItem>
				</RadioGroup>
			</div>
		</div>

		<div v-else-if="props.formatMode === 'deviation_rules'" class="flex w-full flex-col gap-4">
			<div>
				<h3 class="mb-3 text-sm text-ink-gray-5">{{ __('Compare against') }}</h3>
				<RadioGroup
					name="deviation-baseline"
					:modelValue="(format as deviation_rules).baseline || 'median'"
					@update:modelValue="onBaselineChange($event)"
				>
					<RadioGroupItem value="median">
						<span class="text-sm-medium">{{ __("The column's median") }}</span>
					</RadioGroupItem>
					<RadioGroupItem value="average">
						<span class="text-sm-medium">{{ __("The column's average") }}</span>
					</RadioGroupItem>
				</RadioGroup>
			</div>

			<div class="flex flex-col gap-2">
				<h3 class="text-sm text-ink-gray-5">
					{{ __('Shade a cell this far away, in percent') }}
				</h3>
				<div
					v-for="row in deviationThresholds"
					:key="row.key"
					class="flex items-center gap-3"
				>
					<NumberInput
						class="w-20"
						min="0"
						:modelValue="(format as deviation_rules)[row.key]"
						@update:modelValue="(format as deviation_rules)[row.key] = $event"
					/>
					<div class="flex h-4 overflow-hidden rounded-1 ring-1 ring-outline-gray-1">
						<div
							v-for="(fill, j) in row.swatches"
							:key="j"
							class="w-6"
							:style="{ backgroundColor: fill?.backgroundColor }"
						></div>
					</div>
					<span class="text-sm text-ink-gray-6">{{ row.label }}</span>
				</div>
			</div>
		</div>

		<div v-else-if="props.formatMode === 'change_rules'" class="flex w-full flex-col gap-3">
			<Combobox
				:label="__('Compare with')"
				:placeholder="__('Column')"
				:modelValue="(format as change_rules).against?.column_name"
				:options="againstColumns"
				@update:modelValue="(format as change_rules).against = column($event)"
			/>
			<p v-if="isInvalidAgainst" class="-mt-2 text-xs text-ink-red-5">
				{{ __('This column is not in the chart any more. Pick another one.') }}
			</p>
			<div class="flex flex-col gap-1.5">
				<span class="text-xs text-ink-gray-5">{{ __('Show') }}</span>
				<TabButtons
					:options="changeShowOptions"
					:modelValue="(format as change_rules).show || 'change'"
					@update:modelValue="(format as change_rules).show = $event"
				/>
			</div>
			<Toggle
				:label="__('Negative is better')"
				:modelValue="Boolean((format as change_rules).negativeIsBetter)"
				@update:modelValue="(format as change_rules).negativeIsBetter = $event || undefined"
			/>
			<p class="text-xs text-ink-gray-5">
				{{
					__(
						'The compared column is hidden from the table. An export still has both columns.',
					)
				}}
			</p>
		</div>

		<!-- a bar needs nothing but its column -->
		<template v-else-if="props.formatMode === 'data_bars'" />

		<div v-else class="flex flex-col gap-3">
			<template v-if="ruleTypeOptions.length > 1">
				<FormControl
					type="select"
					:label="__('Match by')"
					:placeholder="__('Match by')"
					:modelValue="format.mode"
					:options="ruleTypeOptions"
					@update:modelValue="onRuleTypeChange($event)"
				/>
			</template>

			<template v-if="isValueRule">
				<FormControl
					type="select"
					:label="__('Condition')"
					:placeholder="__('Condition')"
					:modelValue="(format as cell_rules).operator"
					:options="operatorOptions"
					@update:modelValue="onOperatorChange($event)"
				/>
				<NumberInput
					:label="__('Value')"
					:modelValue="(format as cell_rules).value"
					:placeholder="__('Value')"
					@update:modelValue="(format as cell_rules).value = $event"
				/>
			</template>

			<template v-if="isTextRule">
				<FormControl
					type="select"
					:label="__('Condition')"
					:modelValue="(format as text_rules).operator"
					:options="textOperatorOptions"
					@update:modelValue="onOperatorChange($event)"
				/>
				<template v-if="isTextValueRule">
					<FormControl
						type="text"
						:label="__('Text')"
						:modelValue="(format as text_rules).value"
						:placeholder="__('Enter text')"
						@update:modelValue="(format as text_rules).value = $event"
					/>
				</template>
			</template>

			<template v-if="isDateRule">
				<FormControl
					type="select"
					:label="__('Condition')"
					:modelValue="(format as date_rules).operator"
					:options="dateOperatorOptions"
					@update:modelValue="onOperatorChange($event)"
				/>
				<template v-if="isDateValueRule">
					<h3 class="text-sm text-ink-gray-5">{{ __('Date') }}</h3>
					<template v-if="(format as date_rules).operator === 'date_between'">
						<!-- todo: find a proper fix for datepicker v-model -->
						<DatePicker
							v-model="(format as date_rules).value as string"
							:range="true"
						/>
					</template>
					<template v-else>
						<DatePicker
							v-model="(format as date_rules).value as string"
							:range="false"
						/>
					</template>
				</template>
			</template>

			<template v-if="isRankRule">
				<FormControl
					type="select"
					:placeholder="__('Condition')"
					:label="__('Condition')"
					:modelValue="(format as rank_rules).operator"
					:options="rankOperatorOptions"
					@update:modelValue="onOperatorChange($event)"
				/>
				<template v-if="isRankValueRule">
					<NumberInput
						:label="__('How many')"
						:modelValue="(format as rank_rules).value"
						:placeholder="
							(format as rank_rules).operator?.includes('percent')
								? __('A percentage, 1 to 100')
								: __('A number of rows')
						"
						@update:modelValue="(format as rank_rules).value = $event"
					/>
				</template>
			</template>

			<FormControl
				type="select"
				:label="__('Color')"
				:placeholder="__('Color')"
				:modelValue="currentColor"
				:options="highlightColorOptions"
				@update:modelValue="onHighlightColorChange($event)"
			/>
		</div>
	</template>
</template>
