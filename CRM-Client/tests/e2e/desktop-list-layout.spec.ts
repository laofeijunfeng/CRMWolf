import { test, expect, type Page, type Route } from '@playwright/test'

interface MockPermission {
  id: number
  code: string
  name: string
  resource: string
  action: string
  scope: string | null
  description: string | null
}

const ALL_MOCK_PERMISSIONS: MockPermission[] = [
  'customer:view:all', 'customer:edit:all', 'customer:profile_edit:all', 'customer:profile_edit:own',
  'customer:contact_manage:all', 'customer:billing_edit:all', 'customer:follow_up:all',
  'customer:create', 'customer:delete:all', 'customer:export', 'customer:assign', 'customer:claim', 'customer:return:all',
  'lead:view:all', 'lead:edit:all', 'lead:edit:own', 'lead:create', 'lead:delete:all', 'lead:export',
  'opportunity:view:all', 'opportunity:edit:all', 'opportunity:edit:own', 'opportunity:create', 'opportunity:delete:all', 'opportunity:export',
  'contract:view:all', 'contract:edit:all', 'contract:create', 'contract:delete:all', 'contract:export',
  'payment:view:all', 'payment:edit:all', 'payment:create', 'payment:delete:all', 'payment:export',
  'invoice:view:all', 'invoice:edit:all', 'invoice:create', 'invoice:delete:all', 'invoice:export',
  'approval:view:all', 'approval:approve',
  'follow_up_task:view:all', 'follow_up_task:edit:all', 'follow_up_task:create',
  'campaign_list:view:all', 'campaign_list:manage:team', 'campaign_list:create', 'campaign_list:edit:all',
  'team:manage', 'user:manage', 'role:manage', 'role:view',
  'product:view', 'product:create', 'product:edit', 'product:delete', 'product:manage',
  'settings:manage', 'view_preference:manage:team',
].map((code, index) => {
  const [resource = 'system', action = 'view', scope = null] = code.split(':')
  return {
    id: index + 1,
    code,
    name: code,
    resource,
    action,
    scope,
    description: null,
  }
})

const OWNER_ME = { id: '1', name: '陈明远', avatar_url: null }
const OWNER_TWO = { id: '2', name: '林思远', avatar_url: null }

function buildEmptySummary(total: number, currencyKey?: string, sumAmount = 1860000): Record<string, unknown> {
  const columns: Record<string, unknown> = {}
  if (currencyKey !== undefined) {
    columns[currencyKey] = {
      kind: 'currency',
      sum: sumAmount,
      avg: Math.round(sumAmount / Math.max(total, 1)),
      min: 120000,
      max: 980000,
      filled_count: total,
      empty_count: 0,
    }
  }
  return { total, columns, hidden_columns: [] }
}

const MOCK_CUSTOMERS = [
  {
    id: 'cust_1',
    public_id: 'cust_1',
    account_name: '杭州云迹智能科技有限公司',
    industry: 'AI',
    industry_info: { code: 'AI', name: '人工智能', primary_code: 'TECH', primary_name: '信息技术', secondary_name: '人工智能' },
    city: '杭州',
    address: '杭州市余杭区梦想小镇',
    company_scale: '1-50人',
    source: 'ONLINE',
    source_info: { public_id: 'src_online', name: '线上注册', code: 'ONLINE', is_active: true },
    product_public_id: 'prod_1',
    product_name: '云帆平台',
    products: [{ public_id: 'prod_1', name: '云帆平台' }],
    product_names: ['云帆平台'],
    status: 0,
    derived_status: 'following',
    derived_stage_hint: '新购 · 初步接洽',
    owner_id: '1',
    owner_info: OWNER_ME,
    collaborator_infos: [],
    creator_id: '1',
    creator_info: OWNER_ME,
    source_lead_id: null,
    default_procurement_method_id: 1,
    default_procurement_method_info: { id: 1, code: 'STD', name: '标准采购', is_active: 1 },
    return_reason: null,
    returned_time: null,
    created_time: '2026-11-01T10:00:00',
    last_modified_time: '2026-12-28T10:00:00',
    version: 1,
    primary_contact_name: '林思远',
    primary_contact_mobile: '138****1024',
    license_expiry_date: '2027-01-15',
    license_is_permanent: false,
    license_authorized_users: 10,
    license_type: 'TRIAL',
    licenses: [
      {
        product_public_id: 'prod_1',
        product_name: '云帆平台',
        license_type: 'TRIAL',
        is_permanent: false,
        expiry_date: '2027-01-15',
        authorized_users: 10,
        issued_on: '2026-12-01',
        source: 'DIRECT',
        application_count: 1,
      },
    ],
    last_touchpoint_at: '2026-12-20T09:30:00',
    days_since_last_touchpoint: 10,
    last_touchpoint_kind: 'CALL',
    touchpoint_count_30d: 4,
    last_touchpoint_summary: '已完成技术架构方案评审并约定下周二与采购负责人对接正式报价单',
    has_overdue_followup: 'NO',
    days_until_license_expiry: 16,
    deployment_count: 1,
    open_opportunity_count: 1,
    open_opportunity_amount: 680000,
    total_contract_amount: 680000,
  },
  {
    id: 'cust_2',
    public_id: 'cust_2',
    account_name: '华宇联合智能汽车电子股份有限公司',
    industry: 'AUTO',
    industry_info: { code: 'AUTO', name: '汽车制造', primary_code: 'MFG', primary_name: '制造业', secondary_name: '汽车制造' },
    city: '无锡',
    address: '无锡市滨湖区',
    company_scale: '51-200人',
    source: 'CHANNEL',
    source_info: { public_id: 'src_channel', name: '渠道推荐', code: 'CHANNEL', is_active: true },
    product_public_id: 'prod_2',
    product_name: '核心套件',
    products: [{ public_id: 'prod_2', name: '核心套件' }],
    product_names: ['核心套件', '星盾引擎'],
    status: 0,
    derived_status: 'following',
    derived_stage_hint: '续购 · 方案对齐',
    owner_id: '1',
    owner_info: OWNER_ME,
    collaborator_infos: [],
    creator_id: '1',
    creator_info: OWNER_ME,
    source_lead_id: null,
    default_procurement_method_id: 1,
    default_procurement_method_info: { id: 1, code: 'STD', name: '标准采购', is_active: 1 },
    return_reason: null,
    returned_time: null,
    created_time: '2026-10-12T10:00:00',
    last_modified_time: '2026-12-27T10:00:00',
    version: 1,
    primary_contact_name: '罗致远',
    primary_contact_mobile: '157****7575',
    license_expiry_date: '2026-12-31',
    license_is_permanent: false,
    license_authorized_users: 50,
    license_type: 'FORMAL',
    licenses: [
      {
        product_public_id: 'prod_2',
        product_name: '核心套件',
        license_type: 'FORMAL',
        is_permanent: false,
        expiry_date: '2026-12-31',
        authorized_users: 50,
        issued_on: '2026-01-01',
        source: 'CONTRACT',
        application_count: 2,
      },
      {
        product_public_id: 'prod_3',
        product_name: '星盾引擎',
        license_type: 'TRIAL',
        is_permanent: false,
        expiry_date: '2027-02-15',
        authorized_users: 50,
        issued_on: '2026-12-15',
        source: 'DIRECT',
        application_count: 1,
      },
    ],
    last_touchpoint_at: '2026-11-24T09:30:00',
    days_since_last_touchpoint: 36,
    last_touchpoint_kind: 'MEETING',
    touchpoint_count_30d: 1,
    last_touchpoint_summary: '高管沟通会确认 Q1 增购计划',
    has_overdue_followup: 'YES',
    days_until_license_expiry: 1,
    deployment_count: 2,
    open_opportunity_count: 1,
    open_opportunity_amount: 840000,
    total_contract_amount: 1200000,
  },
  {
    id: 'cust_3',
    public_id: 'cust_3',
    account_name: '厦门极光跨境物流信息科技有限公司',
    industry: 'FIN',
    industry_info: { code: 'FIN', name: '金融银行', primary_code: 'FIN', primary_name: '金融', secondary_name: '金融银行' },
    city: '厦门',
    address: '厦门市思明区软件园二期',
    company_scale: '201-500人',
    source: 'ONLINE',
    source_info: { public_id: 'src_online', name: '线上注册', code: 'ONLINE', is_active: true },
    product_public_id: 'prod_1',
    product_name: '云帆平台',
    products: [{ public_id: 'prod_1', name: '云帆平台' }],
    product_names: ['云帆平台'],
    status: 1,
    derived_status: 'won',
    derived_stage_hint: null,
    owner_id: '1',
    owner_info: OWNER_ME,
    collaborator_infos: [],
    creator_id: '1',
    creator_info: OWNER_ME,
    source_lead_id: null,
    default_procurement_method_id: 1,
    default_procurement_method_info: { id: 1, code: 'STD', name: '标准采购', is_active: 1 },
    return_reason: null,
    returned_time: null,
    created_time: '2026-09-01T10:00:00',
    last_modified_time: '2026-12-20T10:00:00',
    version: 1,
    primary_contact_name: '李清河',
    primary_contact_mobile: '178****4529',
    license_expiry_date: '2027-09-01',
    license_is_permanent: false,
    license_authorized_users: 120,
    license_type: 'FORMAL',
    licenses: [
      {
        product_public_id: 'prod_1',
        product_name: '云帆平台',
        license_type: 'FORMAL',
        is_permanent: false,
        expiry_date: '2027-09-01',
        authorized_users: 120,
        issued_on: '2026-09-01',
        source: 'CONTRACT',
        application_count: 1,
      },
    ],
    last_touchpoint_at: '2026-12-22T15:00:00',
    days_since_last_touchpoint: 8,
    last_touchpoint_kind: 'WECHAT',
    touchpoint_count_30d: 3,
    last_touchpoint_summary: '已交付验收',
    has_overdue_followup: 'NO',
    days_until_license_expiry: 245,
    deployment_count: 1,
    open_opportunity_count: 0,
    open_opportunity_amount: 0,
    total_contract_amount: 520000,
  },
]

