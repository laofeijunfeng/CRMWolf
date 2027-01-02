<!--
  ApprovalCenter — 审批中心

  基于 V2 设计规范重构：
  - TopBar 集成 ContextTabs（待我审批/我已处理/我提交的，权限驱动）+ Badge 显示待办数
  - DataTable 工具栏筛选（单据类型）
  - DataTable（桌面端表格）+ 键盘快捷键（J/K 上下行、Enter 开 DetailSheet、Esc 先退来源单据再关 DetailSheet）
  - 移动端卡片列表 + 快速审批按钮（Touch Target ≥44pt）
  - DetailSheetContent（统一详情抽屉样式）
  - V2 Design Tokens 统一样式

  核心功能：
  - 待我审批按 overdue_hours 降序排列
  - 超时徽章（overdue_hours>=48）实时提醒
  - DetailSheet 关闭焦点回归触发行
  - 单号 mono 字体 + 点击复制
  - 快速审批（同意/驳回）
  - REJECTED 行显示「修改并重新提交」

  权限过滤：列表查询严格按 tab 角色过滤参数传后端。前端不伪造过滤。
  性能优化：列表只调 1 次 listApprovals；详情走单点 getApprovalDetail。
-->
<template>
  <div class="approval-center-page flex min-h-0 flex-1 flex-col gap-space-6 p-[var(--page-padding)] max-sm:gap-space-3 max-sm:pt-space-2">
    <!-- DataTable 负责列表读取错误、空状态和刷新状态；失败时保留已成功加载的数据 -->
    <!-- DataTable（桌面 + 移动端卡片） -->
      <DataTable
        v-model:filters="activeFilters"
        v-model:sorts="activeSorts"
        :export-enabled="canExportApprovals"
        export-title="审批列表"
        :export-handler="exportApprovalFields"
        :fields="activeFields"
        :data="rows"
        :total="total"
        :page="page"
        :page-size="pageSize"
        :loading="listLoading"
        :load-error="loadError"
        view-key="approval-center.list"
        :effective-filters="effectiveFilters"
        column-config-enabled
        height="calc(100vh - 65px)"
        height-strategy="fill"
        scroll-mode="contained"
        :empty-title="activeTab === 'cc' ? '暂无抄送事项' : '暂无待审批事项'"
        :empty-reason="search.trim() !== '' || effectiveFilters.length > 0 ? 'filtered' : 'no-data'"
        :empty-description="activeTab === 'cc' ? '暂无抄送给你的审批单据' : '所有回款与发票申请都已处理完毕'"
        mobile-mode="card"
        :mobile-infinite-scroll="isMobile"
        :mobile-loading-more="loadingMore"
        row-interactive
        detail-column-key="application_number"
        :get-row-label="(row) => `审批单 ${row.application_number || row.id}`"
        :get-row-actions="getRowActions"
        @update:page="page = $event; fetchList()"
        @update:page-size="pageSize = $event; page = 1; fetchList()"
        v-model:search="search"
        search-enabled
        search-placeholder="搜索单号、实体或提交人"
        :search-loading="listLoading"
        @search-apply="handleSearchApply"
        @search-clear="handleSearchClear"
        @filter-apply="handleFilterApply"
        @filter-reset="handleFilterReset"
        @sort-apply="handleSortApply"
        @sort-reset="handleSortReset"
        @row-click="openDetail"
        @retry="reload"
        @load-more="handleLoadMore"
      >
        <template #toolbarLeft>
          <TopBarTabs
            :tabs="tabs"
            :active-tab="activeTab"
            @change="headerStore.setActiveTab"
          />
        </template>

        <!-- 单号列：mono font + 点击复制 -->
        <template #cell-application_number="{ row }">
          <span class="block min-w-0 max-w-full truncate">
            <CopyableText
              :value="row.application_number"
              label="审批单号"
              data-testid="copy-number"
            />
          </span>
        </template>

        <template #cell-business_type="{ row }">
          <Badge variant="outline" class="whitespace-nowrap font-normal text-muted-foreground">
            {{ businessTypeLabel(row.business_type) }}
          </Badge>
        </template>

        <template #cell-cc_time="{ row }">
          <span class="block min-w-0 max-w-full truncate font-mono text-muted-foreground text-sm">{{ row.cc_time ? formatDateRelative(row.cc_time) : '-' }}</span>
        </template>

        <!-- 实体列 -->
        <template #cell-entity_name="{ row }">
          <ApprovalEntityName :business-type="row.business_type" :entity-name="row.entity_name" />
        </template>

        <!-- 产品列：沿关联商机取（License 用申请快照）；没有产品时显示「—」 -->
        <template #cell-product_name="{ row }">
          <span v-if="row.product_name" class="block min-w-0 max-w-full truncate">{{ row.product_name }}</span>
          <span v-else class="block min-w-0 max-w-full truncate text-muted-foreground">{{ PRODUCT_EMPTY_TEXT }}</span>
        </template>

        <!-- 金额列：mono font + 强调 -->
        <template #cell-entity_amount="{ row }">
          <AmountText :value="row.entity_amount" tone="warning" />
        </template>

        <!-- 提交人列 -->
        <template #cell-submitter_name="{ row }">
          <PersonAvatar
            :name="row.submitter_name"
            :seed="row.submitter_name"
          />
        </template>

        <!-- 时间列：relative time -->
        <template #cell-created_time="{ row }">
          <span class="block min-w-0 max-w-full truncate font-mono text-muted-foreground text-sm">
            {{ formatDateRelative(row.created_time) }}
          </span>
        </template>

        <!-- 状态列：ApprovalStatusBadge -->
        <template #cell-status="{ row }">
          <ApprovalStatusBadge :status="row.status" size="small" />
        </template>

        <!-- 超时列：徽章 -->
        <template #cell-overdue_hours="{ row }">
          <Badge
            v-if="row.overdue_hours != null && row.overdue_hours >= 48"
            class="gap-1 overdue-badge-inline"
            role="status"
            :aria-label="`超时 ${row.overdue_hours} 小时`"
          >
            <Clock class="w-3 h-3" />
            超时 {{ row.overdue_hours }} 小时
          </Badge>
          <span v-else class="text-muted-foreground">-</span>
        </template>


        <template #mobile-card="{ row }">
          <div v-if="activeTab === 'cc'" class="approval-mobile-card min-w-0">
            <div class="flex justify-between items-center mb-3">
              <CopyableText :value="row.application_number" label="审批单号" class="text-base" data-testid="copy-number-mobile" />
              <MobileStatusDot :label="getStatusPresentation('approval', row.status).label" :tone="getStatusPresentation('approval', row.status).tone" />
            </div>
            <div class="flex justify-between text-sm text-muted-foreground gap-3">
              <span class="min-w-0 flex-1 truncate">产品 <span :class="productValueClass(row)" data-testid="mobile-card-product">{{ row.product_name || PRODUCT_EMPTY_TEXT }}</span> · {{ row.submitter_name || '-' }} 提交</span>
              <span class="shrink-0">{{ row.cc_time ? formatDateRelative(row.cc_time) : '-' }}</span>
            </div>
            <div class="mt-2 text-sm text-muted-foreground">抄送节点：{{ row.cc_node_name || '-' }}</div>
          </div>
          <div v-else :class="cn('approval-mobile-card min-w-0', row.overdue_hours != null && row.overdue_hours >= 48 && 'is-overdue')">
            <div class="flex justify-between items-center mb-3">
              <CopyableText :value="row.application_number" label="审批单号" class="text-base" data-testid="copy-number-mobile" />
              <MobileStatusDot :label="getStatusPresentation('approval', row.status).label" :tone="getStatusPresentation('approval', row.status).tone" />
            </div>
            <div class="flex justify-between items-center mb-3 gap-3">
              <span class="text-base font-medium min-w-0 flex-1 truncate"><ApprovalEntityName :business-type="row.business_type" :entity-name="row.entity_name" /></span>
              <AmountText :value="row.entity_amount" size="lg" tone="warning" />
            </div>
            <div class="flex justify-between text-sm text-muted-foreground mb-3 gap-3">
              <span class="min-w-0 flex-1 truncate">产品 <span :class="productValueClass(row)" data-testid="mobile-card-product">{{ row.product_name || PRODUCT_EMPTY_TEXT }}</span> · {{ row.submitter_name }} 提交</span>
              <span class="shrink-0">{{ formatDateRelative(row.created_time) }}</span>
            </div>
            <div v-if="row.overdue_hours != null && row.overdue_hours >= 48">
              <Badge class="gap-1 bg-warning text-warning-foreground border-transparent"><Clock class="w-3 h-3" />超时 {{ row.overdue_hours }} 小时</Badge>
            </div>
          </div>
        </template>

        <template #mobile-actions="{ row }">
          <div class="flex w-full flex-wrap gap-space-2" v-if="activeTab === 'pending'">
            <Button
              v-if="hasAttachment(row)"
              variant="outline"
              size="lg"
              class="min-h-touch-target min-w-0 flex-[1_1_30%]"
              data-testid="mobile-preview-btn"
              data-action-id="preview"
              :loading="attachmentPreviewPendingId === row.id"
              @click.stop="handlePreviewAttachment(row)"
            >
              预览
            </Button>
            <Button
              variant="destructive"
              size="lg"
              class="min-h-touch-target min-w-0 flex-[1_1_30%]"
              data-testid="mobile-reject-btn"
              data-action-id="reject"
              :loading="quickRejectPendingId === row.id"
              :disabled="quickActionPending"
              @click.stop="handleQuickReject(row)"
            >
              驳回
            </Button>
            <Button
              variant="default"
              size="lg"
              class="min-h-touch-target min-w-0 flex-[1_1_30%]"
              data-testid="mobile-approve-btn"
              data-action-id="approve"
              :loading="quickApprovePendingId === row.id"
              :disabled="quickActionPending"
              @click.stop="handleQuickApprove(row)"
            >
              同意
            </Button>
          </div>
          <div class="flex w-full flex-wrap gap-space-2" v-else-if="activeTab === 'submitted' && row.status === 'REJECTED' && row.business_type !== 'CONTRACT_CHANGE' && row.business_type !== 'CONTRACT_REVOKE'">
            <Button
              variant="default"
              size="lg"
              class="min-h-touch-target min-w-0 flex-[1_1_100%]"
              data-testid="mobile-resubmit-btn"
              data-action-id="resubmit"
              :loading="resubmitPendingId === row.id"
              @click.stop="handleResubmit(row)"
            >
              修改并重新提交
            </Button>
          </div>
          <div class="flex w-full flex-wrap gap-space-2" v-else-if="activeTab === 'submitted' && row.status === 'PENDING'">
            <Button
              variant="outline"
              size="lg"
              class="min-h-touch-target min-w-0 flex-[1_1_30%]"
              data-testid="mobile-remind-btn"
              data-action-id="remind"
              :loading="remindPendingId === row.id"
              @click.stop="handleRemind(row)"
            >
              <BellRing class="w-4 h-4" aria-hidden="true" />
              催办
            </Button>
            <Button
              v-if="hasAttachment(row)"
              variant="outline"
              size="lg"
              class="min-h-touch-target min-w-0 flex-[1_1_30%]"
              data-testid="mobile-preview-btn"
              data-action-id="preview"
              :loading="attachmentPreviewPendingId === row.id"
              @click.stop="handlePreviewAttachment(row)"
            >
              预览
            </Button>
          </div>
          <div class="flex w-full flex-wrap gap-space-2" v-else-if="hasAttachment(row)">
            <Button
              variant="outline"
              size="lg"
              class="min-h-touch-target min-w-0 flex-[1_1_30%]"
              data-testid="mobile-preview-btn"
              data-action-id="preview"
              :loading="attachmentPreviewPendingId === row.id"
              @click.stop="handlePreviewAttachment(row)"
            >
              预览
            </Button>
          </div>
        </template>
      </DataTable>

    <!-- 详情 Sheet -->
    <DetailSheet v-model:open="sheetVisible">
      <DetailSheetContent aria-describedby="" :split="splitMode === 'split'" @close-auto-focus="restoreListFocus" @escape-key-down="handleSheetEscape">
        <DetailSheetTitle v-if="drillTarget === 'customer' || drillTarget === 'opportunity'" class="sr-only">{{ drillTarget === 'customer' ? '客户详情' : '商机详情' }}</DetailSheetTitle>
        <!-- 一级打开 › 二级并排：审批单留在左栏，来源单据在右栏（≥1280 并排，768–1279 整屏替换）；手机沿用下方原地替换 -->
        <DetailSplitSheet
          :mode="splitMode"
          :path="splitPath"
          :drilled="splitDrilled"
          focus-close-label="关闭来源单据"
          close-label="关闭审批详情"
          @back="closeDrilldown"
          @navigate="closeDrilldown"
          @close="sheetVisible = false"
        >
        <template #directory>
        <div v-show="drillTarget === null || splitMode === 'split'" class="flex flex-1 flex-col min-h-0 min-w-0">
        <MobileDetailBar
          title="审批详情"
          @back="sheetVisible = false"
        />
        <!-- 桌面顶栏：单据名、审批状态与摘要；< 768px 整块隐藏（由移动顶栏与属性卡承担） -->
        <DetailSheetTitle v-if="drillTarget === null" class="sr-only">{{ approvalSheetTitle }}</DetailSheetTitle>
        <DetailSheetHead>
          <DetailHero
            :title="approvalHeroTitle"
            :initial="approvalHeaderInitial"
            :tone="approvalSubjectTone === 'neutral' ? 'brand' : approvalSubjectTone"
            :facts="approvalHeroFacts"
          >
            <template v-if="selectedApproval" #badge>
              <ApprovalStatusBadge :status="selectedApproval.status" />
            </template>
            <template v-if="selectedApproval?.application_number" #number>
              <CopyableText
                variant="chip"
                :value="selectedApproval.application_number"
                label="审批单号"
                data-testid="copy-number-detail"
              />
            </template>
          </DetailHero>
          <DetailInfoStrip v-if="!isMobile && approvalInfoItems.length > 0" :items="approvalInfoItems">
            <template v-for="field in approvalStripSlotFields" :key="field.key" #[`value-${field.key}`]>
              <CopyableText
                v-if="field.type === 'copy' && hasFieldValue(field.value)"
                :value="String(field.value)"
                :label="field.label"
              />
              <button
                v-else-if="field.type === 'link' && hasFieldDrilldown(field)"
                type="button"
                class="min-w-0 cursor-pointer truncate border-0 bg-transparent p-0 text-left text-brand hover:underline"
                @click="openFieldDrilldown(field)"
              >
                {{ displayFieldValue(field.value) }}
              </button>
              <StatusBadge
                v-else-if="field.statusDomain"
                :type="field.statusDomain"
                :status="field.value?.toString() ?? ''"
              />
              <StatusBadge
                v-else-if="field.type === 'status'"
                type="generic"
                :status="field.value?.toString() ?? ''"
                :label="displayFieldValue(field.value)"
              />
              <template v-else>{{ displayFieldValue(field.value) }}</template>
            </template>
          </DetailInfoStrip>
        </DetailSheetHead>

        <!-- Content -->
        <DetailSheetCanvas class="min-h-0 min-w-0">
          <div class="mobile-detail-sheet-body sheet-canvas__body relative flex h-full flex-col max-sm:min-h-[400px] max-sm:gap-space-4 max-sm:p-space-6">
            <!-- 抄送只读提示：桌面是画布上的一行小字；< 768px 沿用卡片里的 Alert -->
            <p v-if="activeTab === 'cc' && selectedApproval && !isMobile" class="m-0 text-caption text-muted-foreground" role="note" data-testid="approval-cc-readonly-notice">
              你是被抄送人，仅可查看
            </p>
            <div v-if="activeTab === 'cc' && selectedApproval && isMobile" class="order-first rounded-lg border border-hairline bg-card p-space-4 shadow-1">
              <Alert variant="info" class="border">
                <AlertDescription>你是被抄送人，仅可查看</AlertDescription>
              </Alert>
            </div>
            <!-- 申请主体信息：优先展示审批关联业务内容 -->
            <template v-if="selectedApproval">
              <MobileAttributeCard
                v-if="isMobile"
                :title="activeTab === 'cc' ? '单据信息' : approvalSubjectTitle"
                :items="approvalSubjectMobileItems"
              >
                <template v-if="invoiceBillingType" #header-extra>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    :disabled="invoiceBillingFields.length === 0"
                    @click="copyAllInvoiceBilling"
                  >
                    <Copy class="h-4 w-4 mr-2" aria-hidden="true" />
                    复制全部开票信息
                  </Button>
                </template>
                <template
                  v-for="field in approvalSubjectSlotFields"
                  :key="field.key"
                  #[`item-${field.key}`]
                >
                  <CopyableText
                    v-if="field.type === 'copy' && hasFieldValue(field.value)"
                    :value="String(field.value)"
                    :label="field.label"
                  />
                  <button
                    v-else-if="field.type === 'link' && hasFieldDrilldown(field)"
                    type="button"
                    class="mobile-kv-row__link cursor-pointer border-0 bg-transparent p-0 text-right"
                    @click="openFieldDrilldown(field)"
                  >
                    {{ displayFieldValue(field.value) }}
                  </button>
                  <AmountText
                    v-else-if="field.type === 'amount'"
                    :value="field.value"
                    tone="warning"
                  />
                  <StatusBadge
                    v-else-if="field.statusDomain"
                    :type="field.statusDomain"
                    :status="field.value?.toString() ?? ''"
                  />
                  <StatusBadge
                    v-else-if="field.type === 'status'"
                    type="generic"
                    :status="field.value?.toString() ?? ''"
                    :label="displayFieldValue(field.value)"
                  />
                  <span v-else :class="{ 'text-muted-foreground': !hasFieldValue(field.value) }" :data-testid="`mobile-detail-${field.key}`">
                    {{ displayFieldValue(field.value, field.emptyText) }}
                  </span>
                </template>
                <template v-if="invoiceBillingType" #after>
                  <section class="approval-mobile-billing" aria-label="开票信息">
                    <div class="approval-mobile-billing__header">
                      <h4 class="approval-mobile-billing__title">
                        {{ invoiceBillingType === 'INVOICE_REISSUE' ? '新开票信息' : '开票信息' }}
                      </h4>
                      <span class="approval-mobile-billing__hint">点击内容即可复制</span>
                    </div>
                    <div class="mobile-kv-list">
                      <div
                        v-for="field in invoiceBillingDisplayFields"
                        :key="field.key"
                        class="mobile-kv-row is-no-icon"
                        :class="{
                          'is-wide': field.wide || field.changed,
                          'approval-mobile-billing__row--changed': field.changed,
                        }"
                      >
                        <span class="mobile-kv-row__label">
                          <span>{{ field.label }}</span>
                          <Badge
                            v-if="field.changed"
                            variant="outline"
                            class="border-warning/30 bg-warning/10 text-tone-warning"
                          >
                            已改
                          </Badge>
                        </span>
                        <div class="mobile-kv-row__value">
                          <button
                            type="button"
                            class="billing-copy-value"
                            :class="{ 'approval-mobile-billing__copy--right': !(field.wide || field.changed) }"
                            :aria-label="`复制${field.label}：${field.displayValue}`"
                            @click="copyInvoiceBillingField(field)"
                          >
                            <AmountText
                              v-if="field.isAmount && field.copyValue !== ''"
                              :value="field.copyValue"
                              tone="primary"
                              class="billing-copy-amount"
                            />
                            <template v-else>{{ field.displayValue }}</template>
                          </button>
                          <div
                            v-if="field.changed"
                            class="mt-1 text-xs font-normal text-muted-foreground break-all whitespace-pre-wrap"
                          >
                            原：<span class="line-through">{{ field.originalValue }}</span>
                          </div>
                        </div>
                      </div>
                    </div>
                  </section>
                </template>
              </MobileAttributeCard>
              <!-- 桌面单列白卡：单据信息 → 开票信息 → 变更附件 → 关联客户（< 768px 由上方属性卡与下方移动卡片承担） -->
              <template v-else>
                <DetailGroup v-if="approvalSpecFields.length > 0" title="单据信息" :icon="approvalSubjectIcon" :tone="approvalSubjectTone">
                  <DetailFieldTable :items="approvalSpecItems">
                    <template v-for="field in approvalSpecFields" :key="field.key" #[`value-${field.key}`]>
                      <CopyableText
                        v-if="field.type === 'copy' && hasFieldValue(field.value)"
                        :value="String(field.value)"
                        :label="field.label"
                      />
                      <button
                        v-else-if="field.type === 'link' && hasFieldDrilldown(field)"
                        type="button"
                        class="cursor-pointer border-0 bg-transparent p-0 text-left font-medium text-brand break-words hover:underline"
                        @click="openFieldDrilldown(field)"
                      >
                        {{ displayFieldValue(field.value) }}
                      </button>
                      <AmountText v-else-if="field.type === 'amount'" :value="field.value" tone="warning" />
                      <StatusBadge
                        v-else-if="field.statusDomain"
                        :type="field.statusDomain"
                        :status="field.value?.toString() ?? ''"
                      />
                      <StatusBadge
                        v-else-if="field.type === 'status'"
                        type="generic"
                        :status="field.value?.toString() ?? ''"
                        :label="displayFieldValue(field.value)"
                      />
                      <span
                        v-else-if="field.emptyText !== undefined"
                        :class="{ 'text-muted-foreground': !hasFieldValue(field.value) }"
                        :data-testid="`spec-${field.key}`"
                      >{{ displayFieldValue(field.value, field.emptyText) }}</span>
                      <template v-else>{{ displayFieldValue(field.value) }}</template>
                    </template>
                  </DetailFieldTable>
                </DetailGroup>
                <!-- 开票信息：每个值都能点一下复制；「已改」的字段在值前标出、原值划线写在下一行 -->
                <DetailGroup
                  v-if="invoiceBillingType && invoiceBillingDisplayFields.length > 0"
                  :title="invoiceBillingGroupTitle"
                  :icon="ReceiptText"
                  tone="warning"
                  action-label="复制全部开票信息"
                  :action-icon="Copy"
                  @action="copyAllInvoiceBilling"
                >
                  <DetailFieldTable :items="invoiceBillingItems">
                    <template v-for="field in invoiceBillingAllFields" :key="field.key" #[`value-${field.key}`]>
                      <Badge v-if="field.changed" variant="outline" class="mr-space-2 border-warning/30 bg-warning/10 text-tone-warning">已改</Badge>
                      <AmountText v-if="field.isAmount && field.copyValue !== ''" :value="field.copyValue" tone="primary" />
                      <CopyableText
                        v-else-if="field.copyValue !== ''"
                        :variant="invoiceBillingChipKeys.has(field.key) ? 'chip' : 'inline'"
                        :value="field.copyValue"
                        :label="invoiceBillingCopyLabel(field)"
                        :mono="isInvoiceBillingMono(field.key)"
                      />
                      <template v-else>{{ field.displayValue !== '' ? field.displayValue : '-' }}</template>
                      <span v-if="field.changed" class="mt-space-1 block text-caption text-muted-foreground">
                        原：<span class="line-through">{{ field.originalValue ?? '-' }}</span>
                      </span>
                    </template>
                  </DetailFieldTable>
                </DetailGroup>
                <DetailGroup v-if="contractChangeFiles.length > 0" :title="contractChangeFilesTitle" :icon="Paperclip" tone="neutral" :count="contractChangeFiles.length">
                  <FileRecordRow
                    v-for="file in contractChangeFiles"
                    :key="file.id"
                    :file="file"
                    :note="formatFileSize(file.size)"
                    on-demand
                    @preview="handleSelectedAttachmentPreview"
                    @download="handleSelectedAttachmentDownload"
                  />
                </DetailGroup>
                <DetailGroup v-if="approvalCustomerInfo" title="关联客户" :icon="Building2" tone="neutral">
                  <DetailFieldTable :items="approvalCustomerItems">
                    <template #value-account_name>
                      <button
                        type="button"
                        class="cursor-pointer border-0 bg-transparent p-0 text-left font-medium text-brand break-words hover:underline"
                        @click="openDrilldown('customer', approvalCustomerInfo.id)"
                      >
                        {{ approvalCustomerInfo.account_name || '-' }}
                      </button>
                    </template>
                  </DetailFieldTable>
                </DetailGroup>
                <!-- 记录信息行：谁提交的、什么时候；和单据抽屉的「创建 · 时间 / 最后修改」同一格 -->
                <DetailRecordMeta>
                  <span class="record-meta__who">
                    <PersonAvatar :name="selectedApproval.submitter_name" :seed="selectedApproval.submitter_id" />
                  </span>
                  <span>提交 · {{ formatDateTime(selectedApproval.created_time) }}</span>
                  <span class="record-meta__sep" aria-hidden="true">·</span>
                  <span>最后更新 {{ formatDateTime(selectedApproval.updated_time) }}</span>
                </DetailRecordMeta>
              </template>
            </template>

            <!-- 变更附件 / 撤销凭证：< 768px 沿用只读附件卡；桌面是「变更附件 / 撤销凭证」分组里的文件行 -->
            <section v-if="isMobile && contractChangeFiles.length > 0" class="mobile-detail-card overflow-hidden rounded-lg border border-hairline bg-card shadow-1">
              <header class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">{{ contractChangeFilesTitle }}</h3>
              </header>
              <div class="flex flex-col gap-space-4 p-space-4">
                <FileAttachment
                  mode="readonly"
                  :files="contractChangeFiles"
                  :preview-in-dialog="false"
                  @preview="handleSelectedAttachmentPreview"
                  @download="handleSelectedAttachmentDownload"
                />
              </div>
            </section>

            <MobileAttributeCard
              v-if="isMobile && approvalCustomerInfo"
              title="关联客户"
              :items="approvalCustomerMobileItems"
            >
              <template #item-account_name>
                <button
                  type="button"
                  class="mobile-kv-row__link cursor-pointer border-0 bg-transparent p-0 text-right"
                  @click="openDrilldown('customer', approvalCustomerInfo.id)"
                >
                  {{ approvalCustomerInfo.account_name }}
                </button>
              </template>
              <template #item-detail_link>
                <button
                  type="button"
                  class="mobile-kv-row__link cursor-pointer border-0 bg-transparent p-0 text-right"
                  @click="openDrilldown('customer', approvalCustomerInfo.id)"
                >
                  查看客户详情
                </button>
              </template>
            </MobileAttributeCard>
            <!-- 审批进度：桌面和单据抽屉同一张卡，驳回 / 同意在卡底 -->
            <ApprovalProgressCard
              v-if="!isMobile && activeTab !== 'cc' && selectedApproval && selectedApprovalEntityId !== null"
              :entity-type="selectedApproval.business_type"
              :entity-id="selectedApprovalEntityId"
              :can-approve="activeTab === 'pending'"
              :is-submitter="activeTab === 'submitted'"
              @approved="onApprovalActionDone"
              @rejected="onApprovalActionDone"
              @withdrawn="onApprovalActionDone"
              @submitted="onApprovalActionDone"
              @resubmit="onResubmit"
            />
            <!-- 抄送详情只展示流程，不挂载任何审批操作控件；< 768px 沿用卡片皮肤（内容只渲染一份） -->
            <component
              :is="isMobile ? 'section' : DetailGroup"
              v-else-if="selectedApproval && (activeTab === 'cc' || selectedApprovalEntityId !== null)"
              v-bind="isMobile ? { class: 'mobile-detail-card overflow-hidden rounded-lg border border-hairline bg-card shadow-1' } : { title: '审批进度', icon: CircleCheck, tone: 'info' }"
              :class="{ 'order-first': isMobile && activeTab === 'cc' }"
            >
              <header v-if="isMobile" class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">审批流程</h3>
              </header>
              <div :class="isMobile ? 'flex flex-col gap-space-4 p-space-4' : 'contents'">
                <DetailSheetSkeleton v-if="activeTab === 'cc' && ccDetailLoading" :cards="1" />
                <div v-else-if="activeTab === 'cc' && ccDetailError" class="flex items-center justify-center py-space-6">
                  <ErrorState
                    :variant="ccDetailError.variant ?? 'error'"
                    :title="ccDetailError.title"
                    :description="ccDetailError.description"
                  >
                    <template #action>
                      <Button variant="outline" type="button" @click="fetchCcDetail(selectedApproval.id)">
                        <RefreshCw class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
                        重新加载
                      </Button>
                    </template>
                  </ErrorState>
                </div>
                <ProgressDots
                  v-else-if="activeTab === 'cc' && activeApprovalDetail"
                  label="审批进度"
                  :steps="approvalRecordSteps(ccDetail?.records ?? [], activeApprovalDetail.current_node_name ?? '', activeApprovalDetail.status === 'PENDING', ccDetail?.cc_deliveries ?? [])"
                />
                <ApprovalProcessGeneric
                  v-else-if="activeTab !== 'cc' && selectedApprovalEntityId !== null"
                  :entity-type="selectedApproval.business_type"
                  :entity-id="selectedApprovalEntityId"
                  :can-approve="activeTab === 'pending'"
                  :is-submitter="activeTab === 'submitted'"
                  :mobile-footer-target="isMobile && !showBusinessActionFooter ? approvalMobileFooterRef : null"
                  @approved="onApprovalActionDone"
                  @rejected="onApprovalActionDone"
                  @withdrawn="onApprovalActionDone"
                  @submitted="onApprovalActionDone"
                  @resubmit="onResubmit"
                />
              </div>
            </component>
          </div>
        </DetailSheetCanvas>

        <!-- Footer -->
        <DetailSheetFooter
          v-if="showBusinessActionFooter"
          class="mobile-detail-sheet-footer flex flex-row items-center justify-end gap-space-2 border-t border-border px-space-6 py-space-4"
        >
          <Button
            :data-testid="businessActionTestId"
            :aria-label="uploadFooterAriaLabel"
            @click="openUploadFooterDialog"
          >
            <component :is="businessActionIcon" class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
            {{ uploadFooterLabel }}
          </Button>
        </DetailSheetFooter>
        <div
          v-if="isMobile && !showBusinessActionFooter"
          ref="approvalMobileFooterRef"
          class="mobile-detail-sheet-footer border-t border-border"
        />
        </div>
        </template>
        <template #focus>
        <div
          v-if="drillTarget !== null"
          ref="drillSurface"
          class="flex flex-1 flex-col min-h-0 min-w-0 overflow-hidden sm:[&_.approval-source-header__nav]:hidden sm:[&_.approval-source-footer]:!hidden"
        >
          <ContractDetailSheet v-if="drillTarget === 'contract'" :contract-id="Number(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
          <PaymentRecordDetailSheet v-else-if="drillTarget === 'payment'" :record-id="Number(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
          <InvoiceDetailSheet v-else-if="drillTarget === 'invoice'" :invoice-id="Number(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
          <OpportunityDetailSheet v-else-if="drillTarget === 'opportunity'" :opportunity-id="String(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
          <CustomerDetailSheet v-else-if="drillTarget === 'customer'" :customer-id="String(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
        </div>
        </template>
        </DetailSplitSheet>
        <!-- 手机：原地替换——正文只是 v-show 隐藏，来源单据接在后面 -->
        <div v-if="isMobile && drillTarget !== null" ref="drillSurface" class="flex flex-1 flex-col min-h-0 min-w-0 overflow-hidden">
          <ContractDetailSheet v-if="drillTarget === 'contract'" :contract-id="Number(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
          <PaymentRecordDetailSheet v-else-if="drillTarget === 'payment'" :record-id="Number(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
          <InvoiceDetailSheet v-else-if="drillTarget === 'invoice'" :invoice-id="Number(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
          <OpportunityDetailSheet v-else-if="drillTarget === 'opportunity'" :opportunity-id="String(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
          <CustomerDetailSheet v-else-if="drillTarget === 'customer'" :customer-id="String(drillId)" :visible="true" embedded :source-approval="approvalSource" @update:visible="handleDrillVisibleChange" @back="closeDrilldown" />
        </div>
      </DetailSheetContent>
    </DetailSheet>

    <InvoiceMarkIssuedDialog
      v-if="selectedApproval?.business_type === 'INVOICE'"
      v-model:open="markIssuedDialogVisible"
      :application-id="selectedApproval.business_id"
      @issued="handleInvoiceFileUploaded"
    />

    <InvoiceReissueCompleteDialog
      v-if="selectedApproval?.business_type === 'INVOICE_REISSUE'"
      v-model:open="reissueCompleteDialogVisible"
      :reissue-id="selectedApproval.business_id"
      @completed="handleInvoiceReissueCompleted"
    />

    <InvoiceApplicationFormDialog
      :open="invoiceEditDialogVisible"
      mode="edit"
      :application="editingInvoiceApplication"
      @update:open="handleInvoiceEditDialogOpenChange"
      @success="handleInvoiceEditSuccess"
    />

    <InvoiceDetailSheet
      :invoice-id="selectedInvoiceDetailId"
      :visible="invoiceDetailSheetVisible"
      :auto-edit-reissue-id="selectedApproval?.business_type === 'INVOICE_REISSUE' ? selectedApproval.business_id : null"
      @update:visible="handleInvoiceDetailSheetVisibleChange"
      @refresh="handleInvoiceDetailRefresh"
    />

    <LicenseIssueDialog
      v-if="selectedApproval?.business_type === 'LICENSE'"
      v-model:open="licenseIssueDialogVisible"
      :application-id="selectedApproval.business_id"
      @issued="handleLicenseIssued"
    />

    <FilePreviewDialog
      :open="attachmentPreviewVisible"
      :file="attachmentPreviewFile"
      :loading="attachmentPreviewPendingId != null"
      @update:open="handleAttachmentPreviewOpenChange"
      @download="handleDownloadAttachment"
    />

    <!-- 移动端快速驳回弹窗 -->
    <Dialog :open="quickRejectVisible" @update:open="handleQuickRejectOpenChange">
      <DialogContent size="full">
        <DialogHeader>
          <DialogTitle>驳回审批</DialogTitle>
          <DialogDescription>
            {{ quickRejectDescription }}请填写驳回理由，提交人将据此修改。
          </DialogDescription>
        </DialogHeader>

        <div class="space-y-4">
          <TextareaField
            id="quick-reject-reason"
            v-model="quickRejectReason"
            data-testid="quick-reject-reason"
            placeholder="请填写驳回理由"
            :rows="4"
            :maxlength="500"
            control-class="min-h-[44px]"
            :error="quickRejectReasonError"
            @update:model-value="quickRejectReasonError = ''"
          />
          <p class="text-sm text-muted-foreground text-right">
            {{ quickRejectReason.length }} / 500
          </p>
        </div>

        <ErrorState
          v-if="quickActionError"
          :variant="quickActionError.variant ?? 'error'"
          :title="quickActionError.title"
          :description="quickActionError.description"
        />

        <DialogFooter>
          <Button variant="ghost" :disabled="quickActionPending" @click="handleQuickRejectOpenChange(false)">
            取消
          </Button>
          <Button
            variant="default"
            data-testid="quick-reject-confirm-btn"
            :loading="quickRejectPendingId === quickRejectRow?.id"
            :disabled="quickActionPending || !quickRejectReason.trim()"
            @click="confirmQuickReject"
          >
            确定
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- 合同编辑弹窗 -->
    <ContractFormDialog
      v-model:open="contractEditVisible"
      :contract="editingContract"
      @success="handleContractEditSuccess"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, onUnmounted, ref, watch, type Component } from 'vue'
