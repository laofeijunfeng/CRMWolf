<template>
  <TooltipProvider v-if="singleItem !== null && singleItem.disabled === true && singleItem.reason" :delay-duration="200">
    <Tooltip>
      <TooltipTrigger as-child>
        <span class="inline-flex" tabindex="0">
          <Button
            type="button"
            variant="ghost"
            size="icon"
            class="mobile-detail-bar-action detail-add-menu__trigger"
            :aria-label="`${label}${singleItem.label}`"
            disabled
            @click="handleSelect(singleItem)"
          >
            <Plus class="detail-add-menu__trigger-icon" aria-hidden="true" />
          </Button>
        </span>
      </TooltipTrigger>
      <TooltipContent>{{ singleItem.reason }}</TooltipContent>
    </Tooltip>
  </TooltipProvider>
  <Button
    v-else-if="singleItem !== null"
    type="button"
    variant="ghost"
    size="icon"
    class="mobile-detail-bar-action detail-add-menu__trigger"
    :aria-label="`${label}${singleItem.label}`"
    :disabled="singleItem.disabled === true"
    @click="handleSelect(singleItem)"
  >
    <Plus class="detail-add-menu__trigger-icon" aria-hidden="true" />
  </Button>
  <Popover v-else-if="visibleItems.length > 1" v-model:open="open">
    <PopoverTrigger as-child>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        class="mobile-detail-bar-action detail-add-menu__trigger"
        :class="{ 'is-open': open }"
        :aria-label="open ? '关闭新建菜单' : label"
      >
        <Plus class="detail-add-menu__trigger-icon" aria-hidden="true" />
      </Button>
    </PopoverTrigger>
    <PopoverContent
      align="end"
      side="bottom"
      :side-offset="8"
      class="detail-add-menu"
    >
      <TooltipProvider v-if="featuredItems.length > 0" :delay-duration="200">
        <div class="detail-add-menu__grid">
          <template v-for="item in featuredItems" :key="item.id">
            <Tooltip v-if="item.disabled === true && item.reason">
              <TooltipTrigger as-child>
                <span class="flex w-full" tabindex="0">
                  <Button
                    type="button"
                    variant="ghost"
                    class="detail-add-menu__tile w-full"
                    :data-tone="item.tone ?? 'info'"
                    disabled
                    @click="handleSelect(item)"
                  >
                    <span class="detail-add-menu__tile-icon">
                      <component :is="item.icon" class="detail-add-menu__svg" aria-hidden="true" />
                    </span>
                    <span class="detail-add-menu__tile-label">{{ item.label }}</span>
                  </Button>
                </span>
              </TooltipTrigger>
              <TooltipContent>{{ item.reason }}</TooltipContent>
            </Tooltip>
            <Button
              v-else
              type="button"
              variant="ghost"
              class="detail-add-menu__tile"
              :data-tone="item.tone ?? 'info'"
              :disabled="item.disabled === true"
              @click="handleSelect(item)"
            >
              <span class="detail-add-menu__tile-icon">
                <component :is="item.icon" class="detail-add-menu__svg" aria-hidden="true" />
              </span>
              <span class="detail-add-menu__tile-label">{{ item.label }}</span>
            </Button>
          </template>
        </div>
      </TooltipProvider>
      <div
        v-if="featuredItems.length > 0 && listItems.length > 0"
        class="detail-add-menu__sep"
        aria-hidden="true"
      />
      <div v-if="listItems.length > 0" class="detail-add-menu__list">
        <Button
          v-for="item in listItems"
          :key="item.id"
          type="button"
          variant="ghost"
          class="detail-add-menu__row"
          :disabled="item.disabled === true"
          @click="handleSelect(item)"
        >
          <span class="detail-add-menu__row-icon" :data-tone="item.tone ?? 'neutral'">
            <component :is="item.icon" class="detail-add-menu__svg" aria-hidden="true" />
          </span>
          <span class="detail-add-menu__row-body">
            <span class="detail-add-menu__row-label">{{ item.label }}</span>
            <span v-if="item.disabled === true && item.reason" class="detail-add-menu__row-reason">
              {{ item.reason }}
            </span>
          </span>
          <ChevronRight class="detail-add-menu__chevron" aria-hidden="true" />
        </Button>
      </div>
    </PopoverContent>
  </Popover>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Component } from 'vue'
import { ChevronRight, Plus } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'

