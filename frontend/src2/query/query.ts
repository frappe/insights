import { useDebouncedRefHistory } from '@vueuse/core'
import { isEqual } from 'es-toolkit'
import { call, dayjs, toast } from 'frappe-ui'
import { computed, reactive, ref, toRefs, unref, watch } from 'vue'
import {
	copy,
	copyToClipboard,
	getErrorMessage,
	getUniqueId,
	safeJSONParse,
	showErrorToast,
	waitUntil,
	watchToggle,
	wheneverChanges,
} from '../helpers'
import { tableLabel } from '../data_source/data_source'
import { confirmDialog } from '../helpers/confirm_dialog'
import { FIELDTYPES } from '../helpers/constants'
import useDocumentResource from '../helpers/resource'
import { stableStringify } from '../helpers/stable_stringify'
import { useResultExport } from '../helpers/result_export'
import { __ } from '../translation'
import session from '../session'
import { scheduleQueryExecution } from './execution_queue'
import {
	AdhocFilters,
	CodeArgs,
	ColumnDataType,
	ColumnOption,
	CustomOperationArgs,
	FilterGroupArgs,
	FilterRule,
	JoinArgs,
	Mutate,
	MutateArgs,
	Operation,
	OrderByArgs,
	PivotWiderArgs,
	QueryResultColumn,
	QueryResultRow,
	Rename,
	SelectArgs,
	Source,
	SourceArgs,
	SQLArgs,
	Summarize,
	SummarizeArgs,
	UnionArgs,
	aggregations,
} from '../types/query.types'
import { InsightsQueryv3, QueryVariable } from '../types/workbook.types'
import {
	cast,
	code,
	column,
	custom_operation,
	emptyResult,
	expression,
	filter_group,
	getDimensions,
	getFormattedRows,
	getMeasures,
	join,
	mutate,
	order_by,
	pivot_wider,
	remove,
	rename,
	select,
	source,
	sql,
	summarize,
	union,
} from './helpers'

const queries = new Map<string, Query>()

export default function useQuery(name: string) {
	const key = String(name)
	const existingQuery = queries.get(key)
	if (existingQuery) return existingQuery

	const query = makeQuery(name)
	queries.set(key, query)
	return query
}

// A query some surface already opened, without opening it: a lookup that only
// wants to read one must not cost a load.
export function openedQuery(name: string): Query | undefined {
	return queries.get(String(name))
}

// throwaway queries are never looked up by name, so keep them out of the shared
// cache, otherwise every chart refresh/drill-down leaks an entry for the session
export function makeAdhocQuery() {
	return makeQuery('new-query-' + getUniqueId())
}