import { storeToRefs } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import {
  BellRing,
  Briefcase,
  Building2,
  Calendar,
  CheckCircle2,
  CircleCheck,
  CircleDot,
  Clock,
  Copy,
  ExternalLink,
  FilePlus2,
  FileText,
  GitBranch,
  Hash,
  Layers,
  MapPin,
  MessageSquare,
  Paperclip,
  ReceiptText,
  RefreshCw,
  ShieldCheck,
  Tag,
  User,
  Users,
  Wallet,
} from 'lucide-vue-next'
import { AmountText, CopyableText, DataTable, FileAttachment, FilePreviewDialog, MobileStatusDot, PersonAvatar, StatusBadge, TextareaField, TopBarTabs } from '@/components/crmwolf'
import type { ActionConfig, TableRowActionSet } from '@/components/crmwolf'
import { Badge } from '@/components/ui/badge'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import { Button } from '@/components/ui/button'
import {
  DetailFieldTable,
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailRecordMeta,
  DetailSheet,
  DetailSheetCanvas,
  DetailSheetContent,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetSkeleton,
  DetailSheetTitle,
  DetailSplitSheet,
  MobileDetailBar,
  ProgressDots,
  type DetailInfoItem,
  type SpecTableItem,
} from '@/components/ui/detail-sheet'
import { useDetailSplitFocus, leafSplitShape } from '@/composables/useDetailSplitFocus'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import ApprovalStatusBadge from '@/components/crmwolf/ApprovalStatusBadge.vue'
import MobileAttributeCard, { type MobileAttributeItem } from '@/components/crmwolf/MobileAttributeCard.vue'
import FileRecordRow from '@/components/crmwolf/FileRecordRow.vue'
import { formatFileSize } from '@/components/crmwolf/filePreview'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import ApprovalProgressCard from '@/components/ApprovalProgressCard.vue'
import { approvalRecordSteps } from '@/components/approvalRecordPresent'
import ApprovalEntityName from '@/components/ApprovalEntityName.vue'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import ContractFormDialog from '@/components/dialogs/ContractFormDialog.vue'
import InvoiceApplicationFormDialog from '@/components/dialogs/InvoiceApplicationFormDialog.vue'
import InvoiceMarkIssuedDialog from '@/components/dialogs/InvoiceMarkIssuedDialog.vue'
import InvoiceReissueCompleteDialog from '@/components/dialogs/InvoiceReissueCompleteDialog.vue'
import LicenseIssueDialog from '@/components/dialogs/LicenseIssueDialog.vue'
import InvoiceDetailSheet from '@/components/panels/InvoiceDetailSheet.vue'
import ContractDetailSheet from '@/components/panels/ContractDetailSheet.vue'
import PaymentRecordDetailSheet from '@/components/panels/PaymentRecordDetailSheet.vue'
import OpportunityDetailSheet from '@/components/panels/OpportunityDetailSheet.vue'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import type { ApprovalSourceContext } from '@/types/approvalSource'
import { useApprovalStore } from '@/stores/approval'
import { usePermissionStore } from '@/stores/permissions'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { formatCurrency, formatDateRelative } from '@/utils/format'
import { LICENSE_PERMANENT_TEXT } from '@/utils/licenseStatus'
import { serializeListQuery, withoutFilterFields } from '@/utils/listQuery'
import { getStatusOptions, getStatusPresentation } from '@/utils/statusPresentation'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import { buildApprovalInvoiceBillingFields, formatApprovalInvoiceBillingCopy, orderApprovalInvoiceBillingDisplay, type ApprovalInvoiceBillingField } from '@/utils/approvalInvoiceBilling'
import { createConfirmDialog } from '@/utils/confirmDialogImpl'
import { handleApiError } from '@/utils/errorHandler'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { customerDetailRoute } from '@/utils/customerRoutes'
import approvalGenericApi from '@/api/approvalGeneric'
import { type ListExportPayload } from '@/api/listExport'
import contractApi from '@/api/contract'
import invoiceApi, { type InvoiceApplicationResponse } from '@/api/invoice'
import productApi from '@/api/product'
import { ApprovalTabSchema, type EntityType, type ApprovalCcDetail, type ApprovalCustomerInfo, type ApprovalDetail, type ApprovalListItem, type ApprovalListQuery, type ApprovalTab } from '@/schemas/approvalGeneric'
import type { FileAttachmentItem } from '@/types/fileAttachment'
import type { DetailTone } from '@/components/ui/detail-sheet'
import { getAcquisitionSourceDisplayName } from '@/schemas/acquisition-source'
import { type ProductFilterOption } from '@/schemas/product'
import type { ContractResponse } from '@/api/contract'

