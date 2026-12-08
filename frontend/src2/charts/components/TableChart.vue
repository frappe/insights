<script setup lang="ts">
import { ChartContainer } from 'frappe-ui/charts'
import { computed, defineAsyncComponent, inject, ref, watch } from 'vue'
import DataTable from '../../components/DataTable.vue'
import { findRows } from '../../components/result_pane/find'
import ResultFooter from '../../components/result_pane/ResultFooter.vue'
import ResultStatus from '../../components/result_pane/ResultStatus.vue'
import DeviationLegend from '../../query/components/DeviationLegend.vue'
import { usePagination } from '../../composables/usePagination'
import type { QueryResultColumn, QueryResultRow } from '../../types/query.types'
import { rulesByColumn } from '../../query/components/formatting_utils'
import { tableFindKey, type TableCellEvent, type TableChartProps } from '../adapter/table'

// The grid a Table Chart renders instead of a plot. It is a filler like any
// other: the title and every state around it are `ChartBody`'s, and the card is
// whoever rendered the chrome, so nothing here renders a surface of its own. It holds the
// table and reports a cell, and everything it puts on the table was decided in
// `adapter/table.ts`.
const props = defineProps<TableChartProps>()

const emit = defineEmits<{
	// eslint-disable-next-line no-unused-vars
	cellClick: [event: TableCellEvent]
}>()

// The find the host's box asks for. It runs over the rows this grid was handed
// — formatted, so a date matches the way it prints — and never over the ones
// the server kept back. A host with no find box provides none and every row
// stands.
const findText = inject(tableFindKey, ref(''))
const matches = computed(() => findRows(props.rows, findText.value))

const pagination = usePagination({
	pageSize: () => props.page?.size ?? 100,
	rowCount: () => props.rows.length,
	totalRowCount: () => props.page?.totalRowCount,
	currentPage: () => props.page?.current,
	onPageChange: (page) => props.page?.goTo?.(page),
	enabled: true,
})

const ExportDialog = defineAsyncComponent(() => import('../../components/ExportDialog.vue'))
const showExportDialog = ref(false)
watch(
	() => props.download?.downloading,
	(downloading, wasDownloading) => {
		if (wasDownloading && !downloading) showExportDialog.value = false
	},
)

// The legend keys only the tints a cell can take: none while the chart-wide
// scale paints every cell, and none for a rule that names no rendered column.
const legendFormats = computed(() => {
	if (props.enableColorScale) return undefined
	const byColumn = rulesByColumn(
		props.formatGroup?.formats,
		props.columns.map((column) => column.name),
	)
	return { formats: Object.values(byColumn).flat(), columns: [] }
})

function onDrilldown(column: QueryResultColumn, row: QueryResultRow) {
	emit('cellClick', { column, row })
}
</script>

<template>
	<ChartContainer :title="props.title" :subtitle="props.subtitle">
		<template v-if="$slots['title-suffix']" #title-suffix>
			<slot name="title-suffix" />
		</template>

		<template v-if="$slots.actions" #actions>
			<slot name="actions" />
		</template>

		<!-- The grid runs to the card's own edges, so its first and last columns
		     end on the card border instead of floating 16px inside it. Nothing
		     else in the card moves: the title keeps the card's padding, and the
		     card clips the overhang. The chrome names its own padding in
		     `--chart-card-inset`, and a table with no card around it bleeds by
		     nothing.
		     The footer runs to the card's bottom edge the same way. frappe-ui pads
		     a chart with no legend by 0.75rem to stand in for one, and a table
		     never has a legend, so the grid covers that pad and the card's bottom
		     padding (`--chart-card-inset-bottom`).
		     The last column drops its own right border once it is flush: the
		     card's border is already that line, and both rendered is a double rule.
		     A box of its own, not classes on the table: DataTable renders a
		     fragment — the grid, the empty state and the loading veil are
		     siblings — so an inherited class would reach none of them.
		     The card renders the one loading veil, over the whole card: the grid
		     does not know a run is in flight and never veils itself. -->
		<div
			class="relative [&_tr>*:last-child]:border-r-0 [margin-inline:calc(var(--chart-card-inset,0px)*-1)] [width:calc(100%_+_2_*_var(--chart-card-inset,0px))] [height:calc(100%_+_0.75rem_+_var(--chart-card-inset-bottom,0px))] [margin-bottom:calc(-0.75rem_-_var(--chart-card-inset-bottom,0px))]"
		>
			<DataTable
				:columns="props.columns"
				:rows="matches"
				:sort-order="props.sortOrder"
				:on-sort-change="props.onSortChange"
				:on-drilldown="props.drillable ? onDrilldown : undefined"
				:show-column-totals="props.showColumnTotals"
				:show-row-totals="props.showRowTotals"
				:enable-color-scale="props.enableColorScale"
				:format-group="props.formatGroup"
				:sticky-columns="props.stickyColumns"
				:column-widths="props.columnWidths"
				:text-wrap="props.textWrap"
				:column-formats="props.columnFormats"
				:number-format="props.numberFormat"
				:number-formats="props.numberFormats"
				:cell-link="props.cellLink"
				:replace-nulls-with-zeros="!props.blankEmptyCells"
				:current-page="props.page?.current"
				:page-size="props.page?.size"
			>
				<template v-if="props.page" #footer>
					<ResultFooter
						:pagination="pagination"
						:on-export="props.download ? () => (showExportDialog = true) : undefined"
					>
						<template #left>
							<ResultStatus
								:paging="pagination"
								:loaded-count="props.rows.length"
								:total-row-count="props.page.totalRowCount"
								:on-fetch-count="props.page.fetchCount"
							/>
							<DeviationLegend class="ml-auto pl-3" :format-group="legendFormats" />
						</template>
					</ResultFooter>
				</template>
			</DataTable>
		</div>

		<ExportDialog
			v-if="props.download && showExportDialog"
			v-model="showExportDialog"
			:downloading="props.download.downloading"
			:default-filename="props.title"
			@export="(format, filename) => props.download?.exportResults(format, filename)"
			@cancel="props.download?.cancelDownload()"
		/>
	</ChartContainer>
</template>
