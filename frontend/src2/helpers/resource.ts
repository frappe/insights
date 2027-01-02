import { useStorage, watchDebounced } from '@vueuse/core'
import { isEqual } from 'es-toolkit'
import { call } from 'frappe-ui'
import { computed, reactive, ref, UnwrapRef } from 'vue'
import { refusalOf, type Refusal } from '../not_permitted'
import { __ } from '../translation'
import { confirmDialog } from './confirm_dialog'
import { watchDocUpdates } from './doc_updates'
import { copy, showErrorToast, waitUntil, watchToggle } from './index'
import { changedFields, conflictingFields, mergeWriteAnswer, takeBackRefusal } from './write_answer'
// import json_diff from 'https://cdn.jsdelivr.net/npm/json-diff@1.0.6/+esm'

type Document = {
	doctype: string
	name: string
	owner: string
	[key: string]: any
}

const DEFAULT_API = {
	get: 'insights.api.get_doc',
	insert: 'frappe.client.insert',
	update: 'insights.api.save_doc',
	delete: 'frappe.client.delete',
	call: 'insights.api.run_doc_method',
}

type ApiMethods = typeof DEFAULT_API

type DocumentResourceOptions<T extends Document> = {
	initialDoc: T
	transform?: (doc: T) => T
	enableAutoSave?: boolean
	disableLocalStorage?: boolean
	apiMethods?: Partial<ApiMethods>
	/** The page says why the document did not load in place of it, so the failure is not toasted. */
	showsLoadFailure?: boolean
	/** Fields the server computes on every read. A document never holds an edit to one. */
	computedFields?: string[]
}