type Tab = 'pending' | 'processed' | 'submitted' | 'cc'
type ApprovalSubjectLinkTarget = 'contract' | 'payment' | 'invoice' | 'opportunity' | 'customer'
interface ApprovalSubjectField {
  key: string
  label: string
  value: string | number | null | undefined
  type?: 'text' | 'copy' | 'amount' | 'status' | 'mono' | 'link'
  statusDomain?: 'licenseApplication'
  linkTarget?: ApprovalSubjectLinkTarget
  linkId?: number | string | null
  wide?: boolean
  emptyText?: string
}

// ==================== Stores ====================
usePageTitle()
const store = useApprovalStore()
const permissionStore = usePermissionStore()
const headerStore = useHeaderStore()
const { pendingCount, currentApprovalDetail } = storeToRefs(store)
const route = useRoute()
const router = useRouter()

const isMobile = useMobileViewport()
const approvalMobileFooterRef = ref<HTMLElement | null>(null)
const activeTab = ref<Tab>(ApprovalTabSchema.safeParse(route.query['tab']).data ?? 'pending')
const canExportApprovals = computed(() => permissionStore.hasPermission('approval:export') && activeTab.value !== 'cc')

interface ApprovalListExportContext {
  tab: ApprovalTab
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const currentApprovalListContext = (): ApprovalListExportContext => ({
  tab: activeTab.value,
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportApprovalFields } = useDataTableExport({
  request: (fields) => {
    const { tab, search, filters, sorts } = currentApprovalListContext()
    const payload: ListExportPayload<ApprovalTab> = { fields, tab, filters, sorts }
    if (search !== undefined) {
      payload.search = search
    }
    return approvalGenericApi.exportApprovals(payload)
  },
  fileName: () => buildDataTableExportFileName(
    '审批列表',
    tabs.value.find((tab) => tab.key === activeTab.value)?.label ?? '待我审批',
    new Date(),
  ),
})


const search = ref('')

watch(activeTab, () => {
  search.value = ''
}, { flush: 'sync' })
const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])