const MOCK_LEADS = [
  {
    id: 'lead_1',
    public_id: 'lead_1',
    lead_name: '苏州明远新能源装备研发中心数字化采购线索',
    source: 'ONLINE',
    source_info: { public_id: 'src_online', name: '线上注册', code: 'ONLINE', is_active: true },
    city: '无锡',
    contact_name: '周景行',
    contact_phone: '13912343381',
    company_scale: '51-200人',
    owner_id: '1',
    owner_info: OWNER_ME,
    product_public_id: 'prod_1',
    product_name: '云帆平台',
    products: [{ public_id: 'prod_1', name: '云帆平台' }],
    status: 1,
    pool_id: null,
    creator_id: '1',
    created_time: '2026-12-10T10:00:00',
    last_modified_time: '2026-12-28T10:00:00',
    version: 1,
  },
  {
    id: 'lead_2',
    public_id: 'lead_2',
    lead_name: '深圳星澜互联科技有限公司',
    source: 'CHANNEL',
    source_info: { public_id: 'src_channel', name: '渠道推荐', code: 'CHANNEL', is_active: true },
    city: '深圳',
    contact_name: '吴启明',
    contact_phone: '15299887766',
    company_scale: '201-500人',
    owner_id: '1',
    owner_info: OWNER_ME,
    product_public_id: 'prod_2',
    product_name: '核心套件',
    products: [{ public_id: 'prod_2', name: '核心套件' }],
    status: 0,
    pool_id: null,
    creator_id: '1',
    created_time: '2026-12-15T10:00:00',
    last_modified_time: '2026-12-28T10:00:00',
    version: 1,
  },
]

const MOCK_OPPORTUNITIES = [
  {
    id: 'opp_1',
    public_id: 'opp_1',
    deal_journey_id: 'dj_1',
    opportunity_number: 'OPP-2026-0001',
    opportunity_name: '华宇联合智能汽车电子 2027 年度企业级核心套件增购与续费项目',
    customer_id: 'cust_2',
    customer_name: '华宇联合智能汽车电子股份有限公司',
    customer_info: { id: 'cust_2', account_name: '华宇联合智能汽车电子股份有限公司' },
    procurement_method_id: 1,
    procurement_method_info: { id: 1, code: 'STD', name: '标准采购', is_active: 1 },
    product_public_id: 'prod_2',
    product_name: '核心套件',
    total_amount: 840000,
    user_count: 120,
    unit_price: 7000,
    license_type: 'SUBSCRIPTION',
    subscription_years: 1,
    purchase_type: 'RENEWAL',
    decision_maker_count: 2,
    expected_closing_date: '2027-01-30',
    procurement_stage_id: 2,
    stage_id: 2,
    stage: null,
    stage_info: { id: 2, stage_name: '方案对齐', win_probability: 65, is_default: 0 },
    stage_name: '方案对齐',
    win_probability: 65,
    current_stage_snapshot: {
      id: 2,
      stage_name: '方案对齐',
      win_probability: 65,
      template_sort_order: 2,
      template_code: 'PROPOSAL',
      entered_at: '2026-12-01T10:00:00',
      exited_at: null,
      procurement_method: { id: 1, code: 'STD', name: '标准采购' },
    },
    owner_id: '1',
    owner_info: OWNER_ME,
    creator_id: '1',
    creator_info: OWNER_ME,
    status: 0,
    approval_phase: 'approved',
    created_time: '2026-11-15T10:00:00',
    updated_time: '2026-12-28T10:00:00',
    last_modified_time: '2026-12-28T10:00:00',
    version: 1,
  },
]

