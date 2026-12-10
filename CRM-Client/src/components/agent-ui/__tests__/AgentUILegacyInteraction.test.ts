import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { InteractionBlockSchema } from '@/schemas/agent-contracts'

import AgentUIInteractionBlock from '../AgentUIInteractionBlock.vue'

// 历史消息快照：服务端早已下线的业务动作、旧的单选处置卡。只能只读回放，不能留白，也不能再提交。
describe('旧快照交互回放', () => {
  it.each(['SUBMITTED', 'READ_ONLY', 'EXPIRED'] as const)('已下线业务动作的 %s 交互收敛为只读摘要条', (state) => {
    const block = InteractionBlockSchema.parse({
      id: 'legacy_choice', type: 'interaction', interaction_id: 'legacy_choice',
      interaction_type: 'form', business_action: 'record_visit_v0', state,
      prompt: '补充拜访纪要', submit_action_id: null,
      fields: [{ key: 'note', label: '纪要', field_type: 'textarea', required: true, default_value: '已拜访', min_length: 1, max_length: 200, options: [] }],
    })
    const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

    const summary = wrapper.get('section.agent-ui-interaction')
    expect(summary.text()).toContain('补充拜访纪要')
    expect(summary.attributes('data-state')).toBe(state === 'READ_ONLY' ? 'readonly' : undefined)
    expect(wrapper.find('form').exists()).toBe(false)
    expect(wrapper.find('textarea').exists()).toBe(false)
    expect(wrapper.find('button').exists()).toBe(false)
  })

  it('旧版单选跟进处置卡按处置视图回放，不出现勾选或提交', async () => {
    const block = InteractionBlockSchema.parse({
      id: 'legacy_disposition', type: 'interaction', interaction_id: 'legacy_disposition',
      interaction_type: 'choice', business_action: 'settle_follow_up_disposition',
      presentation: 'OPEN_FOLLOW_UP_DISPOSITION', state: 'SUBMITTED',
      prompt: '上次跟进任务', submit_action_id: null,
      selection_mode: 'single', min_selections: 1, max_selections: 1,
      options: [{ value: 'done', label: '已完成' }, { value: 'hold', label: '保持未完成' }],
      submitted_values: { choice: 'done' },
      disposition_items: [{ item_id: 'task_1', title: '回访报价', state: 'complete', result_title: '已完成' }],
    })
    const wrapper = mount(AgentUIInteractionBlock, { props: { block } })

    expect(wrapper.text()).toContain('回访报价')
    expect(wrapper.text()).toContain('已完成')
    expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
    expect(wrapper.findAll('button').some(button => button.text() === '提交')).toBe(false)
    expect(wrapper.emitted('submit')).toBeUndefined()
  })
})
