<script setup lang="ts">
import { Avatar, createResource } from 'frappe-ui'
import { ArrowUpRight, Book } from 'lucide-vue-next'
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import dayjs from '../helpers/dayjs'
import { __ } from '../translation'

const router = useRouter()

// every workbook the reader may open, with its owner's name
const listParams = (search_term = '') => ({
	search_term,
	limit: 20,
	sources: ['created', 'shared', 'others'],
})
const workbooks = createResource({
	url: 'insights.api.workbooks.get_workbooks',
	params: listParams(),
	cache: 'insights_workbooks',
	auto: true,
})

const searchQuery = ref('')
watch(searchQuery, (query) => {
	workbooks.submit(listParams(query))
})
</script>

<template>
	<div class="flex h-full flex-col overflow-hidden">
		<div class="flex items-center space-x-2">
			<div class="rounded-4 bg-surface-gray-2 p-1">
				<Book class="h-4 w-4 text-ink-gray-6" stroke-width="1.5" />
			</div>
			<div class="text-lg">{{ __('Workbooks') }}</div>
		</div>
		<div class="mt-3 flex-1 overflow-hidden p-1">
			<!-- list of recent records -->
			<ul
				v-if="workbooks.data?.length > 0"
				class="relative flex flex-1 flex-col overflow-y-auto"
			>
				<li class="border-b"></li>
				<li
					v-for="(row, idx) in workbooks.data"
					:key="idx"
					class="flex h-10 cursor-pointer items-center gap-4 border-b transition-colors hover:bg-surface-gray-1"
					@click="router.push(`/workbook/${row.name}`)"
				>
					<ArrowUpRight class="h-4 w-4 text-ink-gray-6" stroke-width="1.5" />
					<div class="w-[50%] truncate">{{ row.title }}</div>
					<div class="flex-1 text-sm text-ink-gray-4">
						<Avatar :label="row.owner_name" />
						<span class="ml-1.5">{{ row.owner_name }}</span>
					</div>
					<div class="flex-1 text-sm text-ink-gray-4">
						{{ (dayjs(row.creation) as any).fromNow() }}
					</div>
				</li>
			</ul>

			<!-- empty state -->
			<div v-else class="flex h-full w-full items-center justify-center">
				<div class="flex flex-col items-center space-y-2">
					<div class="text-lg text-ink-gray-5">{{ __('No workbooks created') }}</div>
					<div class="text-sm text-ink-gray-5">
						{{
							__(
								'Your workbooks will appear here. Create a new workbook to get started.',
							)
						}}
					</div>
				</div>
			</div>
		</div>
	</div>
</template>