export interface DetailSheetAddMenuItem {
  id: string
  label: string
  icon: Component
  /** 高频项：顶部 2 列磁贴 */
  featured?: boolean
  /** false 时不渲染（权限/状态门控） */
  visible?: boolean
  disabled?: boolean
  /** disabled 时展示的原因 */
  reason?: string
  tone?: 'info' | 'success' | 'warning' | 'danger' | 'neutral'
}

const props = withDefaults(defineProps<{
  items: DetailSheetAddMenuItem[]
  label?: string
}>(), {
  label: '新建',
})

const emit = defineEmits<{
  select: [id: string]
}>()

const open = ref(false)

const visibleItems = computed(() => props.items.filter(item => item.visible !== false))
/** 仅 1 项可见时 `+` 直接触发，不弹浮窗 */
const singleItem = computed(() => (visibleItems.value.length === 1 ? visibleItems.value[0] ?? null : null))
const featuredItems = computed(() => visibleItems.value.filter(item => item.featured === true))
const listItems = computed(() => visibleItems.value.filter(item => item.featured !== true))

const handleSelect = (item: DetailSheetAddMenuItem): void => {
  if (item.disabled === true) return
  open.value = false
  emit('select', item.id)
}
</script>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.detail-add-menu__trigger-icon {
  width: 18px;
  height: 18px;
  stroke-width: 2;
  transition: transform var(--duration-overlay) var(--ease-standard);
}

.detail-add-menu__trigger.is-open .detail-add-menu__trigger-icon {
  transform: rotate(45deg);
}

.detail-add-menu__svg {
  width: 16px;
  height: 16px;
}

.detail-add-menu__grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-bottom: 10px;
}

.detail-add-menu__tile {
  --tone: var(--status-info);

  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: flex-start;
  gap: 7px;
  height: auto;
  padding: 10px 10px 9px;
  border: 1px solid hsl(var(--tone) / 0.14);
  border-radius: 13px;
  background: linear-gradient(180deg, hsl(var(--tone) / 0.06) 0%, hsl(var(--tone) / 0.11) 100%);
  white-space: normal;

  &:hover {
    background: linear-gradient(180deg, hsl(var(--tone) / 0.1) 0%, hsl(var(--tone) / 0.15) 100%);
  }
}

.detail-add-menu__tile[data-tone='success'] { --tone: var(--status-success); }
.detail-add-menu__tile[data-tone='warning'] { --tone: var(--status-warning); }
.detail-add-menu__tile[data-tone='danger'] { --tone: var(--status-danger); }
.detail-add-menu__tile[data-tone='neutral'] { --tone: var(--status-neutral); }

.detail-add-menu__tile-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 9px;
  background: hsl(var(--card));
  color: hsl(var(--tone));
  box-shadow: var(--shadow-1);
}

.detail-add-menu__tile-label {
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 600;
  line-height: 1.2;
}

.detail-add-menu__sep {
  height: 1px;
  margin: 2px 4px 8px;
  background: hsl(var(--border) / 0.6);
}

.detail-add-menu__list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.detail-add-menu__row {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 10px;
  width: 100%;
  height: auto;
  min-height: 40px;
  padding: 0 8px;
  border-radius: 11px;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 500;
  text-align: left;

  &:hover {
    background: hsl(var(--muted));
  }
}

.detail-add-menu__row-icon {
  --tone: var(--status-neutral);

  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex-shrink: 0;
  border-radius: 8px;
  background: hsl(var(--tone) / 0.12);
  color: hsl(var(--tone));
}

.detail-add-menu__row-icon[data-tone='info'] { --tone: var(--status-info); }
.detail-add-menu__row-icon[data-tone='success'] { --tone: var(--status-success); }
.detail-add-menu__row-icon[data-tone='warning'] { --tone: var(--status-warning); }
.detail-add-menu__row-icon[data-tone='danger'] { --tone: var(--status-danger); }

.detail-add-menu__row-body {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
}

.detail-add-menu__row-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.detail-add-menu__row-reason {
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 400;
  white-space: normal;
}

.detail-add-menu__chevron {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));
}
</style>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* PopoverContent 传送至 body，scoped 样式无法命中其根节点 */
.detail-add-menu {
  width: var(--popover-w-sm);
  max-width: calc(100vw - 2rem);
  padding: $space-3;
}
</style>