const MOCK_CONTRACTS = [
  {
    id: 101,
    contract_number: 'HT-2026-120088',
    contract_name: '厦门极光跨境物流信息科技有限公司 2026 年度软件授权框架协议',
    customer_id: 'cust_3',
    customer_name: '厦门极光跨境物流信息科技有限公司',
    opportunity_id: 'opp_1',
    opportunity_name: '核心套件年度续购',
    purchase_type: 'NEW',
    signing_contact_id: 1,
    user_count: 120,
    total_amount: '520000.00',
    license_type: 'SUBSCRIPTION',
    subscription_years: 1,
    license_authorized_users: 120,
    license_expiry_date: '2027-09-01',
    license_is_permanent: false,
    standard_unit_price: '4333.33',
    status: 'SIGNED',
    approval_phase: 'approved',
    signing_date: '2026-09-01',
    effective_date: '2026-09-01',
    expiry_date: '2027-09-01',
    owner_id: '1',
    owner_info: OWNER_ME,
    creator_id: '1',
    creator_info: OWNER_ME,
    created_time: '2026-09-01T10:00:00',
    last_modified_time: '2026-12-20T10:00:00',
  },
]

const MOCK_PAYMENT_PLANS = [
  {
    id: 201,
    contract_id: 101,
    plan_number: 'PP-2026-0001',
    stage_name: '首付款（合同签订后 15 个工作日内）',
    planned_amount: 320000,
    due_date: '2026-12-31',
    notes: '第一期回款计划',
    status: 'PARTIAL',
    status_name: '部分回款',
    paid_amount: 200000,
    remaining_amount: 120000,
    payment_records: [],
    contract_name: '厦门极光跨境物流信息科技有限公司 2026 年度软件授权框架协议',
    customer_id: 'cust_3',
    customer_name: '厦门极光跨境物流信息科技有限公司',
    creator_id: '1',
    is_invoiced: false,
    invoice_count: 0,
    created_time: '2026-09-02T10:00:00',
    last_modified_time: '2026-12-20T10:00:00',
    version: 1,
  },
]

const MOCK_PAYMENT_RECORDS = [
  {
    id: 301,
    payment_plan_id: 201,
    record_number: 'PR-2026-0001',
    actual_amount: 200000,
    actual_payer_name: '厦门极光跨境物流信息科技有限公司',
    payment_date: '2026-12-18',
    composition: {
      renewal: { headcount: 80, amount: 120000 },
      expansion: { headcount: 40, amount: 80000 },
    },
    commission_member_id: '1',
    commission_member_name: '陈明远',
    creator_id: '1',
    creator_name: '陈明远',
    approval_phase: 'approved',
    confirmation_status: 'CONFIRMED',
    license_type: 'SUBSCRIPTION',
    purchase_type: 'RENEWAL',
    owner_id: '1',
    owner_name: '陈明远',
    contract_name: '厦门极光跨境物流信息科技有限公司 2026 年度软件授权框架协议',
    stage_name: '首付款',
    customer_name: '厦门极光跨境物流信息科技有限公司',
    created_time: '2026-12-18T11:00:00',
    last_modified_time: '2026-12-18T12:00:00',
  },
]

const MOCK_INVOICES = [
  {
    id: 401,
    application_number: 'INV-2026-0001',
    customer_id: 'cust_3',
    contract_id: 101,
    opportunity_id: 1,
    payment_plan_id: 201,
    invoice_title_id: 1,
    invoice_type: 'VAT_SPECIAL',
    invoice_amount: '200000.00',
    payment_record_id: 301,
    status: 'ISSUED',
    approval_phase: 'approved',
    applicant_id: '1',
    reviewer_id: '2',
    review_comment: null,
    reviewed_time: '2026-12-19T10:00:00',
    invoice_title_type: 'COMPANY',
    invoice_title_text: '厦门极光跨境物流信息科技有限公司',
    invoice_taxpayer_id: '91350200MA34ABCD12',
    invoice_bank_name: '招商银行厦门分行',
    invoice_bank_account: '592900123456789',
    invoice_address: '厦门市思明区',
    invoice_phone: '0592-8888666',
    remark: '首期专票',
    invoice_number: '26352000000123456789',
    invoice_file_path: null,
    issued_time: '2026-12-20T10:00:00',
    created_time: '2026-12-18T14:00:00',
    last_modified_time: '2026-12-20T10:00:00',
    customer_name: '厦门极光跨境物流信息科技有限公司',
    contract_name: '2026 年度软件授权框架协议',
    opportunity_name: '核心套件年度续购',
    payment_plan_stage_name: '首付款',
    invoice_title_title: '厦门极光跨境物流信息科技有限公司',
    applicant_name: '陈明远',
    reviewer_name: '林思远',
    reissue_status: 'NONE',
    invoice_effective_status: 'ACTIVE',
    red_offsets: [],
    reissue_applications: [],
  },
]

const MOCK_BUSINESS_JOURNEYS = [
  {
    id: 'dj_1',
    public_id: 'dj_1',
    name: '华宇联合智能汽车电子 2027 年度核心套件全面升级业务旅程',
    status: 'ACTIVE',
    current_board_stage: 'active_progress',
    current_board_stage_label: '推进中',
    cumulative_progress_percent: 68,
    amount: 840000,
    purchase_type: 'RENEWAL',
    started_at: '2026-10-15T09:00:00',
    closed_at: null,
    last_event_at: '2026-12-28T14:30:00',
    primary_opportunity: {
      public_id: 'opp_1',
      opportunity_name: '2027 年度核心套件增购与续费',
      status: 0,
      approval_phase: 'approved',
      win_probability: 65,
      expected_closing_date: '2027-01-30',
      product_name: '核心套件',
    },
    contract_amount: 680000,
    payment_remaining_amount: 240000,
    payment_progress: 65,
    hidden_metrics: [],
    customer_id: 'cust_2',
    customer_name: '华宇联合智能汽车电子股份有限公司',
    owner: OWNER_ME,
    primary_opportunity_name: '2027 年度核心套件增购与续费',
    product_name: '核心套件',
    created_time: '2026-10-15T09:00:00',
    expected_closing_date: '2027-01-30',
    contract_summary: { count: 1, signed_count: 1, amount: 680000 },
    payment_summary: { plan_count: 2, record_count: 1, planned_amount: 680000, paid_amount: 440000, remaining_amount: 240000 },
  },
]

