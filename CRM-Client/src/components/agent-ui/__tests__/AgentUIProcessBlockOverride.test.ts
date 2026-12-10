import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import AgentUIProcessBlock from '../AgentUIProcessBlock.vue'
import type { ProcessBlock } from '../agentUIProcess'

const running: ProcessBlock = {
  id: 'live-process',
  type: 'process',
  title: '执行过程',
  items: [{ key: 'understand', title: '理解业务操作', status: 'RUNNING' }],
}

const finished: ProcessBlock = {
  ...running,
  items: [
    { key: 'understand', title: '理解业务操作', status: 'COMPLETED' },
    { key: 'draft', title: '生成确认卡', status: 'COMPLETED' },
  ],
}

describe('AgentUIProcessBlock 手动展开/收起在本轮内优先', () => {
  it('运行中手动收起后，步骤推进与运行结束都不把它重新展开', async () => {
    const wrapper = mount(AgentUIProcessBlock, { props: { block: running, running: true, episodeKey: 'turn-1' } })
    const trigger = wrapper.get('button')
    expect(trigger.attributes('aria-expanded')).toBe('true')

    await trigger.trigger('click')
    expect(trigger.attributes('aria-expanded')).toBe('false')

    await wrapper.setProps({ block: { ...running, items: [...running.items, { key: 'draft', title: '生成确认卡', status: 'RUNNING' }] } })
    await wrapper.setProps({ summary: '正在生成确认卡' })
    expect(trigger.attributes('aria-expanded')).toBe('false')

    await wrapper.setProps({ block: finished, running: false, defaultOpen: true })
    expect(trigger.attributes('aria-expanded')).toBe('false')
  })

  it('完成后手动展开，重渲染保持展开；新一轮重置为自动', async () => {
    const wrapper = mount(AgentUIProcessBlock, { props: { block: finished, running: false, episodeKey: 'turn-1' } })
    const trigger = wrapper.get('button')
    expect(trigger.attributes('aria-expanded')).toBe('false')

    await trigger.trigger('click')
    await wrapper.setProps({ block: { ...finished }, summary: '已生成确认卡', status: 'updated' })
    expect(trigger.attributes('aria-expanded')).toBe('true')

    await wrapper.setProps({ episodeKey: 'turn-2' })
    expect(trigger.attributes('aria-expanded')).toBe('false')

    await wrapper.setProps({ block: running, running: true })
    expect(trigger.attributes('aria-expanded')).toBe('true')
  })
})
