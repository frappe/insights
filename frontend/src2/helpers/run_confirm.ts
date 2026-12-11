export type ConfirmingDialog = {
	hide: () => void
	setLoading: (loading: boolean) => void
	setError: (error: unknown) => void
}

/**
 * Runs a dialog's confirm. Work that returns a promise keeps the dialog open,
 * its button loading, until it settles: it closes once the work is done, and
 * shows the error in place if it fails, so the reader can retry or cancel.
 */
export async function runConfirm(work: () => unknown, dialog: ConfirmingDialog) {
	dialog.setError(null)
	try {
		const result = work()
		if (!isPromise(result)) return dialog.hide()
		dialog.setLoading(true)
		await result
		dialog.hide()
	} catch (error) {
		dialog.setError(error)
	} finally {
		dialog.setLoading(false)
	}
}

function isPromise(value: unknown): value is PromiseLike<unknown> {
	return !!value && typeof (value as PromiseLike<unknown>).then === 'function'
}
