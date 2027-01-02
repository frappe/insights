<template>
	<Dialog v-model:open="show" :title="title">
		<template #default>
			<p class="text-p-base text-ink-gray-6" v-if="message">
				{{ message }}
			</p>
			<div class="space-y-4">
				<FormControl
					v-for="field in fields"
					v-bind="field"
					v-model="values[field.fieldname]"
					:key="field.fieldname"
				/>
			</div>
			<ErrorMessage class="mt-2" :message="error" />
		</template>
		<template #actions>
			<div class="flex items-center justify-end space-x-2">
				<Button v-if="secondaryAction" @click="onSecondaryAction">
					{{ secondaryAction.label }}
				</Button>
				<Button v-else @click="show = false">Cancel</Button>
				<Button
					variant="solid"
					:theme="props.theme"
					@click="onConfirm"
					:loading="isLoading"
				>
					{{ primaryActionLabel || __('Confirm') }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>
<script setup lang="ts">
import { Button, Dialog, ErrorMessage, FormControl } from 'frappe-ui'
import { ref, watch } from 'vue'
import { runConfirm } from '../helpers/run_confirm'

// `<script setup>`, so each component is imported: a desk island registers no
// global components, and Duplicate's confirm shows there too
const props = defineProps<{
	title?: string
	message?: string
	theme?: 'gray' | 'blue' | 'green' | 'red'
	fields?: any[]
	onSuccess: (context: { hide: () => void; values: Record<string, any> }) => any
	primaryActionLabel?: string
	secondaryAction?: { label: string; onClick: () => void }
	onClose?: () => void
}>()

const show = ref(true)
const error = ref<any>(null)
const isLoading = ref(false)
const values = ref<Record<string, any>>({})

function hide() {
	show.value = false
}

watch(show, (open) => !open && props.onClose?.())

function onSecondaryAction() {
	props.secondaryAction?.onClick()
	hide()
}

function onConfirm() {
	return runConfirm(() => props.onSuccess({ hide, values: values.value }), {
		hide,
		setLoading: (loading) => (isLoading.value = loading),
		setError: (err) => (error.value = err),
	})
}
</script>
