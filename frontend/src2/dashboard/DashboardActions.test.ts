import { Button, Dropdown } from 'frappe-ui'
import { describe, expect, it, vi } from 'vitest'
import { createSSRApp, h, reactive } from 'vue'
import { renderToString } from 'vue/server-renderer'

vi.mock('../router', () => ({ default: { push() {}, resolve: () => ({ href: '/' }) } }))
// the module reads it from the window
vi.mock('../app_path', () => ({ APP_PATH: '/insights' }))

import DashboardActions from './DashboardActions.vue'
import DashboardBody from './DashboardBody.vue'

describe('the actions of a dashboard', () => {
	// @feature dashboard.actions-menu
	it('names the menu button, which shows only an icon', async () => {
		const actions = ['Edit', 'Copy'].map((label) => ({ label, icon: 'lucide-x', onClick() {} }))
		const app = createSSRApp({ render: () => h(DashboardActions, { actions } as any) })
		app.component('Button', Button).component('Dropdown', Dropdown)

		const buttons = (await renderToString(app)).match(/<button[^>]*>/g) ?? []
		expect(buttons.length).toBe(3)
		expect(buttons[2]).toContain('aria-label="More"')
	})
})

/** The actions a dashboard offers. A server render sets no template ref, so they are caught as exposed. */
async function actionsOf(dashboard: Record<string, any>) {
	const { setup } = DashboardBody as any
	let exposed: any
	const body = {
		...(DashboardBody as any),
		setup: (props: any, context: any) =>
			setup(props, { ...context, expose: (bindings: any) => (exposed = bindings) }),
	}
	const app = createSSRApp({
		render: () => h(body, { dashboard: reactive(dashboard), grid: 'div', cell: 'div' }),
	})
	app.component('Button', { render: () => null })
	app.config.warnHandler = () => {}
	await renderToString(app)
	return exposed.actions.value
}

/** The header's buttons and menu, with `changedFilters` filters to reset. */
async function header(changedFilters: number, builder?: Record<string, any>) {
	const actions = await actionsOf({ title: 'Sales', items: [], changedFilters, builder })
	const buttons: string[] = []
	const menu: string[] = []
	const app = createSSRApp({ render: () => h(DashboardActions, { actions }) })
	app.component('Button', {
		props: ['label', 'icon'],
		setup: (props: any) => () => {
			// a phone's copy of a button has an `icon`
			if (props.label && !props.icon) buttons.push(props.label)
			return null
		},
	})
	app.component('Dropdown', {
		props: ['options'],
		setup: (props: any) => () => {
			menu.push(...props.options.map((option: any) => option.label))
			return null
		},
	})
	await renderToString(app)
	return { buttons, menu }
}

describe('the dashboard header', () => {
	// @feature dashboard.reset-filters
	it('shows Reset filters with its count beside Refresh, and only when there is something to reset', async () => {
		expect(await header(0)).toEqual({ buttons: ['Refresh'], menu: ['Export as PNG'] })
		expect(await header(3)).toEqual({
			buttons: ['Reset filters (3)', 'Refresh'],
			menu: ['Export as PNG'],
		})
	})

	// @feature dashboard.reset-filters
	it('offers no reset while the owner rearranges the grid', async () => {
		expect((await header(3, { editing: true, menuOptions: [] })).buttons).toEqual([])
	})
})
