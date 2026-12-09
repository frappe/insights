import { computed, onMounted, onUnmounted, shallowReactive } from 'vue'

// A desk page can hold more than one dashboard island, and they share one list
// of dialogs. The first one mounted shows the dialogs and toasts, so a confirm
// opens once. When it leaves, the next one takes over.
const islands = shallowReactive<symbol[]>([])

export function useDialogHost() {
	const island = Symbol('island')
	onMounted(() => islands.push(island))
	onUnmounted(() => islands.splice(islands.indexOf(island), 1))
	return computed(() => islands[0] === island)
}
