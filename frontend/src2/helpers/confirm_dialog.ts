import ConfirmDialog from '../components/ConfirmDialog.vue'
import { VNode, h, ref } from 'vue'

export const dialogs = ref<VNode[]>([])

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
	const component = h(ConfirmDialog, {
		title,
		message,
		theme,
		fields,
		onSuccess,
		primaryActionLabel,
	})
	dialogs.value.push(component)
}