export function makeQuery(name: string) {
	const query = getQueryResource(name)

	const activeOperationIdx = ref(-1)
	const showLastOperation = () => {
		activeOperationIdx.value = query.doc.operations.length - 1
	}
	query.onAfterLoad(showLastOperation)
	// a merge that leaves the steps alone leaves the reader on the step they opened
	query.onAfterMerge((before: InsightsQueryv3) => {
		if (before.operations !== query.doc.operations) showLastOperation()
	})

	const currentOperations = computed(() => {
		if (activeOperationIdx.value >= 0) {
			return query.doc.operations.slice(0, activeOperationIdx.value + 1)
		}
		return query.doc.operations.slice()
	})

	const measureColumns = computed(() => {
		const measureNames = new Set<string>()
		let seenSummarize = false
		for (const op of currentOperations.value) {
			if (op.type === 'summarize') {
				op.measures.forEach((m) => measureNames.add(m.measure_name))
				seenSummarize = true
			} else if (op.type === 'pivot_wider') {
				op.values.forEach((m) => measureNames.add(m.measure_name))
				seenSummarize = true
			} else if (seenSummarize && op.type === 'rename') {
				// Track renames that happen after a summarize/pivot_wider so that
				// a measure renamed to e.g. "total_revenue" is still detected.
				if (measureNames.has(op.column.column_name)) {
					measureNames.delete(op.column.column_name)
					measureNames.add(op.new_name)
				}
			}
		}
		return Array.from(measureNames)
	})

	const dataSource = computed(() => getDataSource(currentOperations.value))

	function getDataSource(operations: Operation[], _visited: Set<string> = new Set()): string {
		const sourceOp = operations.find((op) => op.type === 'source')
		if (!sourceOp) return ''
		if (sourceOp.table.type === 'table') {
			return sourceOp.table.data_source
		}
		if (sourceOp.table.type === 'query' && 'query_name' in sourceOp.table) {
			const queryName = sourceOp.table.query_name
			if (_visited.has(queryName)) return ''
			_visited.add(queryName)
			const sourceQuery = useQuery(queryName)
			return getDataSource(sourceQuery.currentOperations, _visited)
		}
		return ''
	}

	const activeEditIndex = ref(-1)
	const activeEditOperation = computed<Operation>(() => {
		if (activeEditIndex.value === -1) return {} as Operation
		return query.doc.operations[activeEditIndex.value]
	})

	const executionError = ref('')
	const result = ref(emptyResult())
	const executing = ref(false)
	const currentPage = ref(1)
	const pageSize = ref(100)
	const lastExecutionArgs = ref<{
		operations: Operation[]
		adhoc_filters?: AdhocFilters
		page?: number
		page_size?: number
	}>()
	let currentExecutionToken = 0

	const adhocFilters = ref<AdhocFilters>()
	// set by whoever owns the layout, so a screenful of queries runs in a sensible
	// order once they outnumber the free slots
	const executionPriority = ref<number>()

	function currentExecutionArgs() {
		return {
			operations: currentOperations.value,
			adhoc_filters: adhocFilters.value,
			page: currentPage.value,
			page_size: pageSize.value,
		}
	}

	// "make sure this query has a result" - for the reactive and mount-time
	// callers that re-ask on every render. execute() is "run it now", so it
	// must not be the one that answers them: a caller that reads the result and
	// re-asks when it is empty would loop for as long as the run keeps failing.
	async function ensureResult() {
		if (!query.islocal) {
			await waitUntil(() => query.isloaded)
		}
		if (lastExecutionArgs.value && isEqual(lastExecutionArgs.value, currentExecutionArgs())) {
			return
		}
		return execute()
	}

	async function execute(force: boolean = false, page_size?: number) {
		if (!query.islocal) {
			await waitUntil(() => query.isloaded)
		}

		executionError.value = ''

		if (page_size) {
			pageSize.value = page_size
			currentPage.value = 1
		}

		// recorded before the request, and above the empty-operations return,
		// because both paths replace `result`. A caller watching it would
		// otherwise re-ask before the write landed, or never see one at all.
		lastExecutionArgs.value = currentExecutionArgs()

		if (!query.doc.operations.length) {
			result.value = emptyResult()
			return
		}

		executing.value = true
		const token = ++currentExecutionToken
		// discard the result if a newer execution has superseded this one
		const isStale = () => token !== currentExecutionToken
		return scheduleQueryExecution(
			() =>
				query.call(
					'execute',
					{
						active_operation_idx: activeOperationIdx.value,
						adhoc_filters: adhocFilters.value,
						force: Boolean(force),
						page: currentPage.value,
						page_size: pageSize.value,
					},
					{ showError: false },
				),
			{ isStale, priority: executionPriority.value },
		)
			.then((response: any) => {
				if (isStale()) return
				if (!response) return

				result.value.executedSQL = response.sql
				// the row keeps a hidden column; only the listing drops it
				result.value.columns = response.columns.filter((c: QueryResultColumn) => !c.hidden)
				result.value.rows = response.rows
				Object.assign(session.site.currency_symbols, response.currency_symbols || {})
				result.value.formattedRows = getFormattedRows(result.value, query.doc.operations)

				const aggregationPrefixes = aggregations.map((a) => `${a}_`)
				const isAggregatedSql = Boolean(response.is_aggregated_sql)
				const isMeasureColumn = (column: QueryResultColumn) =>
					measureColumns.value.includes(column.name) ||
					aggregationPrefixes.some((prefix) => column.name.startsWith(prefix)) ||
					(isAggregatedSql && FIELDTYPES.NUMBER.includes(column.type))

				result.value.columnOptions = result.value.columns.map((column) => {
					return {
						label: column.name,
						value: column.name,
						description: column.type,
						query: query.doc.name,
						data_type: column.type,
						is_measure: isMeasureColumn(column),
					}
				})
				result.value.timeTaken = response.time_taken
				result.value.lastExecutedAt = new Date()
			})
			.catch((err) => {
				if (isStale()) return
				// a failed run used to clear the table and say nothing, so the
				// message has to survive the reset for the editor to show it
				executionError.value = getErrorMessage(err)
				result.value = emptyResult()
			})
			.finally(() => {
				if (isStale()) return
				executing.value = false
			})
	}

	function goToPage(page: number) {
		if (page < 1) return
		currentPage.value = page
		execute()
	}

	const fetchingCount = ref(false)
	async function fetchResultCount() {
		if (!query.islocal) {
			await waitUntil(() => query.isloaded)
		}

		if (!query.doc.operations.length) {
			result.value.totalRowCount = 0
			return
		}

		fetchingCount.value = true
		return (
			scheduleQueryExecution(() =>
				// Load Count is the reader's own click, and nothing else answers it
				query.call(
					'get_count',
					{
						active_operation_idx: activeOperationIdx.value,
						adhoc_filters: adhocFilters.value,
					},
					{ showError: false },
				),
			)
				.then((count: number) => {
					result.value.totalRowCount = count || 0
				})
				// An empty count is a real zero, so the endpoint throws when the
				// reader may not read the data. Without this, the previous run's
				// total stays on screen.
				.catch((err) => {
					showErrorToast(err, false)
					result.value.totalRowCount = 0
				})
				.finally(() => {
					fetchingCount.value = false
				})
		)
	}

	async function formatSQL(args: SQLArgs): Promise<string> {
		if (!args.raw_sql.trim()) return args.raw_sql || ''

		try {
			const formattedSQL = await query.call('format', { raw_sql: args.raw_sql.trim() })
			const sqlOp = getSQLOperation()
			if (sqlOp) {
				sqlOp.raw_sql = formattedSQL
			} else {
				console.warn('No SQL operation found for native query.')
			}
			return formattedSQL
		} catch (error) {
			console.error('Error formatting SQL:', error)
			return args.raw_sql
		}
	}

	function setActiveOperation(index: number) {
		activeOperationIdx.value = index
		activeEditIndex.value = -1
	}

	function setActiveEditIndex(index: number) {
		activeEditIndex.value = index
	}

	function removeOperation(index: number) {
		query.doc.operations.splice(index, 1)
		if (index > activeOperationIdx.value) return
		activeOperationIdx.value--
		activeOperationIdx.value = Math.max(activeOperationIdx.value, -1)
	}

	function setSource(args: SourceArgs) {
		const editingSource = activeEditOperation.value.type === 'source'

		const _setSource = () => {
			if (editingSource) {
				query.doc.operations[activeEditIndex.value] = source(args)
				setActiveEditIndex(-1)
			} else {
				query.doc.operations = [source(args)]
				activeOperationIdx.value = 0
			}

			if (query.doc.title?.match(/Query \d+/) && args.table.type == 'table') {
				query.doc.title = tableLabel(args.table)
			}

			if (args.table.type == 'query') {
				const sourceQuery = useQuery(args.table.query_name)
				query.doc.use_live_connection = unref(sourceQuery.doc.use_live_connection)
			}
		}
		if (!query.doc.operations.length || editingSource) {
			_setSource()
			return
		}
		confirmDialog({
			title: __('Change Source'),
			message: __('Changing the source will clear the current operations. Please confirm.'),
			onSuccess: _setSource,
		})
	}

	function addOperation(op: Operation) {
		query.doc.operations.splice(activeOperationIdx.value + 1, 0, op)
		activeOperationIdx.value++
	}

	function addJoin(args: JoinArgs) {
		const editingJoin = activeEditOperation.value.type === 'join'

		if (!editingJoin) {
			addOperation(join(args))
		} else {
			query.doc.operations[activeEditIndex.value] = join(args)
			setActiveEditIndex(-1)
		}
	}

	function addUnion(args: UnionArgs) {
		const editingUnion = activeEditOperation.value.type === 'union'

		if (!editingUnion) {
			addOperation(union(args))
		} else {
			query.doc.operations[activeEditIndex.value] = union(args)
			setActiveEditIndex(-1)
		}
	}

	function addFilterGroup(args: FilterGroupArgs) {
		const editingFilter =
			activeEditOperation.value.type === 'filter_group' ||
			activeEditOperation.value.type === 'filter'

		if (!editingFilter) {
			addOperation(filter_group(args))
		} else {
			query.doc.operations[activeEditIndex.value] = filter_group(args)
			setActiveEditIndex(-1)
		}
	}

	function addMutate(args: MutateArgs) {
		const editingMutate = activeEditOperation.value.type === 'mutate'

		if (!editingMutate) {
			addOperation(mutate(args))
		} else {
			query.doc.operations[activeEditIndex.value] = mutate(args)
			setActiveEditIndex(-1)
		}
	}

	function addSummarize(args: SummarizeArgs) {
		const editingSummarize = activeEditOperation.value.type === 'summarize'

		if (!editingSummarize) {
			addOperation(summarize(args))
		} else {
			query.doc.operations[activeEditIndex.value] = summarize(args)
			setActiveEditIndex(-1)
		}
	}

	function addOrderBy(args: OrderByArgs) {
		const existingOrderBy = currentOperations.value.find(
			(op) =>
				op.type === 'order_by' &&
				op.column.column_name === args.column.column_name &&
				op.direction === args.direction,
		)
		if (existingOrderBy) return

		const existingOrderByIndex = currentOperations.value.findIndex(
			(op) => op.type === 'order_by' && op.column.column_name === args.column.column_name,
		)
		if (existingOrderByIndex > -1) {
			query.doc.operations[existingOrderByIndex] = order_by(args)
		} else {
			addOperation(order_by(args))
		}
	}

	function removeOrderBy(column_name: string) {
		const index = query.doc.operations.findIndex(
			(op) => op.type === 'order_by' && op.column.column_name === column_name,
		)
		if (index > -1) {
			query.doc.operations.splice(index, 1)
		}
	}

	function addPivotWider(args: PivotWiderArgs) {
		const editingPivot = activeEditOperation.value.type === 'pivot_wider'

		if (!editingPivot) {
			addOperation(pivot_wider(args))
		} else {
			query.doc.operations[activeEditIndex.value] = pivot_wider(args)
			setActiveEditIndex(-1)
		}
	}

	function selectColumns(args: SelectArgs) {
		const editingSelect = activeEditOperation.value.type === 'select'

		if (!editingSelect) {
			addOperation(select(args))
		} else {
			query.doc.operations[activeEditIndex.value] = select(args)
			setActiveEditIndex(-1)
		}
	}

	function renameColumn(oldName: string, newName: string) {
		// Check if there's a mutate operation with the old name
		const existingMutateIdx = currentOperations.value.findIndex(
			(op) => op.type === 'mutate' && op.new_name === oldName,
		)

		if (existingMutateIdx !== -1) {
			// Update the new_name property of the existing mutate operation
			const mutateOp = query.doc.operations[existingMutateIdx] as Mutate
			query.doc.operations[existingMutateIdx] = {
				...mutateOp,
				new_name: newName,
			}
			return
		}

		const existingRenameIdx = currentOperations.value.findIndex(
			(op) => op.type === 'rename' && op.new_name === oldName,
		)

		if (existingRenameIdx === -1) {
			// No existing rename, add new one
			addOperation(
				rename({
					column: column(oldName),
					new_name: newName,
				}),
			)
			return
		}

		const existingRename = currentOperations.value[existingRenameIdx] as Rename
		const originalColumnName = existingRename.column.column_name

		// If renaming back to original name, remove the rename operation
		if (originalColumnName === newName) {
			removeOperation(existingRenameIdx)
			return
		}

		// Update existing rename operation
		query.doc.operations.splice(existingRenameIdx, 1)
		addOperation(
			rename({
				column: column(originalColumnName),
				new_name: newName,
			}),
		)
	}

	function removeColumn(column_names: string | string[]) {
		if (!Array.isArray(column_names)) {
			column_names = [column_names]
		}

		// if last operation is remove operation, append to it
		const lastOperation = query.doc.operations[activeOperationIdx.value]
		if (lastOperation?.type === 'remove') {
			query.doc.operations[activeOperationIdx.value] = remove({
				column_names: [...lastOperation.column_names, ...column_names],
			})
		} else {
			addOperation(remove({ column_names }))
		}
	}

	function changeColumnType(column_name: string, newType: ColumnDataType) {
		// Check if there's a mutate operation with the old name
		const existingMutateIdx = currentOperations.value.findIndex(
			(op) => op.type === 'mutate' && op.new_name === column_name,
		)

		if (existingMutateIdx !== -1) {
			// Update the new_name property of the existing mutate operation
			const mutateOp = query.doc.operations[existingMutateIdx] as Mutate
			query.doc.operations[existingMutateIdx] = {
				...mutateOp,
				data_type: newType,
			}
			return
		}

		addOperation(
			cast({
				column: column(column_name),
				data_type: newType,
			}),
		)
	}

	function addCustomOperation(args: CustomOperationArgs) {
		const editingCustomOperation = activeEditOperation.value.type === 'custom_operation'

		if (!editingCustomOperation) {
			addOperation(custom_operation(args))
		} else {
			query.doc.operations[activeEditIndex.value] = custom_operation(args)
			setActiveEditIndex(-1)
		}
	}

	function setOperations(newOperations: Operation[]) {
		query.doc.operations = newOperations
		activeOperationIdx.value = newOperations.length - 1
	}

	const { downloading, exportResults, cancelDownload } = useResultExport(
		(format) =>
			call('insights.api.run_doc_method', {
				method: 'download_results',
				docs: {
					...(query.doc || {}),
					__islocal: query.islocal,
				},
				args: {
					format,
					active_operation_idx: activeOperationIdx.value,
					adhoc_filters: adhocFilters.value,
				},
			}).then((payload: any) => payload?.message),
		() => query.doc.title,
	)

	// `adhoc_filters` is an argument so a caller listing the values of a filter it
	// is editing can leave that filter out, which is the only way picking a second
	// value stays possible.
	function getDistinctColumnValues(
		column: string,
		search_term: string = '',
		limit: number = 20,
		adhoc_filters: AdhocFilters | undefined = adhocFilters.value,
	) {
		let _activeOperationIdx = activeOperationIdx.value
		if (activeEditIndex.value > -1) {
			_activeOperationIdx = activeEditIndex.value - 1
		}

		return query.call('get_distinct_column_values', {
			active_operation_idx: _activeOperationIdx,
			adhoc_filters,
			column_name: column,
			search_term,
			limit,
		})
	}

	/** The smallest and largest a numeric column goes, for a filter's presets. */
	function getColumnRange(
		column: string,
		adhoc_filters: AdhocFilters | undefined = adhocFilters.value,
	) {
		let _activeOperationIdx = activeOperationIdx.value
		if (activeEditIndex.value > -1) {
			_activeOperationIdx = activeEditIndex.value - 1
		}

		return query.call('get_column_range', {
			active_operation_idx: _activeOperationIdx,
			adhoc_filters,
			column_name: column,
		})
	}

	function getColumnsForSelection(): Promise<ColumnOption[]> {
		let _activeOperationIdx = activeOperationIdx.value
		if (activeEditIndex.value > -1) {
			_activeOperationIdx = activeEditIndex.value - 1
		}

		return query
			.call('get_columns_for_selection', {
				active_operation_idx: _activeOperationIdx,
			})
			.then((columns: QueryResultColumn[]) => {
				return columns.map((column) => ({
					label: column.name,
					value: column.name,
					description: column.type,
					query: query.doc.name,
					data_type: column.type,
				}))
			})
	}

	const dimensions = computed(() => getDimensions(result.value.columns))
	const measures = computed(() => getMeasures(result.value.columns))

	function getDimension(column_name: string) {
		return dimensions.value.find((d) => d.column_name === column_name)
	}
	function getMeasure(column_name: string) {
		return measures.value.find((m) => m.measure_name === column_name)
	}

	function getSQLOperation() {
		if (!query.doc.is_native_query) return ''
		return query.doc.operations.find((op) => op.type === 'sql')
	}

	function setSQL(args: SQLArgs, force: boolean = false) {
		query.doc.operations = []
		if (args.raw_sql.trim().length) {
			query.doc.operations.push(sql(args))
			activeOperationIdx.value = 0
			execute(force)
		} else {
			activeOperationIdx.value = -1
		}
	}

	function getCodeOperation() {
		return query.doc.operations.find((op) => op.type === 'code')
	}

	function setCode(args: CodeArgs) {
		query.doc.operations = []
		if (args.code.trim().length) {
			query.doc.operations.push(code(args))
			activeOperationIdx.value = 0
		} else {
			activeOperationIdx.value = -1
		}
	}

	// the editor writes the script after a pause in typing, so a run takes the
	// script as the editor holds it, not as it was last written
	function runCode(args: CodeArgs, force: boolean = false) {
		setCode(args)
		return execute(force)
	}

	function updateVariables(variables: QueryVariable[]) {
		if (!query.doc.is_script_query) return Promise.resolve()

		query.doc.variables = variables
		return query
			.save()
			.then(() => {
				toast.success(__('Variables Updated'), {
					description: __('Script variables have been saved securely.'),
				})
			})
			.catch((error) => {
				toast.error(__('Failed to Update Variables'), {
					description: error.message || __('An error occurred while saving variables.'),
				})
				throw error
			})
	}

	function copyQuery() {
		query.call('export').then((data) => {
			copyToClipboard(JSON.stringify(data, null, 2))
		})
	}

	// Only the steps, as text with sorted keys, so a save's reply with the same
	// steps adds no entry, and neither does looking at an earlier step. An undo or
	// redo shows the whole pipeline.
	const history = useDebouncedRefHistory(
		computed({
			get: () => stableStringify(query.doc.operations),
			set(value: string) {
				query.doc.operations = JSON.parse(value)
				activeOperationIdx.value = query.doc.operations.length - 1
			},
		}),
		{
			capacity: 100,
			debounce: 500,
		},
	)
	// The history starts before the document loads, and undoing to that start
	// would empty the pipeline
	const restartHistory = () => {
		history.commit()
		history.clear()
	}
	query.onAfterLoad(restartHistory)
	// an undo past someone else's steps would take them out
	query.onAfterMerge((before: InsightsQueryv3) => {
		if (before.operations !== query.doc.operations) restartHistory()
	})

	const importingTables = ref(false)
	async function refreshStoredTables() {
		importingTables.value = true
		try {
			const response = await query.call('refresh_stored_tables')
			toast.success(__('Import Started'), {
				description: response?.message || __('Importing tables to data store'),
			})
		} catch (error: any) {
			toast.error(__('Import Failed'), {
				description: error?.message || __('Failed to import tables to data store'),
			})
		} finally {
			importingTables.value = false
		}
	}

	// The result no longer answers the pipeline it was run for. Only an editor
	// that does not auto-execute can be in this state, and it is the same
	// comparison `ensureResult` makes.
	//
	// It reads the operations, so it sees an edit only once the editor has
	// written one. The script editor writes on a debounce and needs nothing
	// more. The native editor writes only on Run — `setSQL` writes and executes
	// in one step — so it adds the editor text to this in its own `stale`.
	const isStale = computed(
		() =>
			Boolean(lastExecutionArgs.value) &&
			!isEqual(lastExecutionArgs.value, currentExecutionArgs()),
	)

	const autoExecute = ref(false)
	watchToggle(currentOperations, () => autoExecute.value && ensureResult(), {
		immediate: true,
		deep: true,
		toggleCondition: () => autoExecute.value,
	})

	// The count belongs to the query and not to the page: a page turn runs the
	// same query again and the total it was fetched for still holds. What retires
	// it is anything the count was fetched under — the pipeline, and the adhoc
	// filters beside it. Both are replaced whole, so a
	// shallow watch sees every change.
	watch([currentOperations, adhocFilters], () => {
		currentPage.value = 1
		result.value.totalRowCount = 0
	})

	return reactive({
		...toRefs(query),

		// a saved query has a document to wait for, a throwaway one never does —
		// either way this is when there is something to render a table from
		ready: computed(() => query.isloaded || query.islocal),

		activeOperationIdx,
		activeEditIndex,
		dataSource,
		currentOperations,
		activeEditOperation,
		adhocFilters,
		executionPriority,

		autoExecute,
		executing,
		isStale,
		fetchingCount,
		executionError,
		result,

		currentPage,
		pageSize,
		goToPage,

		execute,
		ensureResult,
		fetchResultCount,
		refreshStoredTables,
		importingTables,

		setOperations,
		setActiveOperation,
		setActiveEditIndex,
		removeOperation,
		setSource,
		addJoin,
		addUnion,
		addFilterGroup,
		addMutate,
		addSummarize,
		addOrderBy,
		removeOrderBy,
		addPivotWider,
		selectColumns,
		renameColumn,
		removeColumn,
		changeColumnType,
		addCustomOperation,

		getDistinctColumnValues,
		getColumnRange,
		getColumnsForSelection,
		exportResults,
		downloading,
		cancelDownload,
		getSQLOperation,
		setSQL,
		formatSQL,

		getCodeOperation,
		setCode,
		runCode,
		updateVariables,

		dimensions,
		measures,
		getDimension,
		getMeasure,

		copy: copyQuery,

		history,
		// Not while an operation is open for editing: undo walks the whole pipeline
		// and the open editor holds one of its operations. The idle value is `-1`, which is
		// truthy, so `!activeEditIndex` read every idle query as mid-edit.
		canUndo() {
			return activeEditIndex.value === -1 && !executing.value
		},
		canRedo() {
			return activeEditIndex.value === -1 && !executing.value
		},
	})
}

export type Query = ReturnType<typeof makeQuery>

const INITIAL_DOC: InsightsQueryv3 = {
	doctype: 'Insights Query v3',
	name: '',
	owner: '',
	title: '',
	workbook: '',
	operations: [],
	read_only: false,
	sort_order: 0,
}

function getQueryResource(name: string) {
	const doctype = 'Insights Query v3'
	const query = useDocumentResource<InsightsQueryv3>(doctype, name, {
		initialDoc: { ...INITIAL_DOC, name },
		enableAutoSave: true,
		disableLocalStorage: true,
		transform: transformQueryDoc,
	})
	wheneverChanges(
		() => query.doc.read_only,
		() => {
			if (query.doc.read_only) {
				query.autoSave = false
			}
		},
	)
	return query
}

function transformQueryDoc(doc: any) {
	doc.operations = safeJSONParse(doc.operations) || []
	if (
		doc.is_native_query === undefined &&
		doc.is_script_query === undefined &&
		doc.is_builder_query === undefined
	) {
		doc.is_builder_query = true
	}
	return doc
}

export function newQuery() {
	return getQueryResource('new-query-' + getUniqueId())
}