export default function useDocumentResource<T extends Document>(
	doctype: string,
	name: string,
	options: DocumentResourceOptions<T>,
) {
	const doc = ref(copy(options.initialDoc))
	const originalDoc = ref(copy(options.initialDoc))
	const docname = ref(String(name))
	const isLocal = ref(docname.value.startsWith('new-'))
	const isLoading = ref(docname.value && !docname.value.startsWith('new-'))
	const isLoaded = ref(false)
	const loadFailure = ref<Refusal | 'failed'>()
	const isSaving = ref(false)
	const isDeleting = ref(false)
	const autoSave = ref(options.enableAutoSave ?? false)

	const methods = { ...DEFAULT_API, ...options.apiMethods }

	const lifecycleHooks = {
		afterLoad: new Set<Function>(),
		beforeInsert: new Set<Function>(),
		afterInsert: new Set<Function>(),
		beforeSave: new Set<Function>(),
		afterSave: new Set<Function>(),
		/** Runs with the document as it was, once someone else's changes are in it. */
		afterMerge: new Set<Function>(),
	}

	const transformFn = options.transform || ((doc: T) => doc)

	// Both sides go through `copy` because `originalDoc` is one: a key set to
	// `undefined` is dropped by the clone and kept on the document, and a deep
	// equality that counts keys then calls a document dirty that a save cannot
	// clean — autoSave writes it, the response replaces the document, whatever
	// wrote the `undefined` writes it again.
	const isDirty = computed(() => !isEqual(copy(doc.value), originalDoc.value))

	// A surface waits on this before it renders the document. A local document has
	// nothing to load, so it is ready the moment it is made.
	const isPending = computed(() => !isLoaded.value && !isLocal.value)

	async function insertDoc() {
		if (!isLocal.value) return
		await executeHooks(lifecycleHooks.beforeInsert)

		isSaving.value = true
		const sentDoc = copy(removeMetaFields(doc.value))
		const newDoc = await call(methods.insert, {
			doc: {
				doctype,
				...sentDoc,
			},
		})
			.catch(showErrorToast)
			.finally(() => (isSaving.value = false))

		updateDocState(newDoc, sentDoc)
		isLocal.value = false
		// the document exists now, so a surface that waits for one may open on it
		isLoaded.value = true
		await executeHooks(lifecycleHooks.afterInsert)
		return newDoc
	}

	async function saveDoc() {
		if (isSaving.value) {
			await waitUntil(() => !isSaving.value)
			return doc.value
		}

		if (!isDirty.value && !isLocal.value) {
			return doc.value
		}

		isSaving.value = true
		await executeHooks(lifecycleHooks.beforeSave)

		if (isLocal.value) {
			await insertDoc()
		} else {
			await updateDoc()
		}

		isSaving.value = false
		await executeHooks(lifecycleHooks.afterSave)

		return doc.value
	}

	async function updateDoc() {
		isSaving.value = true
		let sentDoc: any
		const write = async () => {
			sentDoc = copy(removeMetaFields(doc.value))
			const newDoc = await call(methods.update, {
				doctype,
				name: docname.value,
				changes: changedFields(sentDoc, originalDoc.value),
				modified: originalDoc.value.modified ?? null,
			})
			if (newDoc) {
				updateDocState(newDoc, sentDoc)
			}
		}
		try {
			try {
				await write()
			} catch (error) {
				if (!isOutdated(error) || !(await mergeStoredDoc(await readStoredDoc())))
					throw error
				if (isDirty.value) await write()
			}
		} catch (error) {
			// Under autosave, a rejected value would block every later save. The
			// document stays dirty, each edit triggers another save, and the
			// server rejects the same payload again. So the rejected value is
			// reverted. A manual save has no such loop, so it keeps every edit.
			// So does a request that never reached the server.
			if (autoSave.value && isRefusal(error)) {
				doc.value = takeBackRefusal(
					{ ...doc.value },
					originalDoc.value,
					sentDoc,
				) as typeof doc.value
			}
			showErrorToast(error as Error)
		} finally {
			isSaving.value = false
		}
	}

	async function loadDoc() {
		if (isLocal.value) return

		isLoading.value = true

		const _doc = await call(methods.get, {
			doctype,
			name: docname.value,
		})
			.catch((error) => {
				loadFailure.value = refusalOf(error) ?? 'failed'
				if (!options.showsLoadFailure) showErrorToast(error)
			})
			.finally(() => (isLoading.value = false))

		if (!_doc) return

		loadFailure.value = undefined
		updateDocState(_doc)
		await executeHooks(lifecycleHooks.afterLoad, [doc.value])
		isLoading.value = false
		isLoaded.value = true
	}

	function readStoredDoc() {
		return call(methods.get, { doctype, name: docname.value })
	}

	/**
	 * Someone else saved the document after this copy was read. Their changes
	 * come in, and the author's edits stay on top of them. Where both changed one
	 * field, the author picks which to keep. Returns false when the author closes
	 * the question without an answer.
	 */
	async function mergeStoredDoc(storedDoc: any) {
		const baseDoc = copy(removeMetaFields(originalDoc.value))
		const computedFields = options.computedFields ?? []
		const dropEdits = (fields: string[]) =>
			Object.assign(
				doc.value,
				Object.fromEntries(fields.map((field) => [field, copy(baseDoc[field])])),
			)

		dropEdits(computedFields)
		const conflicts = conflictingFields(
			removeMetaFields(doc.value),
			transformFn({ ...storedDoc }),
			baseDoc,
		)
		if (conflicts.length) {
			const keep = await askWhichToKeep(doc.value.title)
			if (!keep) return false
			if (keep === 'theirs') dropEdits(conflicts)
		}

		const before = doc.value
		updateDocState(storedDoc, baseDoc)
		await executeHooks(lifecycleHooks.afterMerge, [before])
		return true
	}

	// `showError: false` leaves the failure to a caller that knows whether it
	// still matters, like a request the reader has already moved on from
	async function callMethod(method: string, args: any = {}, { showError = true } = {}) {
		isLoading.value = true
		const request = call(methods.call, {
			method,
			docs: {
				...(doc.value || {}),
				__islocal: isLocal.value,
			},
			args,
		}).finally(() => (isLoading.value = false))
		const response = await (showError ? request.catch(showErrorToast) : request)
		return response.message
	}

	async function deleteDoc() {
		isDeleting.value = true
		await call(methods.delete, {
			doctype: doctype,
			name: docname.value,
		})
			.catch(showErrorToast)
			.finally(() => (isDeleting.value = false))
	}

	// `sentDoc` is the deep clone a write sent. Pass it and the answer is read
	// as the receipt it is — see `mergeWriteAnswer`. Leave it out to replace the
	// document, which is what a load wants.
	function updateDocState(newDoc: any, sentDoc?: any) {
		const currentDoc = removeMetaFields(doc.value)
		const answer = transformFn({ ...newDoc }) as UnwrapRef<T>

		// The answer says what the server holds, so it is the new baseline even
		// where the document has moved past it.
		originalDoc.value = copy(answer)

		if (sentDoc) {
			mergeWriteAnswer(currentDoc, answer, sentDoc)
		}

		doc.value = answer
		docname.value = newDoc.name
	}

	const executeHooks = async (hooks: Set<Function>, args: any[] = []) => {
		await Promise.all(Array.from(hooks).map((fn) => fn(...args)))
	}

	const setupAutoSave = () => {
		// Watch the document, not `isDirty`. `isDirty` is a boolean, so an edit
		// that lands while a write is in flight leaves it true and raises no
		// new edge. The document itself changes, so the debounce re-arms and
		// the kept edit reaches the server.
		watchToggle(doc, () => isDirty.value && saveDoc(), {
			toggleCondition: () => autoSave.value && !isLocal.value,
			immediate: true,
			deep: true,
			debounce: 1500,
		})
	}

	const setupLocalStorage = () => {
		if (options.disableLocalStorage) return

		const storageKey = `insights:resource:${doctype}:${docname.value}`
		const storage = useStorage(storageKey, {
			doc: null as any,
			originalDoc: null as any,
		})

		if (storage.value?.doc) {
			const isStale =
				new Date(doc.value.modified).getTime() >
				new Date(storage.value.doc.modified).getTime()

			if (!isStale) {
				doc.value = storage.value.doc
				originalDoc.value = storage.value.originalDoc
			}
		}

		watchDebounced(
			isDirty,
			() => {
				storage.value = isDirty.value
					? {
							doc: doc.value,
							originalDoc: originalDoc.value,
					  }
					: null
			},
			{
				immediate: true,
				deep: true,
			},
		)
	}

	const setupRealtimeUpdates = () => {
		watchDocUpdates(doctype, docname.value, async (modified) => {
			// the author's own save is announced before its answer arrives
			await waitUntil(() => !isSaving.value)
			const readFrom = originalDoc.value.modified
			if (isDirty.value || modified === readFrom) return
			// eslint-disable-next-line no-restricted-syntax -- nobody asked for this read, and the next save meets the same failure and shows it
			const storedDoc = await readStoredDoc().catch(() => undefined)
			if (!storedDoc) return
			// The author has edited or saved since, so this answer may be the older
			// one. Their next save brings the change in.
			if (isDirty.value || isSaving.value || originalDoc.value.modified !== readFrom) return
			await mergeStoredDoc(storedDoc)
		})
	}

	loadDoc().then(() => {
		// nothing was handed over, so there is nothing to keep or to save
		if (loadFailure.value) return
		setupLocalStorage()
		setupAutoSave()
		// A form saved by hand is closed when it is done. Only a document that
		// saves itself stays open beside someone else's.
		if (!options.enableAutoSave) return
		if (isLocal.value) lifecycleHooks.afterInsert.add(setupRealtimeUpdates)
		else setupRealtimeUpdates()
	})

	return reactive({
		doctype,
		name: docname,
		doc: doc,
		originalDoc: originalDoc,
		isdirty: isDirty,
		islocal: isLocal,
		loading: isLoading,
		isloaded: isLoaded,
		pending: isPending,
		loadFailure,
		saving: isSaving,
		deleting: isDeleting,
		autoSave: autoSave,

		onBeforeInsert: (fn: Function) => lifecycleHooks.beforeInsert.add(fn),
		onAfterInsert: (fn: Function) => lifecycleHooks.afterInsert.add(fn),
		onBeforeSave: (fn: Function) => lifecycleHooks.beforeSave.add(fn),
		onAfterSave: (fn: Function) => lifecycleHooks.afterSave.add(fn),
		onAfterLoad: (fn: Function) => lifecycleHooks.afterLoad.add(fn),
		onAfterMerge: (fn: Function) => lifecycleHooks.afterMerge.add(fn),

		insert: insertDoc,
		save: saveDoc,
		load: loadDoc,
		call: callMethod,
		delete: deleteDoc,
	})
}

