<script setup lang="ts">
/**
 * CustomerLicenseRecords - 某个产品的 License 申请记录（授权清单里原地展开的那一块）
 *
 * 板子（手机 / 单栏的授权卡）和右栏纸面清单共用：申请单号 / 类型 / 使用人数 / 到期 / 部署 · 合同 / 状态 / 下载。
 * 记录的读取与缓存由宿主负责（records / loading / error 传进来），这里只管展示和下载。
 * `embedded`：嵌在纸面清单的展开块里——不套框，直接平铺；缺省带发丝边框（授权卡下方通栏）。
 */
import { ref } from 'vue'
import { ChevronUp, Download, Loader2 } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { handleApiError } from '@/utils/errorHandler'
import { StatusBadge } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import licenseApplicationApi, { type LicenseApplicationResponse } from '@/api/licenseApplication'
import type { FeedbackError } from '@/types/feedback'
import { LICENSE_STATUS_LABELS } from '@/utils/licenseStatus'

interface Props {
  productName: string
  records: LicenseApplicationResponse[] | null
  loading?: boolean | undefined
  error?: FeedbackError | null | undefined
  /** 嵌在纸面清单的展开块里：不套框 */
  embedded?: boolean | undefined
  /** data-testid 后缀（产品 key） */
  testKey?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  error: null,
  embedded: false,
  testKey: undefined,
})

const emit = defineEmits<{
  close: []
  retry: []
}>()

const downloadingId = ref<number | null>(null)

const typeLabel = (application: LicenseApplicationResponse): string =>
  application.license_type === 'TRIAL' ? LICENSE_STATUS_LABELS.trial : LICENSE_STATUS_LABELS.official

const expiryText = (application: LicenseApplicationResponse): string =>
  application.is_permanent ? '永久' : (application.expiry_date ?? '—')

const downloadFileName = (application: LicenseApplicationResponse): string =>
  `License-${application.application_number}.docx`

const handleDownload = async (application: LicenseApplicationResponse): Promise<void> => {
  if (downloadingId.value !== null) return
  downloadingId.value = application.id
  try {
    const blob = await licenseApplicationApi.exportDocument(application.id)
    const url = window.URL.createObjectURL(blob instanceof Blob ? blob : new Blob([blob]))
    const link = window.document.createElement('a')
    link.href = url
    link.download = downloadFileName(application)
    window.document.body.appendChild(link)
    link.click()
    window.document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
    toast.success('License 文件已开始下载')
  } catch (error) {
    handleApiError(error, '下载 License')
  } finally {
    downloadingId.value = null
  }
}
</script>

<template>
  <section
    class="license-records"
    :class="{ 'license-records--embedded': props.embedded }"
    aria-label="申请记录"
    :data-testid="props.testKey === undefined ? undefined : `customer-license-records-${props.testKey}`"
  >
    <header class="license-records__head">
      <h4 class="license-records__title">
        申请记录 · {{ props.productName }}
        <span class="count-chip">{{ props.records?.length ?? 0 }}</span>
        <span class="license-records__hint">最新在前</span>
      </h4>
      <Button variant="ghost" size="sm" class="shrink-0" @click="emit('close')">
        <ChevronUp class="h-4 w-4" aria-hidden="true" />
        收起
      </Button>
    </header>

    <div v-if="props.loading" class="license-records__state" aria-live="polite">
      <Loader2 class="h-4 w-4 animate-spin" aria-hidden="true" />
      正在读取申请记录…
    </div>
    <div v-else-if="props.error !== null" class="license-records__state is-error" role="alert">
      {{ props.error.description ?? props.error.title }}
      <Button variant="outline" size="sm" @click="emit('retry')">重试</Button>
    </div>
    <p v-else-if="(props.records ?? []).length === 0" class="license-records__state">这个产品还没有 License 申请</p>
    <template v-else>
      <div class="license-records__row is-head" aria-hidden="true">
        <span>申请单号</span><span>类型</span><span>使用人数</span><span>到期</span><span class="is-context">部署 · 合同</span><span>状态</span><span />
      </div>
      <div
        v-for="application in props.records ?? []"
        :key="application.id"
        class="license-records__row"
        :data-testid="`customer-license-record-${application.id}`"
      >
        <span class="truncate font-mono text-caption text-foreground">{{ application.application_number }}</span>
        <span><span class="type-chip">{{ typeLabel(application) }}</span></span>
        <span class="tabular-nums">{{ application.authorized_users }} 人</span>
        <span class="tabular-nums">{{ expiryText(application) }}</span>
        <span class="is-context truncate text-muted-foreground">
          {{ application.deployment_name ?? '—' }} · {{ application.contract_name ?? '无关联合同' }}
        </span>
        <span><StatusBadge type="licenseApplication" :status="application.status" /></span>
        <span>
          <Button
            v-if="application.status === 'ISSUED'"
            variant="ghost"
            size="icon-sm"
            :aria-label="`下载 ${application.application_number}`"
            :disabled="downloadingId === application.id"
            @click="handleDownload(application)"
          >
            <Loader2 v-if="downloadingId === application.id" class="h-4 w-4 animate-spin" aria-hidden="true" />
            <Download v-else class="h-4 w-4" aria-hidden="true" />
          </Button>
        </span>
      </div>
    </template>
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.license-records {
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--card));
  overflow: hidden;
}

// 纸面清单的展开块：不套框、不缩进，和记录行同宽
.license-records--embedded {
  border: 0;
  border-radius: 0;
  background: transparent;
}

.license-records__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-bottom: 1px solid var(--hairline);
}

.license-records__title {
  margin: 0;
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 600;
  color: hsl(var(--foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.license-records__hint {
  margin-left: $space-2;
  font-size: var(--font-size-caption);
  font-weight: 400;
  color: hsl(var(--muted-foreground));
}

.license-records__state {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));

  &.is-error {
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  }
}

.license-records__row {
  display: grid;
  grid-template-columns: 128px 64px 72px 96px minmax(0, 1fr) 84px 32px;
  align-items: center;
  gap: 12px;
  min-height: 44px;
  padding: 0 12px;
  font-size: var(--font-size-body);
  white-space: nowrap;
  border-top: 1px solid var(--hairline);

  &:first-of-type {
    border-top: 0;
  }

  &.is-head {
    min-height: 32px;
    font-size: var(--font-size-caption);
    color: hsl(var(--muted-foreground));
    border-top: 0;
  }

  .type-chip {
    display: inline-flex;
    align-items: center;
    padding: 1px 8px;
    border-radius: 9999px;
    background: hsl(var(--wash-hover));
    color: hsl(var(--muted-foreground));
    font-size: var(--font-size-caption);
    font-weight: 500;
  }

  @media (max-width: 767px) {
    grid-template-columns: minmax(0, 1fr) 72px 32px;

    .is-context,
    & > span:nth-child(2),
    & > span:nth-child(3) {
      display: none;
    }
  }
}
</style>
