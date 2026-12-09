import type { ProgressTone } from '@/components/ui/progress'
import type { DealJourneyBoardStage } from '@/schemas/dealJourney'
import { getStatusPresentation, type StatusTone } from '@/utils/statusPresentation'

export const businessJourneyStageTone = (stage: DealJourneyBoardStage): StatusTone =>
  getStatusPresentation('businessJourney', stage).tone

export const isBusinessJourneyEndStage = (stage: DealJourneyBoardStage): boolean =>
  businessJourneyStageTone(stage) !== 'neutral'

export const businessJourneyProgressTone = (stage: DealJourneyBoardStage): ProgressTone => {
  switch (stage) {
    case 'early_communication':
      return 'info'
    case 'active_progress':
      return 'brand'
    case 'closing_soon':
      return 'warning'
    case 'contract_processing':
    case 'payment_processing':
    case 'invoice_processing':
    case 'completed':
      return 'success'
    case 'approval_rejected':
      return 'warning'
    case 'lost':
      return 'danger'
    default:
      return 'brand'
  }
}
