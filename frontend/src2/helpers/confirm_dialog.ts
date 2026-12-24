import ConfirmDialog from '../components/ConfirmDialog.vue'
import { VNode, h, ref } from 'vue'

export const dialogs = ref<VNode[]>([])
let dialogCount = 0

export function confirmDialog({
	title = 'Untitled',
	message = '',
	primaryActionLabel = 'Confirm',
	theme = 'gray',
	fields = [],
	onSuccess = () => {},
}: {
	title?: string
	message?: string
	primaryActionLabel?: string
	theme?: 'gray' | 'blue' | 'green' | 'red'
	fields?: any[]
	onSuccess?: (context: { hide: () => void; values: Record<string, any> }) => any
}) {
	// A closed dialog leaves the list. Otherwise a page that mounts the list
	// again, such as a desk island, would open every past confirm again.
	const component = h(ConfirmDialog, {
		key: `confirm-${++dialogCount}`,
		title,
		message,
		theme,
		fields,
		onSuccess,
		primaryActionLabel,
		onClose: () => (dialogs.value = dialogs.value.filter((mounted) => mounted !== component)),
	})
	dialogs.value.push(component)
}
