import { AxiosHeaders, type InternalAxiosRequestConfig } from 'axios'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { z } from 'zod'

vi.mock('@/stores/user', () => ({
  useUserStore: (): { token: string; logout: () => void } => ({
    token: 'test-token',
    logout: vi.fn(),
  }),
}))

import request from '@/utils/request'

describe('request.getBlob', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('preserves Content-Disposition from AxiosHeaders and returns a Blob', async () => {
    const payload = new Blob(['docx-bytes'], { type: 'application/octet-stream' })
    const headerValue =
      "attachment; filename=\"License-_20261229.docx\"; filename*=UTF-8''%E7%A7%81%E6%9C%89%E5%8C%96%E9%83%A8%E7%BD%B2License-%E6%98%9F%E4%BA%91_20261229.docx"

    const result = await request.getBlob('/v1/license-applications/1/export', {
      adapter: async (config: InternalAxiosRequestConfig) => ({
        data: payload,
        status: 200,
        statusText: 'OK',
        headers: new AxiosHeaders({ 'Content-Disposition': headerValue }),
        config,
      }),
    })

    expect(result.blob).toBe(payload)
    expect(result.contentDisposition).toBe(headerValue)
  })

  it('reads Content-Disposition case-insensitively from plain header objects and keeps request.get unwrapping data', async () => {
    const blobResult = await request.getBlob('/v1/license-applications/2/export', {
      adapter: async (config: InternalAxiosRequestConfig) => ({
        data: new ArrayBuffer(4),
        status: 200,
        statusText: 'OK',
        headers: { 'Content-Disposition': "attachment; filename*=UTF-8''test.docx" },
        config,
      }),
    })

    expect(blobResult.blob).toBeInstanceOf(Blob)
    expect(blobResult.contentDisposition).toBe("attachment; filename*=UTF-8''test.docx")

    const HealthSchema = z.object({ ok: z.boolean() })
    const jsonResult = HealthSchema.parse(
      await request.get('/v1/health', {
        adapter: async (config: InternalAxiosRequestConfig) => ({
          data: { ok: true },
          status: 200,
          statusText: 'OK',
          headers: {},
          config,
        }),
      }),
    )

    expect(jsonResult).toEqual({ ok: true })
  })
})