const page = ref<number>(1)
const pageSize = ref<number>(20)
const total = ref<number>(0)
const rows = ref<ApprovalListItem[]>([])
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref<number>(0)

// 列表加载状态（独立于 Sheet 详情加载）
const listLoading = ref<boolean>(false)
const loadingMore = ref<boolean>(false)

const sheetVisible = ref<boolean>(false)
const selectedApproval = ref<ApprovalListItem | null>(null)
const ccDetail = ref<ApprovalCcDetail | null>(null)
let ccDetailRequestId = 0
const ccDetailLoading = ref<boolean>(false)
const ccDetailError = ref<FeedbackError | null>(null)
const markIssuedDialogVisible = ref<boolean>(false)
const reissueCompleteDialogVisible = ref<boolean>(false)
const licenseIssueDialogVisible = ref<boolean>(false)
const triggerRowIndex = ref<number>(-1)
const focusedRowEl = ref<HTMLElement | null>(null)

const resubmitPendingId = ref<number | null>(null)
const remindPendingId = ref<number | null>(null)

const drillSurface = ref<HTMLElement | null>(null)
/**
 * 一级打开 › 二级并排：审批单是一级（留作左栏），来源单据是二级（右栏，只读、不再往下点）。
 * 路径两段：审批单（可点，回到审批正文）› 来源单据；与各单据 ApprovalSourceHeader 的 subjectLabel 同口径。
 */
interface ApprovalFocus {
  target: ApprovalSubjectLinkTarget
  id: string | number
}
const DRILL_SUBJECT_LABELS: Record<ApprovalSubjectLinkTarget, string> = {
  contract: '合同详情',
  payment: '回款详情',
  invoice: '发票详情',
  opportunity: '商机详情',
  customer: '客户详情',
}
const split = useDetailSplitFocus<ApprovalFocus>({
  shape: (current) => {
    const number = selectedApproval.value?.application_number?.trim()
    return leafSplitShape(number !== undefined && number !== '' ? `审批单 ${number}` : '审批详情', DRILL_SUBJECT_LABELS[current.target])
  },
})
const { splitMode, splitPath, splitDrilled, handleEscape: handleSheetEscape } = split
/** ≥1280 左右并排；768–1279 来源单据整屏替换（带路径抬头）；没下钻或手机为 single（手机沿用原地替换） */
const drillTarget = computed<ApprovalSubjectLinkTarget | null>(() => split.focus.value?.target ?? null)
const drillId = computed<number | string | null>(() => split.focus.value?.id ?? null)
const approvalSource = computed<ApprovalSourceContext | null>(() => {
  const approval = selectedApproval.value
  if (!approval) return null
  return {
    approvalLabel: `${businessTypeLabel(approval.business_type)}审批`,
    applicationNumber: approval.application_number,
  }
})


// 合同编辑弹窗状态
const contractEditVisible = ref<boolean>(false)
const editingContract = ref<ContractResponse | null>(null)
const contractLoading = ref<boolean>(false)
const invoiceEditDialogVisible = ref<boolean>(false)
const editingInvoiceApplication = ref<InvoiceApplicationResponse | null>(null)
const invoiceDetailSheetVisible = ref<boolean>(false)
const selectedInvoiceDetailId = ref<number | null>(null)

// 快速驳回弹窗
const quickRejectVisible = ref<boolean>(false)
const quickRejectReason = ref<string>('')
const quickRejectRow = ref<ApprovalListItem | null>(null)
const quickApprovePendingId = ref<number | null>(null)
const quickRejectPendingId = ref<number | null>(null)
const quickRejectReasonError = ref<string>('')
const quickActionError = ref<FeedbackError | null>(null)


const attachmentPreviewVisible = ref<boolean>(false)
const attachmentPreviewPendingId = ref<number | null>(null)
const attachmentPreviewRow = ref<ApprovalListItem | null>(null)
const attachmentPreviewUrl = ref<string>('')
const attachmentPreviewFromCc = ref<boolean>(false)

// ==================== 计算属性 ====================
const quickActionPending = computed<boolean>(() =>
  quickApprovePendingId.value !== null || quickRejectPendingId.value !== null
)
const quickRejectDescription = computed<string>(() => {
  const row = quickRejectRow.value
  if (!row) return ''
  return `确定驳回“${getApprovalSubjectLabel(row)}”吗？当前状态：审批中。`
})
const activeApprovalDetail = computed<ApprovalDetail | null>(() => {
  const selected = selectedApproval.value
  if (!selected) return null
  if (activeTab.value === 'cc') {
    return ccDetail.value?.id === selected.id ? ccDetail.value : null
  }
  const detail = currentApprovalDetail.value
  if (!detail) return null
  return detail.business_type === selected.business_type && detail.business_id === selected.business_id
    ? detail
    : null
})

const approvalEntityRouteId = (row: ApprovalListItem): number | string | null => {
  if (row.business_type !== 'OPPORTUNITY') return row.business_id
  return row.business_public_id ?? null
}

const requireApprovalEntityRouteId = (row: ApprovalListItem): number | string | null => {
  const entityId = approvalEntityRouteId(row)
  if (entityId === null) {
    toast.error('商机审批缺少对外ID，请刷新后重试')
  }
  return entityId
}

const selectedApprovalEntityId = computed<number | string | null>(() => {
  const selected = selectedApproval.value
  if (selected == null) return null
  return approvalEntityRouteId(selected)
})

const showInvoiceUploadFooter = computed<boolean>(() =>
  selectedApproval.value?.business_type === 'INVOICE' &&
  activeApprovalDetail.value?.business_type === 'INVOICE' &&
  activeApprovalDetail.value.status === 'APPROVED' &&
  (activeApprovalDetail.value.invoice_file_path == null || activeApprovalDetail.value.invoice_file_path.length === 0) &&
  permissionStore.hasPermission('invoice:mark_issued')
)

const showReissueCompleteFooter = computed<boolean>(() =>
  selectedApproval.value?.business_type === 'INVOICE_REISSUE' &&
  activeApprovalDetail.value?.business_type === 'INVOICE_REISSUE' &&
  activeApprovalDetail.value.status === 'APPROVED' &&
  entityDetailValue('status') !== 'COMPLETED' &&
  permissionStore.hasPermission('invoice:mark_issued')
)

const showLicenseIssueFooter = computed<boolean>(() =>
  selectedApproval.value?.business_type === 'LICENSE' &&
  activeApprovalDetail.value?.business_type === 'LICENSE' &&
  activeApprovalDetail.value.status === 'APPROVED' &&
  activeApprovalDetail.value.license_status !== 'ISSUED' &&
  permissionStore.hasPermission('license:issue')
)

const showBusinessActionFooter = computed<boolean>(() =>
  activeTab.value !== 'cc' && (showInvoiceUploadFooter.value || showReissueCompleteFooter.value || showLicenseIssueFooter.value)
)

const uploadFooterLabel = computed<string>(() =>
  showReissueCompleteFooter.value
    ? '上传重开发票'
    : showLicenseIssueFooter.value
      ? '发放授权'
      : '上传发票文件'
)

const uploadFooterAriaLabel = computed<string>(() =>
  showReissueCompleteFooter.value
    ? '上传红字发票和新发票，审批已通过'
    : showLicenseIssueFooter.value
      ? '发放授权，审批已通过'
      : '上传发票文件，审批已通过'
)

const businessActionTestId = computed<string>(() =>
  showReissueCompleteFooter.value
    ? 'complete-reissue-btn'
    : showLicenseIssueFooter.value
      ? 'issue-license-btn'
      : 'mark-issued-btn'
)

const businessActionIcon = computed<Component>(() =>
  showLicenseIssueFooter.value ? ShieldCheck : FilePlus2
)

// 抬头：标题是单据本身（合同名 / 商机名 / 回款的合同名…），和单据抽屉同一口径；
// 类型与关联客户进事实行；申请人、提交时间归字段表下面的记录信息行
const approvalHeroTitle = computed<string>(() => {
  const name = subjectName.value?.trim()
  if (name !== undefined && name !== '') return name
  return selectedApproval.value ? approvalSubjectTitle.value : '审批详情'
})
const approvalHeaderInitial = computed<string>(() => approvalHeroTitle.value.charAt(0) || '审')

// 无障碍标题沿用「类型审批」口径；可见标题由顶栏 DetailHero 承担
const approvalSheetTitle = computed<string>(() => {
  const selected = selectedApproval.value
  if (!selected) return '审批详情'
  const type = `${businessTypeLabel(selected.business_type)}审批`
  return activeTab.value === 'cc' ? `${selected.application_number || '-'} · ${type}` : type
})
// 事实行：类型 · 关联客户（客户名就是标题时不再重复，比如发票申请）
const approvalHeroFacts = computed<(string | null)[]>(() => {
  const selected = selectedApproval.value
  if (!selected) return []
  const customer = approvalCustomerInfo.value?.account_name.trim()
  return [
    businessTypeLabel(selected.business_type),
    customer !== undefined && customer !== '' && customer !== approvalHeroTitle.value ? customer : null,
  ]
})
// 单据信息标题的小图标片：对象语气与单据抽屉同一张表
const approvalSubjectIconByType: Partial<Record<EntityType, Component>> = {
  CONTRACT: FileText,
  CONTRACT_CHANGE: FileText,
  CONTRACT_REVOKE: FileText,
  OPPORTUNITY: Briefcase,
  PAYMENT: Wallet,
  INVOICE: ReceiptText,
  INVOICE_REISSUE: ReceiptText,
  LICENSE: ShieldCheck,
}
const approvalSubjectToneByType: Partial<Record<EntityType, DetailTone>> = {
  CONTRACT: 'neutral',
  CONTRACT_CHANGE: 'neutral',
  CONTRACT_REVOKE: 'neutral',
  OPPORTUNITY: 'success',
  PAYMENT: 'info',
  INVOICE: 'warning',
  INVOICE_REISSUE: 'warning',
  LICENSE: 'success',
}
const approvalSubjectIcon = computed<Component | undefined>(() => {
  const type = selectedApproval.value?.business_type
  return type === undefined ? undefined : approvalSubjectIconByType[type]
})
const approvalSubjectTone = computed<DetailTone | undefined>(() => {
  const type = selectedApproval.value?.business_type
  return type === undefined ? undefined : approvalSubjectToneByType[type]
})

const openUploadFooterDialog = (): void => {
  if (showReissueCompleteFooter.value) {
    reissueCompleteDialogVisible.value = true
    return
  }
  if (showLicenseIssueFooter.value) {
    licenseIssueDialogVisible.value = true
    return
  }
  markIssuedDialogVisible.value = true
}

const subjectNumber = computed<string>(() =>
  activeApprovalDetail.value?.application_number ?? selectedApproval.value?.application_number ?? '-'
)

const subjectName = computed<string | null | undefined>(() =>
  activeApprovalDetail.value?.entity_name ?? selectedApproval.value?.entity_name
)

const subjectAmount = computed<number | null | undefined>(() =>
  activeApprovalDetail.value?.entity_amount ?? selectedApproval.value?.entity_amount
)

const subjectActualPayerName = computed<string | null | undefined>(() =>
  activeApprovalDetail.value?.actual_payer_name ?? selectedApproval.value?.actual_payer_name
)

const approvalCustomerInfo = computed<ApprovalCustomerInfo | null>(() =>
  activeApprovalDetail.value?.customer_info ?? selectedApproval.value?.customer_info ?? null
)

const approvalSubjectTitle = computed<string>(() => {
  const type = selectedApproval.value?.business_type
  const map: Partial<Record<EntityType, string>> = {
    CONTRACT: '合同信息',
    CONTRACT_CHANGE: '合同变更审批',
    CONTRACT_REVOKE: '合同撤销审批',
    PAYMENT: '回款信息',
    INVOICE: '发票申请信息',
    INVOICE_REISSUE: '发票重开申请信息',
    LICENSE: '授权申请信息',
    OPPORTUNITY: '商机信息'
  }
  return type ? map[type] ?? '申请信息' : '申请信息'
})
const invoiceBillingType = computed<'INVOICE' | 'INVOICE_REISSUE' | null>(() => {
  const type = selectedApproval.value?.business_type
  return type === 'INVOICE' || type === 'INVOICE_REISSUE' ? type : null
})
const invoiceBillingFields = computed(() => {
  const type = invoiceBillingType.value
  const detail = activeApprovalDetail.value?.entity_detail
  return type && detail ? buildApprovalInvoiceBillingFields(type, detail) : []
})
const invoiceBillingDisplayFields = computed(() => {
  const type = invoiceBillingType.value
  return type ? orderApprovalInvoiceBillingDisplay(type, invoiceBillingFields.value) : []
})

