import request, { type RequestConfig } from '@/utils/request'
import {
  ChartTemplateItemResponseSchema,
  ChartTemplateListResponseSchema,
  DashboardAIGenerateResponseSchema,
  DashboardDetailResponseSchema,
  DashboardDrilldownResponseSchema,
  DashboardListResponseSchema,
  DashboardMetadataResponseSchema,
  DashboardPinOrderResponseSchema,
  DashboardQueryResponseSchema,
  DashboardRefreshCheckResponseSchema,
  DashboardSharesResponseSchema,
  DashboardWidgetResponseSchema,
  VoidResponseSchema,
  type ChartTemplateItemResponse,
  type ChartTemplateListResponse,
  type DashboardAIGenerateResponse,
  type DashboardChartType,
  type DashboardDetailResponse,
  type DashboardDrilldownResponse,
  type DashboardGlobalFilters,
  type DashboardListResponse,
  type DashboardMetadataResponse,
  type DashboardPinOrderResponse,
  type DashboardQueryResponse,
  type DashboardRefreshCheckResponse,
  type DashboardShareAccessLevel,
  type DashboardSharesResponse,
  type DashboardTeamAccessLevel,
  type DashboardWidgetConfig,
  type DashboardWidgetKind,
  type DashboardWidgetResponse,
} from '@/schemas/dashboard'

export interface DashboardCreatePayload {
  name: string
  description?: string | null
  source_dashboard_id?: string | null
  source_preset_key?: string | null
  default_filters?: DashboardGlobalFilters | null
  pin?: boolean
}

export interface DashboardUpdatePayload {
  name?: string | null
  description?: string | null
  default_filters?: DashboardGlobalFilters | null
}

export interface DashboardSharesUpdatePayload {
  team_access?: DashboardTeamAccessLevel | null
  members?: { user_id: number; access_level: DashboardShareAccessLevel }[] | null
}

export interface DashboardWidgetCreatePayload {
  title: string
  widget_kind?: DashboardWidgetKind | null
  chart_type?: DashboardChartType | null
  config: DashboardWidgetConfig
  row_index?: number | null
  col_order?: number | null
  col_span?: number | null
  height_px?: number | null
  source_template_key?: string | null
}

export interface DashboardWidgetUpdatePayload {
  title?: string | null
  widget_kind?: DashboardWidgetKind | null
  chart_type?: DashboardChartType | null
  config?: DashboardWidgetConfig | null
  col_span?: number | null
  height_px?: number | null
}

export interface DashboardWidgetCopyPayload {
  target_dashboard_id?: string | null
  title?: string | null
}

export interface DashboardLayoutItemPayload {
  public_id: string
  row_index: number
  col_order: number
  col_span: number
}

export interface DashboardLayoutUpdatePayload {
  version?: number | null
  items: DashboardLayoutItemPayload[]
}

export interface DashboardQueryPayload {
  config: DashboardWidgetConfig
  global_filters?: DashboardGlobalFilters
  dashboard_id?: string | null
  widget_id?: string | null
}

export interface DashboardDrilldownPayload {
  config: DashboardWidgetConfig
  global_filters?: DashboardGlobalFilters
  bucket_key?: string | null
  bucket_label?: string | null
  series_key?: string | null
  series_label?: string | null
  skip?: number
  limit?: number
}

export interface ChartTemplateCreatePayload {
  name: string
  description?: string | null
  category?: string
  share_to_team?: boolean
  config: DashboardWidgetConfig
}

export interface DashboardAIGeneratePayload {
  prompt: string
  dashboard_id?: string | null
}

