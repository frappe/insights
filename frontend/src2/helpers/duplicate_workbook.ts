import { toast } from 'frappe-ui'
import { __ } from '../translation'
import { confirmDialog } from './confirm_dialog'
import { showErrorToast, wasShown } from './index'

/**
 * The one confirm for duplicating a workbook: from the workbook's menu, and from
 * a dashboard the reader may not edit. `message` says what the copy holds, for
 * the page it is asked from. A refusal is shown once, as a toast.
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
		onSuccess: () =>
			options
				.duplicate()
				.then((copy) => {
					toast.success(__('Workbook duplicated successfully'))
					options.open(copy)
				})
				.catch((err) => {
					if (!wasShown(err)) showErrorToast(err, false)
				}),
	})
}