// 开票信息：抬头名称 / 抬头类型是字段表的头两行，其余字段逐行点击复制；「复制全部」仍按字段定义顺序与标签。
const invoiceBillingTitleField = computed(() => invoiceBillingDisplayFields.value.find((field) => field.key === 'invoice_title_text'))
const invoiceBillingTitleTypeField = computed(() => invoiceBillingDisplayFields.value.find((field) => field.key === 'invoice_title_type'))
// 没改过的开票金额紧跟发票类型；其余沿用展示顺序（未改 → 已改 → 地址）
const invoiceBillingRowFields = computed<ApprovalInvoiceBillingField[]>(() => {
  const rows = invoiceBillingDisplayFields.value.filter((field) => field.key !== 'invoice_title_text' && field.key !== 'invoice_title_type')
  const amount = rows.find((field) => field.isAmount && !field.changed)
  if (amount === undefined) return rows
  const rest = rows.filter((field) => field !== amount)
  const anchor = rest.findIndex((field) => field.key === 'invoice_type' && !field.changed) + 1
  return [...rest.slice(0, anchor), amount, ...rest.slice(anchor)]
})
// 字段表的行：抬头、抬头类型在前，其余按展示顺序
const invoiceBillingAllFields = computed<ApprovalInvoiceBillingField[]>(() => [
  ...[invoiceBillingTitleField.value, invoiceBillingTitleTypeField.value].filter((field): field is ApprovalInvoiceBillingField => field !== undefined),
  ...invoiceBillingRowFields.value,
])
const invoiceBillingItems = computed<SpecTableItem[]>(() => invoiceBillingAllFields.value.map((field) => ({
  key: field.key,
  // 和发票抽屉同一个叫法；复制出去的文字仍是「发票抬头：…」
  label: field.key === 'invoice_title_text' ? '抬头' : field.label,
  value: field.displayValue !== '' ? field.displayValue : undefined,
  mono: isInvoiceBillingMono(field.key),
})))
const invoiceBillingGroupTitle = computed<string>(() => invoiceBillingType.value === 'INVOICE_REISSUE' ? '新开票信息' : '开票信息')
// 开票时要逐项抄走的长值用胶囊，抬头类型、发票类型这类短词只留行内复制
const invoiceBillingChipKeys: ReadonlySet<string> = new Set(['invoice_title_text', 'invoice_taxpayer_id', 'invoice_phone', 'invoice_bank_name', 'invoice_bank_account', 'invoice_address'])
// 税号 Toast 与客户 / 合同 / 发票抽屉同一套：label 统一为「税号」
const invoiceBillingCopyLabel = (field: ApprovalInvoiceBillingField): string =>
  field.key === 'invoice_taxpayer_id' ? '税号' : field.label

const licenseTypeLabel = (type?: string | null): string => {
  const map: Record<string, string> = {
    TRIAL: '试用版',
    OFFICIAL: '正式版',
    SUBSCRIPTION: '订阅',
    PERPETUAL: '买断'
  }
  return type == null ? '-' : (map[type] ?? type)
}


const paymentConfirmStatusLabel = (status?: string | null): string => {
  const map: Record<string, string> = {
    DRAFT: '草稿',
    PENDING: '待确认',
    CONFIRMED: '已确认',
    DISPUTED: '有争议'
  }
  return status == null ? '-' : (map[status] ?? status)
}


const contractStatusLabel = (status?: string | null): string => {
  const map: Record<string, string> = {
    DRAFT: '草稿',
    PENDING_REVIEW: '审批中',
    SIGNED: '已签署',
    EFFECTIVE: '已签署',
    EXPIRED: '已到期',
    TERMINATED: '已终止',
    REVOKED: '已撤销'
  }
  return status == null ? '-' : (map[status] ?? status)
}

const invoiceStatusLabel = (status?: string | null): string => {
  const map: Record<string, string> = {
    DRAFT: '草稿',
    PENDING_REVIEW: '审批中',
    APPROVED: '已通过',
    REJECTED: '已驳回',
    ISSUED: '已开票'
  }
  return status == null ? '-' : (map[status] ?? status)
}

const invoiceReissueStatusLabel = (status?: string | null): string => {
  const map: Record<string, string> = {
    DRAFT: '草稿',
    PENDING_REVIEW: '审批中',
    APPROVED: '待财务重开',
    REJECTED: '已驳回',
    COMPLETED: '已重开'
  }
  return status == null ? '-' : (map[status] ?? status)
}


const opportunityStatusLabel = (status?: number | string | null): string => {
  const map: Record<string, string> = {
    '0': '跟进中',
    '1': '已赢单',
    '2': '已输单'
  }
  return status == null ? '-' : (map[String(status)] ?? String(status))
}

const entityDetailValue = (key: string): string | number | null | undefined => {
  const detail = activeApprovalDetail.value?.entity_detail
  const value = detail?.[key]
  if (typeof value === 'string' || typeof value === 'number') return value
  if (value == null) return null
  return String(value)
}

