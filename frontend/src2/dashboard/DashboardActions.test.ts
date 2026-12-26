import { Button, Dropdown } from 'frappe-ui'
import { describe, expect, it, vi } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'

// the module reads it from the window
vi.mock('../app_path', () => ({ APP_PATH: '/insights' }))

import DashboardActions from './DashboardActions.vue'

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
