/** 客户信息入口清单的行描述（v2 纸面抽屉）；独立 .ts 以便类型感知工具解析 */
import type { Component } from 'vue'
import type { DetailTone } from '@/components/ui/detail-sheet'

export type CustomerInfoEntryKey =
  | 'licenses'
  | 'contacts'
  | 'members'
  | 'invoice-titles'
  | 'trade-parties'
  | 'deployments'
  | 'relations'
  | 'archive'

export interface CustomerInfoEntry {
  key: CustomerInfoEntryKey
  label: string
  icon: Component
  /** 空串表示「还没有」 */
  summary: string
  addable: boolean
  addLabel: string
  interactive: boolean
  /** 还没有 + 能添加：整行点了就是添加，不露箭头（箭头只表示「进清单」） */
  addOnly?: boolean
  highlighted: boolean
  /** 入口清单里的分组（人与关系 / 商务 / 交付与档案）；组内顺序 = 这里列出的顺序 */
  group: CustomerInfoEntryGroup
  /** 图标底块的语气（对象类型路标） */
  tone: DetailTone
}

export type CustomerInfoEntryGroup = 'people' | 'business' | 'delivery'