const MOCK_APPROVALS = [
  {
    id: 501,
    business_type: 'CONTRACT',
    business_id: 101,
    business_public_id: '101',
    application_number: 'APPR-2026-000501',
    entity_name: '厦门极光跨境物流信息科技有限公司 · 2026 年度软件授权框架协议',
    entity_amount: 520000,
    product_name: '云帆平台',
    submitter_id: '1',
    submitter_name: '陈明远',
    status: 'PENDING',
    created_time: '2026-12-28T10:00:00',
    updated_time: '2026-12-28T10:00:00',
    overdue_hours: null,
  },
]

const MOCK_FOLLOW_UP_TASKS = [
  {
    id: 'task_1',
    public_id: 'task_1',
    task_kind: 'FOLLOW_UP',
    source_label: '客户跟进',
    business_type: 'CUSTOMER_FOLLOW_UP',
    business_type_label: '客户跟进',
    customer: { id: 'cust_2', public_id: 'cust_2', name: '华宇联合智能汽车电子股份有限公司', account_name: '华宇联合智能汽车电子股份有限公司' },
    linked_entity: {
      entity_type: 'CUSTOMER',
      entity_type_label: '客户',
      entity_id: 'cust_2',
      public_id: 'cust_2',
      customer_public_id: 'cust_2',
      customer_name: '华宇联合智能汽车电子股份有限公司',
      display_label: '华宇联合智能汽车电子股份有限公司',
      can_view: true,
      link_mode: 'entity_drawer',
      entity_deleted: false,
      entity_status_warning: null,
    },
    owner_id: '1',
    owner_info: OWNER_ME,
    creator_id: '1',
    creator_info: OWNER_ME,
    title: '跟进华宇联合智能汽车电子 Q1 核心套件正式授权续约报价确认',
    description: '需要技术团队同步补充星盾引擎部署架构清单',
    status: 'OPEN',
    due_at: '2026-12-31T18:00:00',
    due_at_text: '明天 18:00',
    overdue_days: 0,
    created_time: '2026-12-28T09:00:00',
    updated_time: '2026-12-28T09:00:00',
  },
]

const MOCK_CAMPAIGN_LIST = {
  id: 'camp_1',
  public_id: 'camp_1',
  name: 'Q1 重点大客户续约攻坚清单',
  description: '聚焦即将到期大客户续约跟进',
  entity_type: 'CUSTOMER',
  entity_type_label: '客户',
  scope: 'TEAM',
  scope_label: '团队清单',
  status: 'ACTIVE',
  owner_user_id: '1',
  owner_name: '陈明远',
  visible_item_count: 2,
  columns: [
    {
      id: 'col_1',
      column_key: 'renewal_tier',
      name: '续约优先级',
      field_type: 'SINGLE_SELECT',
      sort_order: 1,
      options: [
        { value: 'P0', label: 'P0 最高优', tone: 'danger' },
        { value: 'P1', label: 'P1 重点', tone: 'warning' },
      ],
    },
    {
      id: 'col_2',
      column_key: 'next_step',
      name: '推进备注',
      field_type: 'SHORT_TEXT',
      sort_order: 2,
      options: [],
    },
    {
      id: 'col_3',
      column_key: 'support_owner',
      name: '售前支持',
      field_type: 'TEAM_MEMBER',
      sort_order: 3,
      options: [],
    },
    {
      id: 'col_4',
      column_key: 'risk_tag',
      name: '续约风险',
      field_type: 'SINGLE_SELECT',
      sort_order: 4,
      options: [
        { value: 'LOW', label: '低风险', tone: 'success' },
        { value: 'HIGH', label: '需高管介入', tone: 'danger' },
      ],
    },
  ],
  can_manage: true,
  can_add_items: true,
  can_edit_cells: true,
  can_export: true,
  created_time: '2026-12-01T10:00:00',
  updated_time: '2026-12-28T10:00:00',
}

const MOCK_CAMPAIGN_ITEMS_RESPONSE = {
  campaign_list: MOCK_CAMPAIGN_LIST,
  items: [
    {
      id: 'ci_1',
      public_id: 'ci_1',
      entity_type: 'CUSTOMER',
      entity_public_id: 'cust_2',
      entity: {
        public_id: 'cust_2',
        entity_type: 'CUSTOMER',
        name: '华宇联合智能汽车电子股份有限公司',
        subtitle: '无锡 · 汽车制造',
        status: 0,
        status_label: '跟进中',
        status_tone: 'info',
        owner_id: '1',
        owner_name: '陈明远',
        city: '无锡',
        industry_name: '汽车制造',
        license_expiry_date: '2026-12-31',
        license_is_permanent: false,
        days_until_license_expiry: 1,
        license_expiry_label: '剩 1 天',
        license_expiry_tone: 'danger',
        open_opportunity_amount: 840000,
        open_opportunity_amount_masked: false,
      },
      custom_values: {
        renewal_tier: 'P0',
        next_step: '本周五前确认续约报价',
        support_owner: '2',
        risk_tag: 'HIGH',
      },
      custom_displays: {
        renewal_tier: { raw_value: 'P0', label: 'P0 最高优', tone: 'danger', is_legacy_option: false },
        next_step: { raw_value: '本周五前确认续约报价', label: '本周五前确认续约报价', tone: 'neutral', is_legacy_option: false },
        support_owner: { raw_value: '2', label: '林思远', tone: 'neutral', is_legacy_option: false, member: { id: '2', name: '林思远', is_active: true } },
        risk_tag: { raw_value: 'HIGH', label: '需高管介入', tone: 'danger', is_legacy_option: false },
      },
      added_by: '1',
      added_by_name: '陈明远',
      created_time: '2026-12-10T10:00:00',
      updated_time: '2026-12-28T10:00:00',
    },
  ],
  total: 1,
  page: 1,
  page_size: 20,
  focus_found: false,
  summary: {
    total_visible_count: 1,
    total_raw_count: 1,
    unit_label: '家客户',
    expiring_30d_count: 1,
    open_opportunity_amount_total: 840000,
    open_opportunity_amount_masked: false,
    columns: [],
    status_chips: [],
  },
  team_members: [
    { id: '1', name: '陈明远', is_active: true },
    { id: '2', name: '林思远', is_active: true },
  ],
  export_fields: [],
}

const MOCK_MEMBERS = [
  {
    id: 1,
    name: '陈明远',
    email: 'chenmingyuan@crmwolf-demo.cn',
    avatar_url: null,
    current_team: true,
    joined_at: '2025-01-10T09:00:00',
    roles: [{ id: 1, name: '团队所有者', template_key: 'team_owner' }],
  },
  {
    id: 2,
    name: '林思远',
    email: 'linsiyuan.enterprise.solutions@crmwolf-demo.cn',
    avatar_url: null,
    current_team: true,
    joined_at: '2025-03-18T09:00:00',
    roles: [{ id: 2, name: '华东大区销售总监', template_key: 'sales_director' }],
  },
]