/** 记录信息行的时间：和单据抽屉同一格式 YYYY-MM-DD HH:mm */
const formatDateTime = (value: string | null | undefined): string => {
  if (value === null || value === undefined || value === '') return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '-'
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

const formatDateValue = (value: string | number | null | undefined): string | null => {
  if (value == null || value === '') return null
  return String(value).split('T')[0] ?? String(value)
}

const hasFieldValue = (value: string | number | null | undefined): value is string | number => value != null && value !== ''

/** 审批中心的产品空值：任务与设计稿统一用「—」，页面其他空值仍为「-」 */
const PRODUCT_EMPTY_TEXT = '—'
const productValueClass = (row: ApprovalListItem): string => (hasFieldValue(row.product_name) ? 'font-medium text-foreground' : '')

const displayFieldValue = (value: string | number | null | undefined, emptyText = '-'): string => {
  if (!hasFieldValue(value)) return emptyText
  return String(value)
}

const getFileExtension = (fileNameOrPath?: string | null): string => {
  if (fileNameOrPath == null || fileNameOrPath === '') return ''
  return fileNameOrPath.toLowerCase().split('?')[0]?.split('.').pop() ?? ''
}

const getAttachmentFileName = (row: ApprovalListItem | null): string => {
  if (!row) return '审批附件'
  if (row.business_type === 'CONTRACT_CHANGE') {
    const name = row.attachment_name?.trim() ?? ''
    return name.length > 0 ? name : '合同变更附件'
  }
  if (row.business_type === 'CONTRACT_REVOKE') {
    const name = row.attachment_name?.trim() ?? ''
    return name.length > 0 ? name : '合同撤销凭证'
  }
  if (row.business_type === 'CONTRACT') {
    const configured = row.contract_file_name?.trim()
    if (configured != null && configured.length > 0) return configured
    const ext = getFileExtension(row.contract_file_path)
    return ext.length > 0 ? `合同附件.${ext}` : '合同附件'
  }
  if (row.business_type === 'INVOICE') {
    const ext = getFileExtension(row.invoice_file_path)
    const normalizedInvoiceNumber = row.invoice_number?.trim() ?? ''
    const prefix = normalizedInvoiceNumber.length > 0 ? normalizedInvoiceNumber : '发票文件'
    return ext.length > 0 ? `${prefix}.${ext}` : prefix
  }
  return '审批附件'
}

const hasAttachment = (row: ApprovalListItem): boolean =>
  row.has_attachment === true ||
  ((row.business_type === 'CONTRACT_CHANGE' || row.business_type === 'CONTRACT_REVOKE') && (row.attachment_name?.trim() ?? '').length > 0) ||
  (row.business_type === 'CONTRACT' && row.contract_file_path != null && row.contract_file_path.length > 0) ||
  (row.business_type === 'INVOICE' && row.invoice_file_path != null && row.invoice_file_path.length > 0)

const selectedAttachmentRow = computed<ApprovalListItem | null>(() => {
  const row = selectedApproval.value
  if (row?.business_type !== 'CONTRACT_CHANGE' && row?.business_type !== 'CONTRACT_REVOKE') return null
  const detail = activeApprovalDetail.value
  return {
    ...row,
    attachment_name: detail?.attachment_name ?? detail?.entity_detail?.attachment_name ?? row.attachment_name,
    attachment_size: detail?.attachment_size ?? detail?.entity_detail?.attachment_size ?? row.attachment_size,
    attachment_mime_type: detail?.attachment_mime_type ?? detail?.entity_detail?.attachment_mime_type ?? row.attachment_mime_type
  }
})

const contractChangeFiles = computed<FileAttachmentItem[]>(() => {
  const row = selectedAttachmentRow.value
  if (row === null || !hasAttachment(row)) return []
  const file: FileAttachmentItem = {
    id: row.business_id,
    name: getAttachmentFileName(row)
  }
  if (row.attachment_size != null) file.size = row.attachment_size
  if (row.attachment_mime_type != null) file.mimeType = row.attachment_mime_type
  return [file]
})

const attachmentPreviewFile = computed<FileAttachmentItem | null>(() => {
  const row = attachmentPreviewRow.value
  if (!row) return null
  return { id: row.id, name: getAttachmentFileName(row), url: attachmentPreviewUrl.value }
})

const revokeAttachmentPreviewUrl = (): void => {
  if (attachmentPreviewUrl.value.length > 0) {
    window.URL.revokeObjectURL(attachmentPreviewUrl.value)
    attachmentPreviewUrl.value = ''
  }
}

const closeAttachmentPreview = (): void => {
  attachmentPreviewVisible.value = false
  attachmentPreviewRow.value = null
  revokeAttachmentPreviewUrl()
}

const handleAttachmentPreviewOpenChange = (open: boolean): void => {
  if (open) {
    attachmentPreviewVisible.value = true
    return
  }
  closeAttachmentPreview()
}

const approvalSubjectFields = computed<ApprovalSubjectField[]>(() => {
  const selected = selectedApproval.value
  if (!selected) return []
  const customer = approvalCustomerInfo.value
  const customerField: ApprovalSubjectField = { key: 'customer_name', label: '关联客户', value: customer?.account_name, type: 'link', linkTarget: 'customer', linkId: customer?.id ?? null }
  const detail = (key: string): string | number | null => entityDetailValue(key) ?? null
  const entityDetail = activeApprovalDetail.value?.entity_detail

  // 产品与列表同源：详情响应的 product_name 优先，其次列表行
  const productField: ApprovalSubjectField = {
    key: 'product',
    label: '产品',
    value: activeApprovalDetail.value?.product_name ?? selected.product_name ?? null,
    emptyText: PRODUCT_EMPTY_TEXT
  }
  switch (selected.business_type) {
    case 'CONTRACT_CHANGE': {
      const item = (entityDetail?.change_items ?? activeApprovalDetail.value?.change_items ?? selected.change_items)?.[0]
      return [
        productField,
        { key: 'contract', label: '关联合同', value: entityDetail?.contract_name ?? subjectName.value, type: 'link', linkTarget: 'contract', linkId: entityDetail?.contract_id ?? null },
        { key: 'old_amount', label: '原合同金额', value: item?.old_value ?? null, type: 'amount' },
        { key: 'new_amount', label: '变更后金额', value: item?.new_value ?? selected.entity_amount ?? null, type: 'amount' },
        { key: 'reason', label: '变更原因', value: entityDetail?.reason ?? activeApprovalDetail.value?.reason ?? selected.reason ?? null, wide: true }
      ]
    }
    case 'CONTRACT_REVOKE': {
      const snapshot = entityDetail?.fulfillment_snapshot ?? activeApprovalDetail.value?.fulfillment_snapshot ?? selected.fulfillment_snapshot
      const snapshotSummary = snapshot != null
        ? `回款 ${snapshot.payment_record_count} · 发票 ${snapshot.invoice_count} · 授权 ${snapshot.license_count} · 变更中 ${snapshot.pending_change_count} · 待作废计划 ${snapshot.pending_payment_plan_count}`
        : '无履约记录'
      return [
        { key: 'contract_number', label: '合同编号', value: detail('contract_number') ?? subjectNumber.value, type: 'copy' },
        productField,
        { key: 'contract', label: '关联合同', value: entityDetail?.contract_name ?? subjectName.value, type: 'link', linkTarget: 'contract', linkId: entityDetail?.contract_id ?? null },
        customerField,
        { key: 'amount', label: '合同金额', value: detail('total_amount') ?? subjectAmount.value, type: 'amount' },
        { key: 'fulfillment', label: '履约状态快照', value: snapshotSummary, wide: true },
        { key: 'reason', label: '撤销原因', value: entityDetail?.reason ?? activeApprovalDetail.value?.reason ?? selected.reason ?? null, wide: true }
      ]
    }
    case 'CONTRACT': return [
      { key: 'number', label: '合同编号', value: detail('contract_number') ?? subjectNumber.value, type: 'copy' },
      { key: 'name', label: '合同名称', value: detail('contract_name') ?? subjectName.value }, productField, customerField,
      { key: 'amount', label: '合同金额', value: detail('total_amount') ?? subjectAmount.value, type: 'amount' },
      { key: 'status', label: '合同状态', value: contractStatusLabel(detail('status')?.toString()), type: 'status' },
    ]
    case 'PAYMENT': return [
      productField,
      { key: 'number', label: '回款编号', value: detail('record_number') ?? subjectNumber.value, type: 'copy' },
      { key: 'amount', label: '回款金额', value: detail('actual_amount') ?? subjectAmount.value, type: 'amount' },
      { key: 'payer', label: '实际付款方', value: detail('actual_payer_name') ?? subjectActualPayerName.value },
      { key: 'payment_date', label: '回款日期', value: formatDateValue(detail('payment_date')) },
      { key: 'contract', label: '关联合同', value: detail('contract_name') ?? subjectName.value, type: 'link', linkTarget: 'contract', linkId: detail('contract_id') as number | null },
      { key: 'opportunity', label: '关联商机', value: detail('opportunity_name'), type: 'link', linkTarget: 'opportunity', linkId: detail('opportunity_public_id') },
      { key: 'confirm_status', label: '确认状态', value: paymentConfirmStatusLabel(detail('confirmation_status')?.toString()), type: 'status' },
    ]
    case 'INVOICE': return [
      productField,
      { key: 'number', label: '申请编号', value: detail('application_number') ?? subjectNumber.value, type: 'copy' },
      customerField,
      { key: 'amount', label: '开票金额', value: detail('invoice_amount') ?? subjectAmount.value, type: 'amount' },
      { key: 'status', label: '发票状态', value: invoiceStatusLabel(detail('status')?.toString()), type: 'status' },
    ]
    case 'INVOICE_REISSUE': return [
      productField,
      { key: 'number', label: '重开申请编号', value: detail('application_number') ?? subjectNumber.value, type: 'copy' },
      { key: 'original_number', label: '原发票申请', value: detail('original_invoice_application_number'), type: 'link', linkTarget: 'invoice', linkId: getOriginalInvoiceApplicationId(selected) },
      { key: 'reason', label: '重开原因', value: detail('reason') },
      customerField,
      { key: 'status', label: '重开状态', value: invoiceReissueStatusLabel(detail('status')?.toString()), type: 'status' },
    ]
    case 'LICENSE': return [
      productField,
      { key: 'number', label: '申请编号', value: detail('application_number') ?? subjectNumber.value, type: 'copy' },
      { key: 'type', label: '授权类型', value: licenseTypeLabel(detail('license_type')?.toString()) },
      { key: 'status', label: '签发状态', value: activeApprovalDetail.value?.license_status ?? selected.license_status, type: 'status', statusDomain: 'licenseApplication' }, customerField,
      { key: 'deployment', label: '部署名称', value: detail('deployment_name') },
      { key: 'users', label: '使用人数', value: detail('authorized_users') },
      { key: 'expiry', label: '到期时间', value: entityDetail?.['is_permanent'] === true ? LICENSE_PERMANENT_TEXT : formatDateValue(detail('expiry_date')) },
    ]
    case 'OPPORTUNITY': return [
      { key: 'number', label: '商机编号', value: detail('opportunity_number') ?? subjectNumber.value, type: 'copy' },
      { key: 'name', label: '商机名称', value: detail('opportunity_name') ?? subjectName.value }, customerField,
      productField,
      { key: 'amount', label: '预计金额', value: detail('total_amount') ?? subjectAmount.value, type: 'amount' },
      { key: 'stage', label: '当前阶段', value: detail('stage_name') },
      { key: 'status', label: '商机状态', value: opportunityStatusLabel(detail('status')?.toString()), type: 'status' },
    ]
    default: return []
  }
})

const approvalSubjectIconMap: Record<string, Component> = {
  contract: FileText,
  contract_number: Hash,
  old_amount: Wallet,
  new_amount: Wallet,
  reason: MessageSquare,
  fulfillment: FileText,
  number: Hash,
  name: FileText,
  customer_name: Building2,
  amount: Wallet,
  status: CheckCircle2,
  payer: User,
  payment_date: Calendar,
  opportunity: FileText,
  confirm_status: CheckCircle2,
  original_number: Hash,
  type: Layers,
  deployment: FileText,
  users: Users,
  expiry: Calendar,
  product: Layers,
  stage: GitBranch,
}

const isInvoiceBillingMono = (key: string): boolean =>
  key === 'invoice_taxpayer_id' || key === 'invoice_bank_account'

const needsApprovalSubjectSlot = (field: ApprovalSubjectField): boolean =>
  (field.type === 'copy' && hasFieldValue(field.value)) ||
  (field.type === 'link' && hasFieldDrilldown(field)) ||
  field.type === 'amount' ||
  Boolean(field.statusDomain) ||
  field.type === 'status' ||
  field.emptyText !== undefined

const approvalSubjectSlotFields = computed<ApprovalSubjectField[]>(() =>
  approvalSubjectFields.value.filter(needsApprovalSubjectSlot),
)

// 桌面信息条：按单据类型取最常被问的短字段（长文本不进信息条）；其余字段进「单据信息」，
// 关联客户由「关联客户」分组承担，不重复。
const approvalStripKeys: Partial<Record<EntityType, string[]>> = {
  CONTRACT_CHANGE: ['old_amount', 'new_amount', 'contract'],
  CONTRACT_REVOKE: ['contract_number', 'amount', 'customer_name', 'contract'],
  CONTRACT: ['number', 'amount', 'status', 'customer_name'],
  PAYMENT: ['number', 'amount', 'payment_date', 'confirm_status'],
  INVOICE: ['number', 'customer_name', 'amount', 'status'],
  INVOICE_REISSUE: ['number', 'original_number', 'customer_name', 'status'],
  LICENSE: ['number', 'type', 'status', 'expiry'],
  OPPORTUNITY: ['number', 'amount', 'stage', 'status'],
}
const approvalStripFields = computed<ApprovalSubjectField[]>(() => {
  const selected = selectedApproval.value
  const keys = selected === null ? undefined : approvalStripKeys[selected.business_type]
  return (keys ?? [])
    .map((key) => approvalSubjectFields.value.find((field) => field.key === key))
    .filter((field): field is ApprovalSubjectField => field !== undefined)
})
const approvalSpecFields = computed<ApprovalSubjectField[]>(() => {
  const stripKeys = new Set(approvalStripFields.value.map((field) => field.key))
  return approvalSubjectFields.value.filter((field) => field.key !== 'customer_name' && !stripKeys.has(field.key))
})
// 金额直接用格子自己的字号写（不套 AmountText 的等宽小字），其余能点的编号、单据和状态徽标走插槽
const approvalStripSlotFields = computed<ApprovalSubjectField[]>(() =>
  approvalStripFields.value.filter((field) => field.type !== 'amount' && needsApprovalSubjectSlot(field)),
)
const approvalInfoItems = computed<DetailInfoItem[]>(() => approvalStripFields.value.map((field) => ({
  key: field.key,
  label: field.label,
  value: field.type === 'amount' && hasFieldValue(field.value) ? formatCurrency(field.value) : displayFieldValue(field.value),
  // 要审的金额用警示色；变更前的原金额只作对照，保持正文色
  tone: field.type === 'amount' && field.key !== 'old_amount' ? 'warning' : undefined,
  // 名称类字段在格内截断，悬停看全称
  tooltip: field.type === 'link' ? displayFieldValue(field.value) : undefined,
})))
// 变更原因、撤销原因、履约状态快照这类长句独占一行
const approvalSpecItems = computed<SpecTableItem[]>(() => approvalSpecFields.value.map((field) => ({
  key: field.key,
  label: field.label,
  wide: field.wide,
})))

const approvalSubjectMobileItems = computed<MobileAttributeItem[]>(() =>
  approvalSubjectFields.value.map((field) => ({
    key: field.key,
    label: field.label,
    value: field.value,
    icon: approvalSubjectIconMap[field.key] ?? FileText,
    wide: field.wide,
    numeric: field.type === 'amount',
    mono: field.type === 'copy' || field.type === 'mono',
    empty: field.key === 'product' ? false : field.statusDomain ? field.value == null || field.value === '' : !hasFieldValue(field.value),
  })),
)

const approvalCustomerMobileItems = computed<MobileAttributeItem[]>(() => {
  const info = approvalCustomerInfo.value
  if (!info) return []
  return [
    { key: 'account_name', label: '客户名称', value: info.account_name, icon: Building2, empty: !hasFieldValue(info.account_name) },
    { key: 'detail_link', label: '客户详情', value: '查看客户详情', icon: ExternalLink, empty: false },
    { key: 'city', label: '所在城市', value: info.city, icon: MapPin },
    { key: 'industry', label: '所属行业', value: info.industry, icon: Briefcase },
    { key: 'source', label: '客户来源', value: getAcquisitionSourceDisplayName(info), icon: Tag },
    { key: 'status', label: '客户状态', value: customerStatusLabel(info.status), icon: CircleDot },
  ]
})

// 关联客户的字段表：客户名（品牌链接，右栏打开客户）+ 四个快照属性；行业只显示名称（与客户抽屉一致，字典里没有的行业写 -）
const approvalCustomerItems = computed<SpecTableItem[]>(() => {
  const info = approvalCustomerInfo.value
  if (!info) return []
  return [
    { key: 'account_name', label: '客户名称' },
    { key: 'city', label: '所在城市', value: info.city },
    { key: 'industry', label: '所属行业', value: info.industry_info?.name ?? '-' },
    { key: 'source', label: '客户来源', value: getAcquisitionSourceDisplayName(info) },
    { key: 'status', label: '客户状态', value: customerStatusLabel(info.status) },
  ]
})

const contractChangeFilesTitle = computed<string>(() =>
  selectedApproval.value?.business_type === 'CONTRACT_REVOKE' ? '撤销凭证' : '变更附件'
)

// ==================== ContextTabs 配置 ====================
const tabs = computed(() => {
  const pendingTab: { key: string; label: string; badge?: number } = { key: 'pending', label: '待我审批' }
  if (pendingCount.value > 0) pendingTab.badge = pendingCount.value
  return [
    pendingTab,
    { key: 'processed', label: '我已处理' },
    { key: 'submitted', label: '我提交的' },
    { key: 'cc', label: '抄送我' }
  ]
})

const effectiveFilters = computed(() => activeTab.value === 'pending'
  ? withoutFilterFields(activeFilters.value, ['status'])
  : activeFilters.value
)

// ==================== 列表字段注册表 ====================
const approvalBusinessTypeOptions = [
  { value: 'PAYMENT', label: '回款' },
  { value: 'INVOICE', label: '发票' },
  { value: 'INVOICE_REISSUE', label: '发票重开' },
  { value: 'CONTRACT', label: '合同' },
  { value: 'CONTRACT_CHANGE', label: '合同变更' },
  { value: 'CONTRACT_REVOKE', label: '合同撤销' },
  { value: 'LICENSE', label: '授权' },
  { value: 'OPPORTUNITY', label: '商机' }
]
const approvalStatusOptions = getStatusOptions('approval')

const fields: ListFieldDefinition[] = [
  { key: 'application_number', label: '单号', type: 'text', column: { width: '170px', fixed: 'left' }, filter: true },
  { key: 'business_type', label: '类型', type: 'enum', options: approvalBusinessTypeOptions, column: { width: '100px', align: 'center' }, filter: { label: '单据类型' } },
  { key: 'entity_name', label: '实体', type: 'text', column: { width: '150px' }, filter: true },
  { key: 'product_name', label: '产品', type: 'enum', column: { width: '120px' }, filter: { label: '产品' } },
  { key: 'entity_amount', label: '金额', type: 'number', column: { width: '120px', align: 'right' }, filter: true },
  { key: 'submitter_name', label: '提交人', type: 'text', column: { width: '100px' }, filter: true },
  { key: 'created_time', label: '提交时间', type: 'date', column: { width: '130px' }, filter: true },
  { key: 'status', label: '状态', type: 'enum', options: approvalStatusOptions, column: { width: '110px', align: 'center' }, filter: { label: '审批状态' } },
  { key: 'overdue_hours', label: '超时', type: 'number', column: { width: '110px', align: 'center' } }
]

const ccFields: ListFieldDefinition[] = [
  { key: 'application_number', label: '单号', type: 'text', column: { width: '180px', fixed: 'left' }, filter: true },
  { key: 'business_type', label: '单据类型', type: 'enum', options: approvalBusinessTypeOptions, column: { width: '110px', align: 'center' }, filter: { label: '单据类型' } },
  { key: 'product_name', label: '产品', type: 'enum', column: { width: '120px' }, filter: { label: '产品' } },
  { key: 'submitter_name', label: '提交人', type: 'text', column: { width: '120px' }, filter: true },
  { key: 'cc_node_name', label: '抄送节点', type: 'text', column: { width: '150px' } },
  { key: 'status', label: '当前状态', type: 'enum', options: approvalStatusOptions, column: { width: '120px', align: 'center' }, filter: { label: '当前状态' } },
  { key: 'cc_time', label: '抄送时间', type: 'date', column: { width: '150px' } }
]

const productFilterOptions = ref<ProductFilterOption[]>([])
// 产品筛选选项在运行时注入；注册表保持静态对象字面量（前后端契约测试按源码解析 fields）
const activeFields = computed<ListFieldDefinition[]>(() => {
  const base = activeTab.value === 'cc' ? ccFields : fields
  return base.map((field) => (field.key === 'product_name' ? { ...field, options: productFilterOptions.value } : field))
})
const loadProductFilterOptions = async (): Promise<void> => {
  try {
    productFilterOptions.value = await productApi.listFilterOptions()
  } catch {
    productFilterOptions.value = []
  }
}

onUnmounted(() => {
  headerStore.clear()
})

useTopBarRegistration({
  tabs,
  activeTab: () => activeTab.value
})

watch(() => headerStore.activeTab, (tab): void => {
  const parsed = ApprovalTabSchema.safeParse(tab)
  if (!parsed.success || parsed.data === activeTab.value) return
  if (activeTab.value === 'cc') clearCcDeepLink(parsed.data)
  activeTab.value = parsed.data
})

// ===== 方法 =====
const businessTypeLabel = (t: EntityType): string => {
  const map: Record<EntityType, string> = {
    PAYMENT: '回款',
    INVOICE: '发票',
    INVOICE_REISSUE: '发票重开',
    CONTRACT: '合同',
    CONTRACT_CHANGE: '合同变更',
    CONTRACT_REVOKE: '合同撤销',
    LICENSE: '授权',
    OPPORTUNITY: '商机'
  }
  return map[t] ?? t
}

const getApprovalSubjectLabel = (row: ApprovalListItem): string => {
  const type = businessTypeLabel(row.business_type)
  const number = row.application_number?.trim()
  const name = row.entity_name?.trim()
  const subject = name !== undefined && name.length > 0 && number !== undefined && number.length > 0
    ? `${number} · ${name}`
    : name !== undefined && name.length > 0
      ? name
      : number !== undefined && number.length > 0
        ? number
        : `#${row.business_id}`
  return `${type}审批单 ${subject}`
}

const isAxiosStatus = (error: unknown, code: number): boolean => {
  const response = (error as { response?: { status?: number } } | null)?.response
  return response?.status === code
}

const customerStatusLabel = (status?: number | null): string => {
  const map: Record<number, string> = {
    0: '跟进中',
    1: '已成交',
    2: '已流失',
    3: '非激活'
  }
  return status == null ? '-' : (map[status] ?? String(status))
}

const fetchList = async (options?: { append?: boolean }): Promise<boolean> => {
  const append = options?.append === true
  const requestId = ++listRequestId.value
  if (append) {
    loadingMore.value = true
  } else {
    loadError.value = null
    listLoading.value = true
    loadingMore.value = false
  }
  try {
    const effectiveFilters = activeTab.value === 'pending'
      ? withoutFilterFields(activeFilters.value, ['status'])
      : activeFilters.value
    const query: ApprovalListQuery = {
      tab: activeTab.value,
      page: page.value,
      page_size: pageSize.value,
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...serializeListQuery({ filters: effectiveFilters, sorts: activeSorts.value })
    }
    const res = await store.fetchList(query)
    if (requestId !== listRequestId.value) return false
    if (append) {
      const existingIds = new Set(rows.value.map((item) => item.id))
      const appended = res.items.filter((item) => !existingIds.has(item.id))
      rows.value = [...rows.value, ...appended]
    } else {
      rows.value = res.items
    }
    total.value = res.total
    return true
  } catch (err) {
    if (requestId !== listRequestId.value) return false
    if (append) {
      page.value = Math.max(1, page.value - 1)
      handleApiError(err, '加载更多审批')
    } else {
      loadError.value = toFeedbackError(err, '审批中心')
    }
    return false
  } finally {
    if (requestId === listRequestId.value) {
      if (append) {
        loadingMore.value = false
      } else {
        listLoading.value = false
      }
    }
  }
}

const refreshListAfterMutation = (): Promise<boolean> => {
  if (isMobile.value) {
    page.value = 1
  }
  return fetchList()
}

const handleLoadMore = (): void => {
  if (!isMobile.value || listLoading.value || loadingMore.value) return
  if (rows.value.length >= total.value) return
  page.value += 1
  void fetchList({ append: true })
}
const reload = (): void => {
  fetchList()
}

const handleFilterApply = (filters: ListFilterCondition[]): void => {
  activeFilters.value = filters
  page.value = 1
  fetchList()
}

const handleFilterReset = (): void => {
  activeFilters.value = []
  page.value = 1
  fetchList()
}

const handleSearchApply = (value: string): void => {
  search.value = value.trim()
  page.value = 1
  void fetchList()
}

const handleSearchClear = (): void => {
  search.value = ''
  page.value = 1
  void fetchList()
}

const handleSortApply = (sorts: ListSortCondition[]): void => {
  activeSorts.value = sorts
  page.value = 1
  fetchList()
}

const handleSortReset = (): void => {
  activeSorts.value = []
  page.value = 1
  fetchList()
}

const copyText = async (value: string, successMessage: string): Promise<void> => {
  try {
    if (typeof navigator?.clipboard?.writeText === 'function') {
      await navigator.clipboard.writeText(value)
    } else {
      const textarea = document.createElement('textarea')
      textarea.value = value
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      try {
        textarea.select()
        if (!document.execCommand('copy')) throw new Error('Clipboard copy rejected')
      } finally {
        textarea.remove()
      }
    }
    toast.success(successMessage)
  } catch {
    toast.error('复制失败，请手动选择内容复制')
  }
}

const copyInvoiceBillingField = (field: ApprovalInvoiceBillingField): Promise<void> =>
  copyText(field.copyValue, `已复制${field.label}`)
const copyAllInvoiceBilling = (): Promise<void> | undefined => {
  if (invoiceBillingFields.value.length === 0) return
  return copyText(formatApprovalInvoiceBillingCopy(invoiceBillingFields.value), '已复制全部开票信息')
}

// 抽屉关掉后焦点回到「行」本身（tr 带 tabindex=-1，焦点环画在整行），不回到行里那个隐藏的
// 「查看…详情」按钮——否则它按 focus-visible 露出来，单号格里会多出一枚文字按钮。
const getVisibleDetailTriggers = (): HTMLElement[] => {
  const desktopTriggers = Array.from(document.querySelectorAll<HTMLElement>(
    'table.data-table tbody tr.data-table-row'
  ))
  const desktopTable = document.querySelector<HTMLTableElement>('table.data-table')
  const desktopVisible = desktopTable === null
    || typeof window === 'undefined'
    || window.getComputedStyle(desktopTable).display !== 'none'
  if (desktopVisible && desktopTriggers.length > 0) return desktopTriggers
  return Array.from(document.querySelectorAll<HTMLElement>(
    '.data-table-mobile-list .data-table-mobile-detail-trigger'
  ))
}

const getDetailTrigger = (index: number): HTMLElement | null => {
  const triggers = getVisibleDetailTriggers()
  return triggers[index] ?? triggers[Math.min(Math.max(index, 0), triggers.length - 1)] ?? null
}
const openDrilldown = (target: ApprovalSubjectLinkTarget, id: string | number): void => {
  if (!sheetVisible.value || !selectedApproval.value || id === '') return
  split.openFocus({ target, id })
  void nextTick(() => {
    drillSurface.value?.querySelector<HTMLElement>('[data-testid="approval-source-back-top"]')?.focus({ preventScroll: true })
  })
}

const hasFieldDrilldown = (field: ApprovalSubjectField): boolean =>
  field.linkTarget !== undefined && field.linkId !== undefined && field.linkId !== null && field.linkId !== ''

const openFieldDrilldown = (field: ApprovalSubjectField): void => {
  if (field.linkTarget === undefined || field.linkId === undefined || field.linkId === null) return
  openDrilldown(field.linkTarget, field.linkId)
}

/** 来源单据关掉：抽屉还开着就把焦点还给打开它的那一行；抽屉正在关则只清状态（焦点由抽屉自己的收尾处理） */
const closeDrilldown = (): void => {
  if (sheetVisible.value) {
    void split.closeFocus()
    return
  }
  split.focus.value = null
}

const handleDrillVisibleChange = (visible: boolean): void => {
  if (!visible) closeDrilldown()
}

watch([sheetVisible, (): number | undefined => selectedApproval.value?.id], (): void => {
  split.focus.value = null
})

const fetchCcDetail = async (approvalId: number, fromLink = false): Promise<void> => {
  const requestId = ++ccDetailRequestId
  ccDetail.value = null
  ccDetailError.value = null
  ccDetailLoading.value = true
  try {
    const detail = await approvalGenericApi.getApprovalCcDetail(approvalId)
    if (requestId !== ccDetailRequestId || activeTab.value !== 'cc') return
    ccDetail.value = detail
    if (fromLink) {
      selectedApproval.value = detail
      triggerRowIndex.value = rows.value.findIndex(row => row.id === approvalId)
      focusedRowEl.value = triggerRowIndex.value >= 0 ? getDetailTrigger(triggerRowIndex.value) : null
      sheetVisible.value = true
    }
  } catch (error) {
    if (requestId !== ccDetailRequestId) return
    ccDetailError.value = toFeedbackError(error, '获取抄送审批详情')
    handleApiError(error, '获取抄送审批详情')
  } finally {
    if (requestId === ccDetailRequestId) ccDetailLoading.value = false
  }
}

const openDetail = (row: ApprovalListItem, index?: number): void => {
  const rowIndex = index ?? rows.value.findIndex(r => r.id === row.id)
  selectedApproval.value = row
  triggerRowIndex.value = rowIndex
  focusedRowEl.value = getDetailTrigger(rowIndex)
  store.clearDetail()
  if (activeTab.value === 'cc') void fetchCcDetail(row.id)
  sheetVisible.value = true
}
const clearCcDeepLink = (nextTab?: string): void => {
  if (route.query['approval_id'] === undefined && nextTab === undefined) return
  void router.replace({
    query: {
      ...route.query,
      ...(nextTab === undefined ? {} : { tab: nextTab }),
      approval_id: undefined,
    },
  })
}

watch(sheetVisible, (open): void => {
  if (!open) {
    resetCcDetail()
    void nextTick(() => { if (!sheetVisible.value) onSheetClosed() })
  }
})

const restoreListFocus = (event: Event): void => {
  event.preventDefault()
  getDetailTrigger(triggerRowIndex.value)?.focus({ preventScroll: true })
}

const onSheetClosed = (): void => {
  closeDrilldown()
  const target = focusedRowEl.value?.isConnected === true ? focusedRowEl.value : getDetailTrigger(triggerRowIndex.value)
  target?.focus({ preventScroll: true })
  selectedApproval.value = null
  if (!ccDetailLoading.value) resetCcDetail()
  attachmentPreviewFromCc.value = false
  store.clearDetail()
  clearCcDeepLink()
  markIssuedDialogVisible.value = false
  reissueCompleteDialogVisible.value = false
  licenseIssueDialogVisible.value = false
}

const onApprovalActionDone = async (): Promise<void> => {
  if (activeTab.value === 'cc') return
  sheetVisible.value = false
  const refreshed = await refreshListAfterMutation()
  if (!refreshed) toast.warning('审批操作已提交，但列表刷新失败，请稍后重试。')
}

const handleInvoiceFileUploaded = async (): Promise<void> => {
  markIssuedDialogVisible.value = false
  sheetVisible.value = false
  const refreshed = await refreshListAfterMutation()
  if (!refreshed) {
    toast.warning('发票操作已完成，但审批列表刷新失败，请稍后重试。')
  }
}

const handleInvoiceReissueCompleted = async (): Promise<void> => {
  reissueCompleteDialogVisible.value = false
  sheetVisible.value = false
  const refreshed = await refreshListAfterMutation()
  if (!refreshed) {
    toast.warning('发票重开已完成，但审批列表刷新失败，请稍后重试。')
  }
}

const handleLicenseIssued = async (): Promise<void> => {
  licenseIssueDialogVisible.value = false
  sheetVisible.value = false
  const refreshed = await refreshListAfterMutation()
  if (!refreshed) {
    toast.warning('授权发放已完成，但审批列表刷新失败，请稍后重试。')
  }
}

// 条4：REJECTED 行修改并重新提交。
// 合同、发票在审批中心内打开既有编辑弹窗；其他业务仍进入对应业务页面处理。
const handleResubmit = async (row: ApprovalListItem): Promise<void> => {
  if (row.business_type === 'CONTRACT_CHANGE' || row.business_type === 'CONTRACT_REVOKE') return
  resubmitPendingId.value = row.id
  try {
    if (row.business_type === 'CONTRACT') {
      contractLoading.value = true
      try {
        const contract = await contractApi.getContract(row.business_id)
        editingContract.value = contract
        contractEditVisible.value = true
      } catch {
        toast.error('获取合同信息失败')
      } finally {
        contractLoading.value = false
      }
      return
    }

    if (row.business_type === 'INVOICE') {
      try {
        editingInvoiceApplication.value = await invoiceApi.getInvoiceApplication(row.business_id)
        invoiceEditDialogVisible.value = true
      } catch (error: unknown) {
        handleApiError(error, '获取发票申请')
      }
      return
    }

    if (row.business_type === 'INVOICE_REISSUE') {
      const originalInvoiceApplicationId = getOriginalInvoiceApplicationId(row)
      if (originalInvoiceApplicationId === null) {
        toast.error('未找到原发票申请，无法修改重开申请')
        return
      }
      selectedInvoiceDetailId.value = originalInvoiceApplicationId
      invoiceDetailSheetVisible.value = true
      return
    }

    const confirmed = await createConfirmDialog({
      title: '修改并重新提交',
      message: `将跳转到 ${businessTypeLabel(row.business_type)} 编辑页修改后重新提交审批。是否继续？`,
      confirmText: '确定',
      cancelText: '取消',
      variant: 'default'
    })
    if (!confirmed) return
    // 跳转到对应实体编辑页
    const route: Record<Exclude<EntityType, 'CONTRACT' | 'CONTRACT_CHANGE' | 'CONTRACT_REVOKE' | 'INVOICE' | 'INVOICE_REISSUE'>, string | ReturnType<typeof customerDetailRoute>> = {
      // 回款无独立编辑页（/payments 为列表页）：跳列表页 + info 提示，
      // 保证不白屏/不断旅程；用户在列表内修改后重新提交审批。
      PAYMENT: `/payments`,
      // License 申请在客户详情页的 License 管理 Tab 编辑
      LICENSE: row.customer_info?.id !== undefined
        ? customerDetailRoute(row.customer_info.id, { tab: 'license-management' })
        : '/customers',
      OPPORTUNITY: row.business_public_id !== undefined && row.business_public_id !== null
        ? `/opportunities?opportunityId=${row.business_public_id}`
        : '/opportunities'
    }
    const target = route[row.business_type as Exclude<EntityType, 'CONTRACT' | 'CONTRACT_CHANGE' | 'CONTRACT_REVOKE' | 'INVOICE' | 'INVOICE_REISSUE'>]
    await router.push(target)
    // PAYMENT 目标是列表页，无法直接进入驳回回款的编辑入口——补 info 引导，
    // 旅程不断（比原 window.location.assign hash bug 强）。
    if (row.business_type === 'PAYMENT') {
      toast.info('请修改回款记录后重新提交审批')
    }
    if (row.business_type === 'LICENSE') {
      toast.info('请修改授权申请后重新提交审批')
    }
    if (row.business_type === 'OPPORTUNITY') {
      toast.info('请在商机详情中处理审批')
    }
  } catch {
    // router.push 失败
  } finally {
    resubmitPendingId.value = null
  }
}

// 合同编辑成功回调
const handleContractEditSuccess = async (): Promise<void> => {
  contractEditVisible.value = false
  editingContract.value = null
  const refreshed = await refreshListAfterMutation()
  toast.success('合同已修改，请重新提交审批', refreshed ? undefined : {
    description: '合同已修改，但审批列表刷新失败，请稍后重试。',
  })
}

const handleInvoiceEditDialogOpenChange = (open: boolean): void => {
  invoiceEditDialogVisible.value = open
  if (!open) {
    editingInvoiceApplication.value = null
  }
}

const handleInvoiceEditSuccess = async (): Promise<void> => {
  invoiceEditDialogVisible.value = false
  editingInvoiceApplication.value = null
  sheetVisible.value = false
  const refreshed = await refreshListAfterMutation()
  toast.success('发票申请已修改，请重新提交审批', refreshed ? undefined : {
    description: '发票申请已修改，但审批列表刷新失败，请稍后重试。',
  })
}

const handleInvoiceDetailSheetVisibleChange = (visible: boolean): void => {
  invoiceDetailSheetVisible.value = visible
  if (!visible) {
    selectedInvoiceDetailId.value = null
  }
}

const handleInvoiceDetailRefresh = async (): Promise<void> => {
  const refreshed = await refreshListAfterMutation()
  if (!refreshed) {
    toast.warning('发票详情已更新，但审批列表刷新失败，请稍后重试。')
  }
}

const getOriginalInvoiceApplicationId = (row: ApprovalListItem): number | null => {
  const listValue = row.original_invoice_application_id
  if (typeof listValue === 'number') return listValue

  const detailValue = activeApprovalDetail.value?.entity_detail?.['original_invoice_application_id']
  return typeof detailValue === 'number' ? detailValue : null
}

const handleRemind = async (row: ApprovalListItem): Promise<void> => {
  if (remindPendingId.value === row.id) return
  const entityId = requireApprovalEntityRouteId(row)
  if (entityId === null) return

  remindPendingId.value = row.id
  try {
    const res = await store.remindEntity(row.business_type, entityId)
    toast.success(res.message)
  } catch (error) {
    handleApiError(error, '催办')
  } finally {
    remindPendingId.value = null
  }
}

const handleSelectedAttachmentPreview = (file: FileAttachmentItem): void => {
  const row = selectedAttachmentRow.value
  if (row !== null && file.id === row.business_id) void handlePreviewAttachment(row)
}

const handleSelectedAttachmentDownload = (file: FileAttachmentItem): void => {
  const row = selectedAttachmentRow.value
  if (row === null || file.id !== row.business_id) return
  attachmentPreviewRow.value = row
  attachmentPreviewFromCc.value = activeTab.value === 'cc'
  void handleDownloadAttachment()
}

const handlePreviewAttachment = async (row: ApprovalListItem): Promise<void> => {
  if (!hasAttachment(row) || attachmentPreviewPendingId.value !== null) return
  const fromCc = activeTab.value === 'cc'
  const entityId = fromCc ? null : requireApprovalEntityRouteId(row)
  if (!fromCc && entityId === null) return
  attachmentPreviewPendingId.value = row.id
  attachmentPreviewRow.value = row
  attachmentPreviewFromCc.value = fromCc
  attachmentPreviewVisible.value = true
  revokeAttachmentPreviewUrl()
  try {
    const url = entityId === null
      ? await approvalGenericApi.createApprovalCcAttachmentObjectUrl(row.id)
      : await approvalGenericApi.createApprovalAttachmentObjectUrl(row.business_type, entityId)
    if (attachmentPreviewVisible.value) attachmentPreviewUrl.value = url
    else URL.revokeObjectURL(url)
  } catch (error) {
    attachmentPreviewVisible.value = false
    attachmentPreviewRow.value = null
    handleApiError(error, '预览附件')
  } finally {
    attachmentPreviewPendingId.value = null
  }
}

const getRowActions = (row: ApprovalListItem): TableRowActionSet => {
  const primaryActions: ActionConfig[] = [
    {
      id: 'detail',
      label: '查看详情',
      kind: 'detail',
      handler: () => openDetail(row)
    }
  ]
  if (hasAttachment(row)) {
    primaryActions.push({
      id: 'preview',
      label: '预览',
      desktopPrimary: true,
      handler: () => { void handlePreviewAttachment(row) },
      disabled: attachmentPreviewPendingId.value === row.id,
      disabledReason: attachmentPreviewPendingId.value === row.id ? '预览处理中' : undefined,
      resultType: 'none'
    })
  }
  if (activeTab.value === 'submitted' && row.status === 'REJECTED' && row.business_type !== 'CONTRACT_CHANGE' && row.business_type !== 'CONTRACT_REVOKE') {
    primaryActions.push({
      id: 'resubmit',
      label: '修改并重新提交',
      desktopPrimary: true,
      handler: () => { void handleResubmit(row) },
      disabled: resubmitPendingId.value === row.id,
      disabledReason: resubmitPendingId.value === row.id ? '提交处理中' : undefined,
      risk: 'approval',
      resultType: 'status-changed'
    })
  }
  if (activeTab.value === 'submitted' && row.status === 'PENDING') {
    primaryActions.push({
      id: 'remind',
      label: '催办',
      desktopPrimary: true,
      icon: BellRing,
      handler: () => { void handleRemind(row) },
      disabled: remindPendingId.value === row.id,
      disabledReason: remindPendingId.value === row.id ? '催办处理中' : undefined,
      risk: 'approval',
      resultType: 'none'
    })
  }
  return { primaryActions, secondaryActions: [] }
}

const handleDownloadAttachment = async (): Promise<void> => {
  const row = attachmentPreviewRow.value
  if (!row) return

  try {
    if (attachmentPreviewFromCc.value) {
      await approvalGenericApi.downloadApprovalCcAttachment(row.id, getAttachmentFileName(row))
    } else {
      const entityId = requireApprovalEntityRouteId(row)
      if (entityId === null) return
      await approvalGenericApi.downloadApprovalAttachment(
        row.business_type,
        entityId,
        getAttachmentFileName(row)
      )
    }
  } catch (error) {
    handleApiError(error, '下载附件')
  }
}

// 移动端快速审批：同意（单条，无抽屉）
const handleQuickApprove = async (row: ApprovalListItem): Promise<void> => {
  if (quickActionPending.value || row.status !== 'PENDING') return
  const entityId = requireApprovalEntityRouteId(row)
  if (entityId === null) return

  quickApprovePendingId.value = row.id
  quickActionError.value = null
  try {
    const confirmed = await createConfirmDialog({
      title: '同意审批',
      message: `确定同意“${getApprovalSubjectLabel(row)}”吗？当前状态：审批中。同意后将进入已通过状态。`,
      confirmText: '确定',
      cancelText: '取消',
      variant: 'default'
    })
    if (!confirmed) return
    // 调 store.approveEntity（单条审批，updated_time 用当前行）
    await store.approveEntity(
      row.business_type,
      entityId,
      'APPROVE',
      '审批通过',
      row.updated_time
    )
    const refreshed = await refreshListAfterMutation()
    toast.success('已同意', refreshed ? undefined : {
      description: '审批已同意，但列表刷新失败，请稍后重试。',
    })
    // 刷新列表（移除该行）
  } catch (error: unknown) {
    if (isAxiosStatus(error, 409)) {
      await refreshListAfterMutation()
      toast.warning('该审批已被他人处理，列表已刷新')
    } else {
      quickActionError.value = toFeedbackError(error, '同意审批', { operation: 'write' })
      handleApiError(error, '同意审批')
    }
  } finally {
    quickApprovePendingId.value = null
  }
}

// 移动端快速审批：驳回（单条，弹窗输入理由）
const handleQuickReject = (row: ApprovalListItem): void => {
  if (quickActionPending.value || row.status !== 'PENDING') return
  quickRejectReason.value = ''
  quickRejectReasonError.value = ''
  quickActionError.value = null
  quickRejectRow.value = row
  quickRejectVisible.value = true
}

const handleQuickRejectOpenChange = (open: boolean): void => {
  if (!open && quickActionPending.value) return
  quickRejectVisible.value = open
  if (!open) {
    quickRejectRow.value = null
    quickRejectReasonError.value = ''
    quickActionError.value = null
  }
}

const confirmQuickReject = async (): Promise<void> => {
  const reason = quickRejectReason.value.trim()
  if (!reason) {
    quickRejectReasonError.value = '请填写驳回理由'
    toast.warning('请填写驳回理由，提交人将据此修改')
    return
  }
  if (!quickRejectRow.value) return
  if (quickActionPending.value) return
  const row = quickRejectRow.value
  const entityId = requireApprovalEntityRouteId(row)
  if (entityId === null) return

  quickRejectReasonError.value = ''
  quickActionError.value = null
  quickRejectPendingId.value = row.id
  try {
    await store.approveEntity(
      row.business_type,
      entityId,
      'REJECT',
      reason,
      row.updated_time
    )
    quickRejectVisible.value = false
    quickRejectRow.value = null
    quickRejectReason.value = ''
    quickRejectReasonError.value = ''
    quickActionError.value = null
    const refreshed = await refreshListAfterMutation()
    toast.success('已驳回，申请人可修改后重新提交', refreshed ? undefined : {
      description: '审批已驳回，但列表刷新失败，请稍后重试。',
    })
  } catch (error: unknown) {
    if (isAxiosStatus(error, 409)) {
      await refreshListAfterMutation()
      toast.warning('该审批已被他人处理，你的填写已保留')
    } else {
      quickActionError.value = toFeedbackError(error, '驳回审批', { operation: 'write' })
      handleApiError(error, '驳回审批')
      const input = document.querySelector<HTMLElement>('#quick-reject-reason')
      input?.focus()
    }
  } finally {
    quickRejectPendingId.value = null
  }
}

// 抽屉侧 ApprovalProcessGeneric REJECTED 态「修改并重新提交」CTA（Important #2）
// 事件无 payload，目标行取 selectedApproval（抽屉当前展示行）。
const onResubmit = (): void => {
  if (selectedApproval.value == null) return
  handleResubmit(selectedApproval.value)
}

// 键盘快捷键（条9）：J/K 上下移动；Enter 仅作为页面级增强。
// 详情按钮本身使用原生 Enter/Space，避免页面级监听再次打开详情。
const isKeyboardScopeBlocked = (target: EventTarget | null): boolean => {
  if (!(target instanceof HTMLElement)) return false
  return target.closest(
    'input, textarea, select, button, a, [contenteditable="true"], [role="dialog"], [role="menu"]'
  ) !== null
}

const onKeydown = (e: KeyboardEvent): void => {
  if (sheetVisible.value || isKeyboardScopeBlocked(e.target)) return
  if (rows.value.length === 0) return

  if (e.key === 'Enter') {
    const row = rows.value[focusIndex.value] ?? null
    if (row) openDetail(row, focusIndex.value)
  } else if (e.key === 'j' || e.key === 'J') {
    focusIndex.value = Math.min(rows.value.length - 1, focusIndex.value + 1)
    focusCurrentRow()
  } else if (e.key === 'k' || e.key === 'K') {
    focusIndex.value = Math.max(0, focusIndex.value - 1)
    focusCurrentRow()
  }
}

const focusIndex = ref<number>(0)

const focusCurrentRow = (): void => {
  const target = getDetailTrigger(focusIndex.value)
  target?.focus({ preventScroll: false })
}

const setupKeyboard = (): void => {
  window.addEventListener('keydown', onKeydown)
}

const teardownKeyboard = (): void => {
  window.removeEventListener('keydown', onKeydown)
}

const resetCcDetail = (): void => {
  ++ccDetailRequestId
  ccDetail.value = null
  ccDetailError.value = null
  ccDetailLoading.value = false
}

const openCcDeepLink = (): void => {
  const raw = route.query['approval_id']
  if (activeTab.value !== 'cc' || route.query['tab'] !== 'cc' || typeof raw !== 'string' || !/^\d+$/.test(raw)) return
  const id = Number(raw)
  if (Number.isSafeInteger(id) && id > 0) void fetchCcDetail(id, true)
}

watch(activeTab, (): void => {
  resetCcDetail()
  sheetVisible.value = false
  page.value = 1
  void fetchList()
})

watch(() => [route.query['tab'], route.query['approval_id']] as const, ([tab, id], previous): void => {
  const parsed = ApprovalTabSchema.safeParse(tab)
  if (parsed.success) activeTab.value = parsed.data
  if (previous[1] !== id || tab !== previous[0]) {
    resetCcDetail()
    void nextTick(openCcDeepLink)
  }
})

onMounted((): void => {
  setupKeyboard()
  void loadProductFilterOptions()
  void fetchList()
  openCcDeepLink()
})
onBeforeUnmount((): void => {
  resetCcDetail()
  teardownKeyboard()
  store.clearList()
  revokeAttachmentPreviewUrl()
})

watch(rows, async () => {
  focusIndex.value = Math.min(Math.max(focusIndex.value, 0), Math.max(rows.value.length - 1, 0))
  await nextTick()
  if (focusedRowEl.value?.isConnected !== true && sheetVisible.value === false) {
    focusedRowEl.value = getDetailTrigger(focusIndex.value)
  }
}, { flush: 'post' })
</script>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 超时徽章（DataTable 内使用 Badge 组件）
.overdue-badge-inline {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
  padding: $space-1 $space-2;
  border-radius: var(--radius-sm);
  font-size: var(--font-size-caption);
  font-weight: 500;
  color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
  background: color-mix(in srgb, hsl(var(--status-warning)) var(--status-bg-mix), transparent);
  border: none;
}

// 移动端卡片画布与超时提示样式
@media (max-width: $bp-sm - 1) {
  .approval-center-page {
    gap: $space-3;
    padding: $space-3;
  }

  :deep(.data-table-mobile-card:has(.approval-mobile-card.is-overdue)) {
    box-shadow: var(--mobile-card-shadow), inset 0 0 0 1px hsl(var(--status-warning));
  }

}

.billing-copy-value {
  max-width: 100%;
  padding: 2px 0;
  color: hsl(var(--brand));
  text-align: left;
  font-size: var(--font-size-body);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  text-decoration-line: underline;
  text-decoration-style: dashed;
  text-decoration-color: hsl(var(--brand) / 0.35);
  text-underline-offset: 5px;
  border-radius: 2px;

  &:hover { background: hsl(var(--brand) / 0.05); }
  &:focus-visible { outline: 2px solid hsl(var(--ring)); outline-offset: 3px; }
}

.billing-copy-amount {
  text-decoration: inherit;
  text-underline-offset: inherit;
}
</style>
