import type { Ref } from 'vue'
import { useMediaQuery } from '@vueuse/core'

export function useMobileViewport(): Ref<boolean> {
  return useMediaQuery('(max-width: 767px)')
}
