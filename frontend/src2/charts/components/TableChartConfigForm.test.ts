import { describe, expect, it, vi } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import TableChartConfigForm from './TableChartConfigForm.vue'

// The pickers are not under test, only the switches below them
vi.mock('../../components/DraggableList.vue', () => ({ default: { render: () => null } }))
vi.mock('./NumberFormatSection.vue', () => ({ default: { render: () => null } }))

async function form(measures: string[], enable_color_scale: boolean) {
	const app = createSSRApp({
		render: () =>
			h(TableChartConfigForm, {
				dimensions: [],
				columnOptions: [],
				modelValue: {
					rows: [],
					columns: [],
					values: measures.map((measure_name) => ({ measure_name })),
					enable_color_scale,
				} as any,
			}),
	})
	app.config.globalProperties.__ = (text: string) => text
	// Registered globally by the app
	app.component('Toggle', {
		props: ['label'],
		render() {
			return h('span', (this as any).label)
		},
	})
	app.config.warnHandler = () => {}
	return renderToString(app)
}

describe('the color scale switch of a table chart', () => {
	// @feature charts.table-color-scale
	it('stays while the color scale is on, however many values there are', async () => {
		expect(await form(['Revenue'], false)).toContain('Color scale')
		expect(await form(['Revenue', 'Profit'], false)).not.toContain('Color scale')
		expect(await form(['Revenue', 'Profit'], true)).toContain('Color scale')
	})
})
