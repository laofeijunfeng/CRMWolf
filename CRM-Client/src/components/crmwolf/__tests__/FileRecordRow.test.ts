import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import FileRecordRow from '../FileRecordRow.vue'
import type { FileAttachmentItem } from '@/types/fileAttachment'

let wrapper: VueWrapper | null = null

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
})

const file = (overrides: Partial<FileAttachmentItem> = {}): FileAttachmentItem => ({
  id: 'f-1',
  name: '年度合同.pdf',
  extension: 'pdf',
  status: 'done',
  url: 'blob:contract',
  ...overrides,
})

const mountRow = (props: Record<string, unknown>): VueWrapper => mount(FileRecordRow, { props: { file: file(), ...props } })
const labels = (row: VueWrapper): (string | undefined)[] => row.findAll('button').map((button) => button.attributes('aria-label') ?? button.text())

describe('FileRecordRow', () => {
  it('预览和下载一直显示，并把这份文件交出去', async () => {
    wrapper = mountRow({})
    expect(labels(wrapper)).toEqual(['预览年度合同.pdf', '下载年度合同.pdf'])

    await wrapper.get('[aria-label="预览年度合同.pdf"]').trigger('click')
    await wrapper.get('[aria-label="下载年度合同.pdf"]').trigger('click')
    expect(wrapper.emitted('preview')).toEqual([[file()]])
    expect(wrapper.emitted('download')).toEqual([[file()]])
  })

  it('不能在线看的格式、以及取不到内容的文件，只留下载', () => {
    wrapper = mountRow({ file: file({ name: '发票.ofd', extension: 'ofd' }) })
    expect(labels(wrapper)).toEqual(['下载发票.ofd'])
    wrapper.unmount()

    wrapper = mountRow({ file: file({ url: '' }) })
    expect(labels(wrapper)).toEqual(['下载年度合同.pdf'])
  })

  it('内容还在取时预览先占位不可点；点了才取的文件直接能点', () => {
    wrapper = mountRow({ file: file({ url: '', status: 'processing' }) })
    expect(wrapper.get('[aria-label="预览年度合同.pdf"]').attributes('disabled')).toBeDefined()
    wrapper.unmount()

    wrapper = mountRow({ file: file({ url: '' }), onDemand: true })
    expect(wrapper.get('[aria-label="预览年度合同.pdf"]').attributes('disabled')).toBeUndefined()
  })

  it('预览取不到时说明还在，另写一句失败提示，仍可下载', () => {
    wrapper = mountRow({
      file: file({ url: '', status: 'error', description: '当前有效发票', descriptionTone: 'success', errorMessage: '预览加载失败，仍可下载文件' }),
    })
    expect(labels(wrapper)).toEqual(['下载年度合同.pdf'])
    expect(wrapper.text()).toContain('当前有效发票')
    expect(wrapper.text()).toContain('预览加载失败，仍可下载文件')
  })

  it('已作废的文件不能预览也不能下载，说明写在第二行', () => {
    wrapper = mountRow({ file: file({ description: '原蓝字发票已红冲，不能下载' }), blocked: true })
    expect(labels(wrapper)).toEqual(['不能下载'])
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('原蓝字发票已红冲，不能下载')
  })
})