const MOCK_PRODUCTS = [
  {
    id: 'prod_1',
    public_id: 'prod_1',
    name: '云帆平台企业版',
    description: '面向中大型组织的全链路业务协同与数据洞察平台',
    is_active: true,
    created_by: '1',
    updated_by: '1',
    created_time: '2026-01-01T10:00:00',
    updated_time: '2026-12-20T10:00:00',
    modules: [
      {
        id: 'mod_1',
        public_id: 'mod_1',
        name: '基础协同模块',
        description: '核心业务流程',
        module_role: 'BASE',
        is_active: true,
        sort_order: 1,
        created_by: '1',
        updated_by: '1',
        created_time: '2026-01-01T10:00:00',
        updated_time: '2026-12-20T10:00:00',
      },
    ],
  },
]

async function fulfillJson(route: Route, body: unknown, status = 200): Promise<void> {
  await route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  })
}

const MOCK_JWT_PAYLOAD = Buffer.from(JSON.stringify({ sub: '1', exp: 4102444800 })).toString('base64url')
const MOCK_JWT_TOKEN = `eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.${MOCK_JWT_PAYLOAD}.signature`

async function setupDeterministicApiMocks(page: Page): Promise<void> {
  await page.addInitScript((token: string) => {
    window.localStorage.setItem('token', token)
  }, MOCK_JWT_TOKEN)
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname
    const method = req.method()

    // Global auth, team & permissions
    if (path === '/api/v1/auth/me') {
      return fulfillJson(route, {
        id: 1,
        name: '陈明远',
        email: 'chenmingyuan@crmwolf-demo.cn',
        mobile: '13800138000',
        avatar_url: null,
        employee_no: 'EMP001',
        region: '华东',
        status: 'active',
        created_at: '2025-01-01T00:00:00',
        updated_at: '2026-12-28T00:00:00',
        roles: [{ id: 1, name: '团队所有者', template_key: 'team_owner' }],
      })
    }
    if (path === '/api/v1/auth/me/permissions') {
      return fulfillJson(route, {
        permissions: ALL_MOCK_PERMISSIONS,
        total: ALL_MOCK_PERMISSIONS.length,
        cached: true,
      })
    }
    if (path === '/api/v1/auth/me/roles') {
      return fulfillJson(route, [{ id: 1, name: '团队所有者', template_key: 'team_owner' }])
    }
    if (path === '/api/v1/teams/user-teams') {
      return fulfillJson(route, {
        teams: [{ id: 1, name: '星辰科技', code: 'STAR', owner_id: 1, created_at: '2025-01-01T00:00:00' }],
        current_team_id: 1,
      })
    }
    if (path.endsWith('/unread-count')) {
      return fulfillJson(route, { unread_count: 0, count: 0 })
    }
    if (path.endsWith('/pending-count')) {
      return fulfillJson(route, { count: 0, pending_count: 0 })
    }
    if (path === '/api/v1/follow-up-tasks/urgent-summary') {
      return fulfillJson(route, {
        urgent_count: 1,
        pending_confirmation_count: 0,
        overdue_count: 0,
        due_today_count: 1,
        unhandled_mention_count: 0,
        open_total: 1,
        open_follow_up_count: 1,
        open_collaboration_count: 0,
        assigned_by_me_open_count: 0,
      })
    }
    if (path === '/api/v1/assistant/pending-summary') {
      return fulfillJson(route, { total: 0, confirm: 0, supplement: 0, reconcile: 0, items: [] })
    }
    if (path === '/api/v1/logs/batch') {
      return fulfillJson(route, { ok: true })
    }

    // View preferences & custom filter views
    if (/^\/api\/v1\/view-preferences\/[^/]+\/custom-views$/.test(path)) {
      const viewKey = path.split('/')[4] ?? ''
      return fulfillJson(route, { view_key: viewKey, items: [] })
    }
    if (/^\/api\/v1\/view-preferences\/[^/]+$/.test(path)) {
      const viewKey = path.split('/')[4] ?? ''
      return fulfillJson(route, {
        view_key: viewKey,
        personal: null,
        team: null,
        effective_scope: null,
        effective_config: null,
      })
    }

    // Filter options & catalogs
    if (path.startsWith('/api/v1/filter-options/owners') || path === '/api/v1/business-journeys/owner-options') {
      return fulfillJson(route, { data: [{ id: '1', name: '陈明远', is_me: true }, { id: '2', name: '林思远', is_me: false }] })
    }
    if (path === '/api/v1/customers/industries') {
      return fulfillJson(route, [
        { code: 'TECH', name: '信息技术', children: [{ code: 'AI', name: '人工智能' }] },
        { code: 'MFG', name: '制造业', children: [{ code: 'AUTO', name: '汽车制造' }] },
        { code: 'FIN', name: '金融', children: [{ code: 'FIN', name: '金融银行' }] },
      ])
    }
    if (path === '/api/v1/acquisition-sources/options') {
      return fulfillJson(route, [
        { public_id: 'src_online', name: '线上注册', code: 'ONLINE', is_system: true, is_active: true, sort_order: 1 },
        { public_id: 'src_channel', name: '渠道推荐', code: 'CHANNEL', is_system: true, is_active: true, sort_order: 2 },
      ])
    }
    if (path === '/api/v1/products/options' || path === '/api/v1/products/filter-options') {
      return fulfillJson(route, [{ value: 'prod_1', label: '云帆平台' }, { value: 'prod_2', label: '核心套件' }])
    }

    // Summary endpoints
    if (method === 'POST' && path.endsWith('/summary')) {
      if (path.includes('/customers/')) return fulfillJson(route, buildEmptySummary(MOCK_CUSTOMERS.length, 'total_contract_amount', 2400000))
      if (path.includes('/opportunities/')) return fulfillJson(route, buildEmptySummary(MOCK_OPPORTUNITIES.length, 'total_amount', 840000))
      if (path.includes('/contracts/')) return fulfillJson(route, buildEmptySummary(MOCK_CONTRACTS.length, 'total_amount', 520000))
      if (path.includes('/payment-plans/')) return fulfillJson(route, buildEmptySummary(MOCK_PAYMENT_PLANS.length, 'planned_amount', 320000))
      if (path.includes('/payment-records/')) return fulfillJson(route, buildEmptySummary(MOCK_PAYMENT_RECORDS.length, 'actual_amount', 200000))
      if (path.includes('/invoice-applications/')) return fulfillJson(route, buildEmptySummary(MOCK_INVOICES.length, 'invoice_amount', 200000))
      if (path.includes('/business-journeys/')) return fulfillJson(route, buildEmptySummary(MOCK_BUSINESS_JOURNEYS.length, 'amount', 840000))
      return fulfillJson(route, buildEmptySummary(1))
    }

    // 12 Desktop List Endpoints
    if (path === '/api/v1/customers/' || path === '/api/v1/customers') {
      return fulfillJson(route, { items: MOCK_CUSTOMERS, total: MOCK_CUSTOMERS.length, page: 1, page_size: 20, total_pages: 1 })
    }
    if (path === '/api/v1/leads/' || path === '/api/v1/leads') {
      return fulfillJson(route, { items: MOCK_LEADS, total: MOCK_LEADS.length, page: 1, page_size: 20, total_pages: 1 })
    }
    if (path === '/api/v1/opportunities/' || path === '/api/v1/opportunities') {
      return fulfillJson(route, { items: MOCK_OPPORTUNITIES, total: MOCK_OPPORTUNITIES.length, page: 1, page_size: 20, total_pages: 1 })
    }
    if (path === '/api/v1/contracts/' || path === '/api/v1/contracts') {
      return fulfillJson(route, { items: MOCK_CONTRACTS, total: MOCK_CONTRACTS.length, page: 1, page_size: 20, total_pages: 1 })
    }
    if (path === '/api/v1/payments/payment-plans') {
      return fulfillJson(route, { items: MOCK_PAYMENT_PLANS, total: MOCK_PAYMENT_PLANS.length, page: 1, page_size: 20, total_pages: 1 })
    }
    if (path === '/api/v1/payments/payment-plans/badge-counts') {
      return fulfillJson(route, { pending: 1, overdue: 0, partial: 1, completed: 0, all: 1 })
    }
    if (path === '/api/v1/payments/payment-records') {
      return fulfillJson(route, { items: MOCK_PAYMENT_RECORDS, total: MOCK_PAYMENT_RECORDS.length, page: 1, page_size: 20, total_pages: 1 })
    }
    if (path === '/api/v1/invoice-applications') {
      return fulfillJson(route, { items: MOCK_INVOICES, total: MOCK_INVOICES.length, page: 1, page_size: 20, total_pages: 1 })
    }
    if (path === '/api/v1/business-journeys') {
      return fulfillJson(route, { items: MOCK_BUSINESS_JOURNEYS, total: MOCK_BUSINESS_JOURNEYS.length, page: 1, page_size: 20, total_pages: 1 })
    }
    if (path === '/api/v1/approvals') {
      return fulfillJson(route, { items: MOCK_APPROVALS, total: MOCK_APPROVALS.length, pending_count: 1 })
    }
    if (path === '/api/v1/follow-up-tasks') {
      return fulfillJson(route, { items: MOCK_FOLLOW_UP_TASKS, total: MOCK_FOLLOW_UP_TASKS.length })
    }
    if (path === '/api/v1/discussions/inbox') {
      return fulfillJson(route, { items: [], total: 0, unread_count: 0 })
    }
    if (path === '/api/v1/campaign-lists/templates') {
      return fulfillJson(route, [])
    }
    if (path === '/api/v1/campaign-lists') {
      return fulfillJson(route, {
        items: [MOCK_CAMPAIGN_LIST],
        active_count: 1,
        archived_count: 0,
        can_manage_team_lists: true,
        allowed_entity_types: ['CUSTOMER', 'LEAD', 'DEAL_JOURNEY'],
      })
    }
    if (/^\/api\/v1\/campaign-lists\/[^/]+\/items$/.test(path)) {
      return fulfillJson(route, MOCK_CAMPAIGN_ITEMS_RESPONSE)
    }
    if (/^\/api\/v1\/teams\/\d+\/members$/.test(path)) {
      return fulfillJson(route, MOCK_MEMBERS)
    }
    if (path === '/api/v1/roles') {
      return fulfillJson(route, [
        { id: 1, team_id: 1, name: '团队所有者', template_key: 'team_owner', description: '拥有团队全部权限', member_count: 1, created_at: '2026-01-01T00:00:00', updated_at: '2026-12-01T00:00:00' },
        { id: 2, team_id: 1, name: '华东大区销售总监', template_key: 'sales_director', description: '管理区域团队客户与商机', member_count: 1, created_at: '2026-01-01T00:00:00', updated_at: '2026-12-01T00:00:00' },
      ])
    }
    if (path === '/api/v1/products/' || path === '/api/v1/products') {
      return fulfillJson(route, MOCK_PRODUCTS)
    }

    // Safe empty fallback for any auxiliary background endpoint
    return fulfillJson(route, { items: [], data: [], total: 0 })
  })
}