export type DocumentResource<T extends Document> = ReturnType<typeof useDocumentResource<T>>

const metaFields = [
	'doctype',
	'name',
	'owner',
	'creation',
	'modified',
	'modified_by',
	'docstatus',
	'parent',
	'parentfield',
	'parenttype',
]

/** The server rejected the write with a permission or validation error. */
function isRefusal(error: any) {
	return !isOutdated(error) && (error?.status === 403 || error?.status === 417)
}

/** The document changed on the server after this copy was read. */
function isOutdated(error: any) {
	return error?.exc_type === 'TimestampMismatchError'
}

function askWhichToKeep(title?: string) {
	return new Promise<'mine' | 'theirs' | undefined>((resolve) =>
		confirmDialog({
			title: __('Changed Elsewhere'),
			message: __(
				'Someone else, or another tab, saved a different version of what you are editing in {0}. Keep yours to replace it, or load theirs to drop your edit.',
				title || __('this document'),
			),
			primaryActionLabel: __('Keep Mine'),
			secondaryAction: { label: __('Load Theirs'), onClick: () => resolve('theirs') },
			onSuccess: () => resolve('mine'),
			// after an answer this does nothing: a promise resolves once
			onClose: () => resolve(undefined),
		}),
	)
}

function removeMetaFields(doc: any) {
	const newDoc = { ...doc }
	metaFields.forEach((field) => delete newDoc[field])
	return newDoc
}
