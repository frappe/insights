import { describe, expect, it } from 'vitest'
import { confirmDialog, dialogs } from './confirm_dialog'

describe('a confirm dialog', () => {
	// @feature standard.duplicate
	it('leaves the list once closed, so a page mounted again does not open it again', () => {
		confirmDialog({ title: 'Duplicate Workbook' })
		confirmDialog({ title: 'Delete' })
		const [first, second] = dialogs.value
		expect(first.key).not.toEqual(second.key)

		first.props!.onClose()
		expect(dialogs.value).toEqual([second])
	})
})