export const dashboardApi = {
  async getMetadata(config?: RequestConfig): Promise<DashboardMetadataResponse> {
    return DashboardMetadataResponseSchema.parse(await request.get('/v1/dashboards/metadata', config))
  },

  async listDashboards(config?: RequestConfig): Promise<DashboardListResponse> {
    return DashboardListResponseSchema.parse(await request.get('/v1/dashboards', config))
  },

  async getDashboard(publicId: string, config?: RequestConfig): Promise<DashboardDetailResponse> {
    return DashboardDetailResponseSchema.parse(
      await request.get(`/v1/dashboards/${encodeURIComponent(publicId)}`, config),
    )
  },

  async createDashboard(payload: DashboardCreatePayload): Promise<DashboardDetailResponse> {
    return DashboardDetailResponseSchema.parse(await request.post('/v1/dashboards', payload))
  },

  async updateDashboard(publicId: string, payload: DashboardUpdatePayload): Promise<DashboardDetailResponse> {
    return DashboardDetailResponseSchema.parse(
      await request.patch(`/v1/dashboards/${encodeURIComponent(publicId)}`, payload),
    )
  },

  async deleteDashboard(publicId: string): Promise<void> {
    VoidResponseSchema.parse(await request.delete(`/v1/dashboards/${encodeURIComponent(publicId)}`))
  },

  async pinDashboard(publicId: string): Promise<void> {
    VoidResponseSchema.parse(await request.put(`/v1/dashboards/${encodeURIComponent(publicId)}/pin`))
  },

  async unpinDashboard(publicId: string): Promise<void> {
    VoidResponseSchema.parse(await request.delete(`/v1/dashboards/${encodeURIComponent(publicId)}/pin`))
  },

  async reorderPins(dashboardIds: string[]): Promise<DashboardPinOrderResponse> {
    return DashboardPinOrderResponseSchema.parse(
      await request.put('/v1/dashboards/pins/order', { dashboard_ids: dashboardIds }),
    )
  },

  async getShares(publicId: string): Promise<DashboardSharesResponse> {
    return DashboardSharesResponseSchema.parse(
      await request.get(`/v1/dashboards/${encodeURIComponent(publicId)}/shares`),
    )
  },

  async updateShares(publicId: string, payload: DashboardSharesUpdatePayload): Promise<DashboardSharesResponse> {
    return DashboardSharesResponseSchema.parse(
      await request.put(`/v1/dashboards/${encodeURIComponent(publicId)}/shares`, payload),
    )
  },

  async createWidget(publicId: string, payload: DashboardWidgetCreatePayload): Promise<DashboardWidgetResponse> {
    return DashboardWidgetResponseSchema.parse(
      await request.post(`/v1/dashboards/${encodeURIComponent(publicId)}/widgets`, payload),
    )
  },

  async updateWidget(
    publicId: string,
    widgetId: string,
    payload: DashboardWidgetUpdatePayload,
  ): Promise<DashboardWidgetResponse> {
    return DashboardWidgetResponseSchema.parse(
      await request.patch(
        `/v1/dashboards/${encodeURIComponent(publicId)}/widgets/${encodeURIComponent(widgetId)}`,
        payload,
      ),
    )
  },

  async deleteWidget(publicId: string, widgetId: string): Promise<void> {
    VoidResponseSchema.parse(
      await request.delete(
        `/v1/dashboards/${encodeURIComponent(publicId)}/widgets/${encodeURIComponent(widgetId)}`,
      ),
    )
  },

  async copyWidget(
    publicId: string,
    widgetId: string,
    payload: DashboardWidgetCopyPayload,
  ): Promise<DashboardWidgetResponse> {
    return DashboardWidgetResponseSchema.parse(
      await request.post(
        `/v1/dashboards/${encodeURIComponent(publicId)}/widgets/${encodeURIComponent(widgetId)}/copy`,
        payload,
      ),
    )
  },

  async updateLayout(publicId: string, payload: DashboardLayoutUpdatePayload): Promise<DashboardDetailResponse> {
    return DashboardDetailResponseSchema.parse(
      await request.put(`/v1/dashboards/${encodeURIComponent(publicId)}/layout`, payload),
    )
  },

  async queryWidget(payload: DashboardQueryPayload, config?: RequestConfig): Promise<DashboardQueryResponse> {
    return DashboardQueryResponseSchema.parse(await request.post('/v1/dashboards/query', payload, config))
  },

  async checkRefresh(
    publicId: string,
    payload: { global_filters: DashboardGlobalFilters; known_fingerprints: Record<string, string> },
    config?: RequestConfig,
  ): Promise<DashboardRefreshCheckResponse> {
    return DashboardRefreshCheckResponseSchema.parse(
      await request.post(`/v1/dashboards/${encodeURIComponent(publicId)}/refresh-check`, payload, config),
    )
  },

  async drilldown(payload: DashboardDrilldownPayload, config?: RequestConfig): Promise<DashboardDrilldownResponse> {
    return DashboardDrilldownResponseSchema.parse(await request.post('/v1/dashboards/drilldown', payload, config))
  },

  async exportDrilldownCsv(payload: DashboardDrilldownPayload): Promise<Blob> {
    const raw = VoidResponseSchema.parse(
      await request.post('/v1/dashboards/drilldown/export', payload, {
        responseType: 'blob',
      }),
    )
    if (raw instanceof Blob) {
      return raw
    }
    return new Blob([typeof raw === 'string' ? raw : ''], { type: 'text/csv;charset=utf-8' })
  },

  async listTemplates(params?: {
    category?: string | null
    q?: string | null
    object_key?: string | null
  }): Promise<ChartTemplateListResponse> {
    const query: Record<string, string> = {}
    if (params?.category !== undefined && params.category !== null && params.category !== '') {
      query['category'] = params.category
    }
    if (params?.q !== undefined && params.q !== null && params.q.trim() !== '') {
      query['q'] = params.q.trim()
    }
    if (params?.object_key !== undefined && params.object_key !== null && params.object_key !== '') {
      query['object_key'] = params.object_key
    }
    return ChartTemplateListResponseSchema.parse(
      await request.get('/v1/dashboards/templates', { params: query }),
    )
  },

  async createTemplate(payload: ChartTemplateCreatePayload): Promise<ChartTemplateItemResponse> {
    return ChartTemplateItemResponseSchema.parse(await request.post('/v1/dashboards/templates', payload))
  },

  async deleteTemplate(templateId: string): Promise<void> {
    VoidResponseSchema.parse(
      await request.delete(`/v1/dashboards/templates/${encodeURIComponent(templateId)}`),
    )
  },

  async aiGenerate(
    payload: DashboardAIGeneratePayload,
    config?: RequestConfig,
  ): Promise<DashboardAIGenerateResponse> {
    return DashboardAIGenerateResponseSchema.parse(
      await request.post('/v1/dashboards/ai-generate', payload, {
        timeout: 35_000,
        skipErrorNotification: true,
        ...config,
      }),
    )
  },
}
