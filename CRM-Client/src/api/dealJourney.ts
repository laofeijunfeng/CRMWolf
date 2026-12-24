import type { Opportunity } from '@/api/opportunity'
import { parseOpportunityApiResponse } from '@/api/opportunity'
import request from '@/utils/request'
import {
  BusinessJourneyBoardResponseSchema,
  BusinessJourneyChartResponseSchema,
  BusinessJourneyChartSegmentResponseSchema,
  BusinessJourneyDetailResponseSchema,
  BusinessJourneyListResponseSchema,
  BusinessJourneyListItemsSchema,
  BusinessJourneyOwnerFilterOptionsResponseSchema,
  type DealJourney,
  DealJourneyListSchema,
  DealJourneySchema,
  type BusinessJourneyBoardResponse,
  type BusinessJourneyChartResponse,
  type BusinessJourneyChartSegmentResponse,
  type BusinessJourneyContractSummary,
  type BusinessJourneyListResponse,
  type BusinessJourneyListItem,
  type BusinessJourneyMetricFields,
  type BusinessJourneyOwnerFilterOptionsResponse,
  type BusinessJourneyPaymentSummary,
} from '@/schemas/dealJourney'

export type {
  BusinessJourneyBoardCard,
  BusinessJourneyBoardColumn,
  BusinessJourneyContractSummary,
  BusinessJourneyListItem,
  BusinessJourneyListResponse,
  BusinessJourneyOwner,
  BusinessJourneyOwnerFilterOption,
  BusinessJourneyOwnerFilterOptionsResponse,
  BusinessJourneyPaymentSummary,
  DealJourney,
  DealJourneyOpportunitySummary
} from '@/schemas/dealJourney'

export type BusinessJourneyTab = 'all' | 'active' | 'completed' | 'lost' | 'approval_rejected'

export interface BusinessJourneyListParams {
  skip: number
  limit: number
  tab: BusinessJourneyTab
  search?: string
  filters?: string
  sorts?: string
}

export interface BusinessJourneyBoardParams {
  tab: BusinessJourneyTab
  search?: string
  filters?: string
  sorts?: string
  limit?: number
}

export interface BusinessJourneyDetailResponse extends BusinessJourneyMetricFields {
  journey: DealJourney
  primary_opportunity: Opportunity | null
  contract_summary: BusinessJourneyContractSummary
  payment_summary: BusinessJourneyPaymentSummary
}

export const dealJourneyApi = {
  async list(params: BusinessJourneyListParams): Promise<BusinessJourneyListResponse> {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const raw: unknown = await request.get('/v1/business-journeys', { params })
    return BusinessJourneyListResponseSchema.parse(raw)
  },

  async getBoard(params: BusinessJourneyBoardParams): Promise<BusinessJourneyBoardResponse> {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const raw: unknown = await request.get('/v1/business-journeys/board', { params })
    return BusinessJourneyBoardResponseSchema.parse(raw)
  },

  async getChart(params: BusinessJourneyBoardParams): Promise<BusinessJourneyChartResponse> {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const raw: unknown = await request.get('/v1/business-journeys/chart', { params })
    return BusinessJourneyChartResponseSchema.parse(raw)
  },

  async getChartSegment(params: BusinessJourneyBoardParams & {
    card: BusinessJourneyChartResponse['cards'][number]['key']
    segment: string
    skip: number
    limit: number
  }): Promise<BusinessJourneyChartSegmentResponse> {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const raw: unknown = await request.get('/v1/business-journeys/chart/segment', { params })
    return BusinessJourneyChartSegmentResponseSchema.parse(raw)
  },

  async getOwnerFilterOptions(): Promise<BusinessJourneyOwnerFilterOptionsResponse> {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const raw: unknown = await request.get('/v1/business-journeys/owner-options')
    return BusinessJourneyOwnerFilterOptionsResponseSchema.parse(raw)
  },

  async getDetail(journeyPublicId: string): Promise<BusinessJourneyDetailResponse> {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const raw: unknown = await request.get(`/v1/business-journeys/${journeyPublicId}`)
    const parsed = BusinessJourneyDetailResponseSchema.parse(raw)
    return {
      journey: parsed.journey,
      contract_summary: parsed.contract_summary,
      payment_summary: parsed.payment_summary,
      contract_amount: parsed.contract_amount,
      payment_remaining_amount: parsed.payment_remaining_amount,
      payment_progress: parsed.payment_progress,
      hidden_metrics: parsed.hidden_metrics,
      primary_opportunity: parsed.primary_opportunity === null
        ? null
        : parseOpportunityApiResponse(parsed.primary_opportunity)
    }
  },

  async listByCustomer(customerId: string): Promise<DealJourney[]> {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const raw: unknown = await request.get(`/v1/customers/${customerId}/deal-journeys`)
    return DealJourneyListSchema.parse(raw)
  },

  /** 替这家客户签约的业务旅程：主商机当前把它选为交易主体，旅程仍属于各自客户。 */
  async listTradePartyByCustomer(customerId: string): Promise<BusinessJourneyListItem[]> {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const raw: unknown = await request.get(`/v1/customers/${customerId}/trade-party-deal-journeys`)
    return BusinessJourneyListItemsSchema.parse(raw)
  },

  async getByCustomer(customerId: string, journeyPublicId: string): Promise<DealJourney> {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const raw: unknown = await request.get(
      `/v1/customers/${customerId}/deal-journeys/${journeyPublicId}`
    )
    return DealJourneySchema.parse(raw)
  }
}

export default dealJourneyApi