interface LayoutAuditReport {
  rowCount: number
  pageOverflowPx: number
  tableClientWidth: number
  tableScrollWidth: number
  silentHardClips: string[]
  inlineEditTailClips: string[]
  hscrollVisible: boolean
  hscrollOverlapsFooter: boolean
  hasActions: boolean
  actionsHasShadow: boolean
  actionsBoxShadow: string
}

async function auditDesktopListLayout(page: Page): Promise<LayoutAuditReport> {
  await page.waitForSelector('table.data-table tbody tr.data-table-row', { timeout: 15_000 })
  await page.waitForTimeout(350)

  return page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll('table.data-table tbody tr.data-table-row'))
    const contentEl = document.querySelector<HTMLElement>('.data-table-content')
    const footerEl = document.querySelector<HTMLElement>('.data-table-footer')
    const hscrollEl = document.querySelector<HTMLElement>('[data-testid="data-table-hscroll-bar"]')
    const actionsCell = document.querySelector<HTMLElement>('table.data-table tbody tr.data-table-row td.data-table-actions-cell')

    const silentHardClips: string[] = []
    const inlineEditTailClips: string[] = []

    const cells = Array.from(
      document.querySelectorAll<HTMLElement>(
        'table.data-table tbody tr.data-table-row td.data-table-cell:not(.data-table-selection-cell):not(.data-table-actions-cell)',
      ),
    )

    for (const td of cells) {
      const candidates = [td, ...Array.from(td.querySelectorAll<HTMLElement>('span, div, p, a, button'))]
      for (const el of candidates) {
        if (el.closest('.data-table-row-detail-trigger') !== null) continue
        if (el.getAttribute('aria-hidden') === 'true') continue
        if (el.clientWidth <= 2 || el.clientHeight <= 2) continue
        const hasDirectText = Array.from(el.childNodes).some(
          (node) => node.nodeType === Node.TEXT_NODE && (node.textContent ?? '').trim().length > 0,
        )
        if (!hasDirectText) continue
        const style = window.getComputedStyle(el)
        if ((style.overflowX === 'hidden' || style.overflowX === 'clip') && el.scrollWidth > el.clientWidth + 2) {
          const text = (el.textContent ?? '').trim().slice(0, 30)
          if (style.textOverflow !== 'ellipsis') {
            silentHardClips.push(`${el.tagName}.${el.className}: "${text}" (scroll=${el.scrollWidth}, client=${el.clientWidth})`)
          }
        }
      }

      const inlineTriggers = Array.from(td.querySelectorAll<HTMLElement>('[data-inline-edit-cell="true"] button[data-testid$="-trigger"]'))
      for (const trigger of inlineTriggers) {
        const inner = trigger.querySelector<HTMLElement>('span')
        if (inner !== null && inner.clientWidth > 0 && inner.scrollWidth > inner.clientWidth + 1) {
          // Only flag as tail-clip bug when cell still has unused space inside td (> 16px)
          const tdRect = td.getBoundingClientRect()
          const triggerRect = trigger.getBoundingClientRect()
          if (tdRect.right - triggerRect.right > 16) {
            inlineEditTailClips.push(
              `${trigger.getAttribute('data-testid') ?? 'inline'}: "${(inner.textContent ?? '').trim()}" (scroll=${inner.scrollWidth}, client=${inner.clientWidth})`,
            )
          }
        }
      }
    }

    const hscrollRect = hscrollEl?.getBoundingClientRect() ?? null
    const footerRect = footerEl?.getBoundingClientRect() ?? null
    const hscrollVisible = hscrollRect !== null && hscrollRect.width > 40 && hscrollRect.height >= 6
    const hscrollOverlapsFooter =
      hscrollVisible
      && footerRect !== null
      && footerRect.width > 0
      && hscrollRect.bottom > footerRect.top + 1
      && hscrollRect.top < footerRect.bottom - 1

    const actionsShadow = actionsCell ? window.getComputedStyle(actionsCell).boxShadow : 'none'

    return {
      rowCount: rows.length,
      pageOverflowPx: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
      tableClientWidth: contentEl?.clientWidth ?? 0,
      tableScrollWidth: contentEl?.scrollWidth ?? 0,
      silentHardClips,
      inlineEditTailClips,
      hscrollVisible,
      hscrollOverlapsFooter,
      hasActions: actionsCell !== null,
      actionsHasShadow: actionsCell?.classList.contains('has-shadow') ?? false,
      actionsBoxShadow: actionsShadow,
    }
  })
}

