import { toast } from 'frappe-ui'
import { __ } from '../translation'
import { confirmDialog } from './confirm_dialog'

/**
 * The one confirm for duplicating a workbook: from the workbook's menu, and from
 * a dashboard the reader may not edit. `message` says what the copy holds, for
 * the page it is asked from. `duplicate` must not toast a refusal itself: the
 * dialog shows it.
 */
export function confirmDuplicateWorkbook(options: {
	message: string
	duplicate: () => Promise<string>
	open: (copy: string) => void
}) {
	confirmDialog({
		title: __('Duplicate Workbook'),
		message: options.message,
		primaryActionLabel: __('Duplicate Workbook'),
		// the dialog stays open until the copy is made, and shows a refusal in place
		onSuccess: () =>
			options.duplicate().then((copy) => {
				toast.success(__('Workbook duplicated successfully'))
				options.open(copy)
			}),
	})
}
