<script setup lang="tsx">
import { useTimeAgo } from '@vueuse/core'
import { ListView } from 'frappe-ui/experimental'
import { Plus, SearchIcon } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import IndicatorIcon from '../../components/Icons/IndicatorIcon.vue'
import { getUniqueId } from '../../helpers'
import { __ } from '../../translation'
import useAlertStore, { alertRows } from '../alert'
import { Query } from '../query'

const emit = defineEmits({
	'set-current-alert-name': (alert_name: string) => true,
})
const props = defineProps<{ query: Query }>()

const show = defineModel()

const alertStore = useAlertStore()
alertStore.loadAlerts(props.query.doc.name)

const searchQuery = ref('')
const filteredAlerts = computed(() => {
	const rows = alertRows(alertStore.alerts)
	if (!searchQuery.value) {
		return rows
	}
	return rows.filter(
		(alert: any) =>
			alert.title.toLowerCase().includes(searchQuery.value.toLowerCase()) ||
			alert.owner_name.toLowerCase().includes(searchQuery.value.toLowerCase()),
	)
})

const listOptions = ref({
	columns: [
		{
			label: __('Title'),
			key: 'title',
		},
		{
			label: __('Status'),
			key: 'enabled',
			getLabel: (props: any) => {
				return props.row.enabled ? __('Enabled') : __('Disabled')
			},
			prefix: (props: any) => {
				const color = props.row.enabled ? 'text-ink-green-5' : 'text-ink-gray-4'
				return <IndicatorIcon class={color} />
			},
		},
		{
			label: __('Created By'),
			key: 'owner',
			getLabel: (props: any) => props.row.owner_name,
		},
		{
			label: __('Last Execution'),
			key: 'last_execution',
			getLabel: (props: any) => {
				if (!props.row.last_execution) {
					return ''
				}
				return useTimeAgo(props.row.last_execution).value
			},
		},
	],
	rows: filteredAlerts,
	rowKey: 'name',
	options: {
		selectable: true,
		showTooltip: false,
		onRowClick: (alert: any) => {
			emit('set-current-alert-name', alert.name)
			show.value = false
		},
		emptyState: {
			title: __('No alerts'),
			description: __('Set up alerts to get notified when a condition is met'),
			button: {
				label: __('New Alert'),
				variant: 'solid',
				onClick: () => {
					emit('set-current-alert-name', 'new-alert-' + getUniqueId())
					show.value = false
				},
			},
		},
	},
})
</script>

<template>
	<Dialog v-model:open="show" :title="__('Alerts')" size="2xl">
		<template #default>
			<div class="flex h-[30rem] w-full flex-1 flex-col gap-3 overflow-auto text-base">
				<div class="flex justify-between gap-2 overflow-visible py-1">
					<FormControl :placeholder="__('Search')" v-model="searchQuery" :debounce="300">
						<template #prefix>
							<SearchIcon class="h-4 w-4 text-ink-gray-4" />
						</template>
					</FormControl>
					<Button
						:label="__('New Alert')"
						variant="outline"
						@click="
							() => {
								emit('set-current-alert-name', 'new-alert-' + getUniqueId())
								show = false
							}
						"
					>
						<template #prefix>
							<Plus class="h-4 w-4 text-ink-gray-6" stroke-width="1.5" />
						</template>
					</Button>
				</div>
				<ListView class="h-full" v-bind="listOptions"> </ListView>
			</div>
		</template>
	</Dialog>
</template>