async function assertCommonLayoutInvariants(page: Page, routePath: string): Promise<LayoutAuditReport> {
  const report = await auditDesktopListLayout(page)
  expect(report.rowCount, `${routePath}: expected rendered rows`).toBeGreaterThan(0)
  expect(report.pageOverflowPx, `${routePath}: outer page must not horizontally overflow`).toBeLessThanOrEqual(1)
  expect(report.silentHardClips, `${routePath}: silent mid-character hard clips found`).toEqual([])
  expect(report.inlineEditTailClips, `${routePath}: inline-edit cells clipped despite spare space`).toEqual([])

  const isOverflowing = report.tableScrollWidth > report.tableClientWidth + 2
  if (isOverflowing) {
    expect(report.hscrollVisible, `${routePath}: overflowing table must show docked horizontal scrollbar`).toBe(true)
    expect(report.hscrollOverlapsFooter, `${routePath}: docked horizontal scrollbar must not overlap pagination footer`).toBe(false)
    if (report.hasActions) {
      expect(report.actionsHasShadow, `${routePath}: right actions column must show shadow while scrollable right`).toBe(true)
      expect(report.actionsBoxShadow, `${routePath}: right actions box-shadow must be rendered`).not.toBe('none')
    }
    // Scroll to the rightmost end and confirm last data column is completely uncovered by sticky actions
    const hscroll = page.locator('[data-testid="data-table-hscroll-bar"]').first()
    await hscroll.focus()
    await page.keyboard.press('End')
    await page.waitForTimeout(150)

    const scrolledCheck = await page.evaluate(() => {
      const contentEl = document.querySelector<HTMLElement>('.data-table-content')
      const contentRect = contentEl?.getBoundingClientRect() ?? null
      const firstRow = document.querySelector<HTMLElement>('table.data-table tbody tr.data-table-row')
      const selCell = firstRow?.querySelector<HTMLElement>('td.data-table-selection-cell')
      const leftFixed = firstRow?.querySelector<HTMLElement>('td.fixed-left')
      const actionsCell = firstRow?.querySelector<HTMLElement>('td.data-table-actions-cell')
      const dataCells = Array.from(
        firstRow?.querySelectorAll<HTMLElement>('td.data-table-cell:not(.data-table-selection-cell):not(.data-table-actions-cell)') ?? [],
      )
      const lastDataCell = dataCells[dataCells.length - 1]
      const lastRect = lastDataCell?.getBoundingClientRect() ?? null
      const actionsRect = actionsCell?.getBoundingClientRect() ?? null
      const leadingStickyRect = (selCell ?? leftFixed)?.getBoundingClientRect() ?? null
      return {
        scrollLeft: contentEl?.scrollLeft ?? 0,
        leftHasShadow: leftFixed?.classList.contains('has-shadow') ?? false,
        leftBoxShadow: leftFixed ? window.getComputedStyle(leftFixed).boxShadow : 'none',
        lastDataRight: lastRect?.right ?? 0,
        actionsLeft: actionsRect?.left ?? 0,
        actionsRight: actionsRect?.right ?? 0,
        hasActions: actionsRect !== null && actionsRect.width > 0,
        contentLeft: contentRect?.left ?? 0,
        contentClientRight: (contentRect?.left ?? 0) + (contentEl?.clientWidth ?? 0),
        leadingStickyLeft: leadingStickyRect?.left ?? 0,
        hasLeadingSticky: leadingStickyRect !== null,
      }
    })

    expect(scrolledCheck.scrollLeft, `${routePath}: table should scroll right via docked scrollbar`).toBeGreaterThan(0)
    expect(scrolledCheck.leftHasShadow, `${routePath}: left fixed column must show shadow after scrolling right`).toBe(true)
    expect(scrolledCheck.leftBoxShadow, `${routePath}: left fixed box-shadow must be rendered`).not.toBe('none')
    if (scrolledCheck.hasLeadingSticky) {
      expect(
        scrolledCheck.leadingStickyLeft,
        `${routePath}: leading sticky column must sit flush with scrollport left edge (no peeking gap)`,
      ).toBeLessThanOrEqual(scrolledCheck.contentLeft + 1)
    }
    if (scrolledCheck.hasActions) {
      expect(
        scrolledCheck.actionsRight,
        `${routePath}: sticky actions column must sit flush with scrollport right edge (no peeking gap)`,
      ).toBeGreaterThanOrEqual(scrolledCheck.contentClientRight - 1)
      expect(
        scrolledCheck.lastDataRight,
        `${routePath}: rightmost data column must clear sticky actions column at max scroll`,
      ).toBeLessThanOrEqual(scrolledCheck.actionsLeft + 2)
    }
    // Reset scroll back to left edge so subsequent page checks start from resting state
    await page.keyboard.press('Home')
    await hscroll.evaluate((el) => (el as HTMLElement).blur())
    await page.waitForTimeout(150)
  }
  return report
}

