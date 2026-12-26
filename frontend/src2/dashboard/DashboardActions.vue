<script setup lang="ts">
import { MoreHorizontal } from 'lucide-vue-next'
import { computed } from 'vue'
import { APP_PATH } from '../app_path'
import { __ } from '../translation'
import type { DashboardAction } from './view'

// The first action renders as a button, and the rest go in one menu. A pinned
// action is a button too, before the first, so it moves nothing when it appears.
// `DashboardBody` decides which actions there are.
const props = defineProps<{ actions: DashboardAction[] }>()

const unpinned = computed(() => props.actions.filter((action) => !action.pinned))
const buttons = computed(() => [
	...props.actions.filter((action) => action.pinned),
	...unpinned.value.slice(0, 1),
])
const rest = computed(() => unpinned.value.slice(1).map(toOption))

// `resolveHref` returns a URL under the app's base, but the router matches the
// path without it. So the same constant removes it here.
function toRoute(href: string) {
	return href.startsWith(APP_PATH) ? href.slice(APP_PATH.length) || '/' : href
}

// A `route` renders as a router link on both a Button and a menu item, so the
// link stays in the app.
function target(action: DashboardAction) {
	return 'href' in action ? { route: toRoute(action.href) } : { onClick: action.onClick }
}

function toOption(action: DashboardAction) {
	return { label: action.label, icon: action.icon, ...target(action) }
}
</script>

<template>
	<!-- on a phone the label would take the room of the dashboard's name in the
	     header, so a button is its icon alone -->
	<template v-for="button in buttons" :key="button.icon">
		<Button
			class="max-sm:hidden"
			variant="outline"
			:label="button.label"
			:iconLeft="button.icon"
			v-bind="target(button)"
		/>
		<Button
			class="sm:hidden"
			variant="outline"
			:label="button.label"
			:icon="button.icon"
			v-bind="target(button)"
		/>
	</template>
	<Dropdown v-if="rest.length" align="end" :options="rest">
		<Button variant="outline" :label="__('More')">
			<template #icon>
				<MoreHorizontal class="h-4 w-4 text-ink-gray-6" stroke-width="1.5" />
			</template>
		</Button>
	</Dropdown>
</template>