test.describe('CRM-334 Desktop List Adaptive Width & Anti-Clipping Audit', () => {
  test.beforeEach(async ({ page }) => {
    await setupDeterministicApiMocks(page)
  })

  test('Customers list: adaptive widths, unclipped status/license/inline-edit (resting + hover), overflow tooltip, and narrow overflow cue', async ({ page }) => {
    // 1. Wide desktop (1680x950): status, license, and inline-edit city/industry fully visible
    await page.setViewportSize({ width: 1680, height: 950 })
    await page.goto('/customers')
    await assertCommonLayoutInvariants(page, '/customers@1680')

    // Compound status text ("新购 · 初步接洽") must not be clipped
    const statusHint = page.locator('.customer-status-stage-hint').first()
    await expect(statusHint).toContainText('新购 · 初步接洽')
    const statusClip = await statusHint.evaluate((el) => ({
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
    }))
    expect(statusClip.scrollWidth).toBeLessThanOrEqual(statusClip.clientWidth + 1)

    // Inline-editable city ("无锡") must not clip last char both resting AND on hover (with pencil visible)
    const cityTrigger = page.getByTestId('customer-inline-city-cust_2-trigger')
    await expect(cityTrigger).toContainText('无锡')
    await cityTrigger.hover()
    await page.waitForTimeout(220)
    const hoveredCityCheck = await cityTrigger.evaluate((el) => {
      const span = el.querySelector<HTMLElement>('span')
      return {
        scrollWidth: span?.scrollWidth ?? 0,
        clientWidth: span?.clientWidth ?? 0,
      }
    })
    expect(hoveredCityCheck.scrollWidth).toBeLessThanOrEqual(hoveredCityCheck.clientWidth + 1)

    // Hovering non-truncated short cell ("无锡") must NOT open overflow tooltip
    await expect(page.getByTestId('data-table-overflow-tooltip')).toHaveCount(0)

    // 2. Standard 1440x900: long customer name ellipsizes and opens unified overflow tooltip on hover
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.waitForTimeout(300)
    await assertCommonLayoutInvariants(page, '/customers@1440')

    const longNameEl = page.locator('[data-testid="customer-account-name"]', {
      hasText: '厦门极光跨境物流信息科技有限公司',
    })
    const longNameMetrics = await longNameEl.evaluate((el) => ({
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
      textOverflow: window.getComputedStyle(el).textOverflow,
    }))
    if (longNameMetrics.scrollWidth > longNameMetrics.clientWidth + 1) {
      expect(longNameMetrics.textOverflow).toBe('ellipsis')
      await longNameEl.hover()
      await expect(page.getByTestId('data-table-overflow-tooltip')).toBeVisible()
      await expect(page.getByTestId('data-table-overflow-tooltip')).toContainText('厦门极光跨境物流信息科技有限公司')
      await page.mouse.move(10, 10)
      await expect(page.getByTestId('data-table-overflow-tooltip')).toHaveCount(0)
    }

    // 3. Narrow laptop (1280x800): overflowing table shows docked scrollbar, sticky shadows (even on hover!), and clears actions at right end
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.waitForTimeout(350)
    const narrowReport = await assertCommonLayoutInvariants(page, '/customers@1280')
    expect(narrowReport.tableScrollWidth).toBeGreaterThan(narrowReport.tableClientWidth + 2)
    expect(narrowReport.hscrollVisible).toBe(true)

    // Hover row at narrow width -> sticky actions shadow must NOT disappear on hover
    await page.locator('table.data-table tbody tr.data-table-row').first().hover()
    await page.waitForTimeout(100)
    const hoverShadow = await page.locator('table.data-table tbody tr.data-table-row td.data-table-actions-cell').first().evaluate(
      (el) => window.getComputedStyle(el).boxShadow,
    )
    expect(hoverShadow).not.toBe('none')
  })

  test('Leads & Opportunities: adaptive widths and zero tail-clipping on inline-editable cells', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/leads')
    await assertCommonLayoutInvariants(page, '/leads@1440')

    const leadCity = page.getByTestId('lead-inline-city-lead_1-trigger')
    await expect(leadCity).toContainText('无锡')
    await leadCity.hover()
    await page.waitForTimeout(220)
    const leadCityClip = await leadCity.evaluate((el) => {
      const span = el.querySelector<HTMLElement>('span')
      return { scrollWidth: span?.scrollWidth ?? 0, clientWidth: span?.clientWidth ?? 0 }
    })
    expect(leadCityClip.scrollWidth).toBeLessThanOrEqual(leadCityClip.clientWidth + 1)

    await page.goto('/opportunities')
    await assertCommonLayoutInvariants(page, '/opportunities@1440')

    await page.setViewportSize({ width: 1280, height: 800 })
    await page.waitForTimeout(300)
    await assertCommonLayoutInvariants(page, '/opportunities@1280')
  })

  test('Contracts, PaymentPlans, PaymentRecords, Invoices & BusinessJourneys (with progress bar floor)', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })

    for (const routePath of ['/contracts', '/payments/plans', '/payments/records', '/invoices']) {
      await page.goto(routePath)
      await assertCommonLayoutInvariants(page, `${routePath}@1440`)
    }

    await page.goto('/business-journeys')
    await assertCommonLayoutInvariants(page, '/business-journeys@1440')
    // Progress bars must NOT collapse to 0px under max-content measurement
    const progressWidths = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>('table.data-table tbody [role="progressbar"]')).map(
        (el) => Math.round(el.getBoundingClientRect().width),
      ),
    )
    expect(progressWidths.length).toBeGreaterThan(0)
    for (const width of progressWidths) {
      expect(width).toBeGreaterThanOrEqual(40)
    }
  })

  test('ApprovalCenter, CustomerTracking, CampaignLists (wide + narrow), and Settings lists', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })

    for (const routePath of ['/approvals', '/customer-tracking', '/settings/members', '/settings/products']) {
      await page.goto(routePath)
      await assertCommonLayoutInvariants(page, `${routePath}@1440`)
    }

    await page.goto('/campaigns')
    await assertCommonLayoutInvariants(page, '/campaigns@1440')
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.waitForTimeout(300)
    await assertCommonLayoutInvariants(page, '/campaigns@1280')
  })
})
