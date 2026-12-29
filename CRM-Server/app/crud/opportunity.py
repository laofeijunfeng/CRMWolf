from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Integer, and_, cast, func, or_
from sqlalchemy.orm import Query, Session, selectinload

from app.constants.business_types import BusinessType
from app.constants.opportunity_loss import CONTRACT_LOSS_BLOCK_REASON
from app.core.exceptions import ConflictException
from app.core.list_query import (
    FilterCondition,
    ListQueryContext,
    SortCondition,
    apply_search,
    build_optional_list_query,
    uses_unified_list_query,
    without_filter_field,
)
from app.core.list_query.catalogs import OPPORTUNITIES_LIST_QUERY_CATALOG
from app.models.customer import Customer
from app.models.opportunity import Opportunity, OpportunityProductModule, OpportunityStage, OpportunityStatus
from app.models.product import ProductModule
from app.schemas.opportunity import (
    LicenseTypeEnum,
    OpportunityCreate,
    OpportunityLose,
    OpportunityStageCreate,
    OpportunityStageUpdate,
    OpportunityUpdate,
    OpportunityWin,
)
from app.services.assistant.crm_effects import (
    AssistantCRMCommand,
    AssistantCRMStaleTarget,
    checked_effect,
    record_effect,
)
from app.services.business_number_generator import BusinessNumberGenerator
from app.services.customer_analysis_rules import non_revoked_contract_clause
from app.utils.approval_delete_guard import assert_deletable_approval_resource
from app.utils.time import business_now

if TYPE_CHECKING:
    from app.models.procurement import OpportunityStageSnapshot, ProcurementStageTemplate


def _split_csv(value: str | None) -> list[str]:
    if value is None:
        return []
    return [item.strip() for item in str(value).split(",") if item.strip()]


def _split_int_csv(value: str | None) -> list[int]:
    values = []
    for item in _split_csv(value):
        try:
            values.append(int(item))
        except ValueError:
            continue
    return values


def _bump_opportunity_version(opportunity: Opportunity) -> None:
    """Advance the aggregate version after a persisted opportunity mutation."""
    opportunity.version = int(getattr(opportunity, "version", 1) or 1) + 1

def _lock_opportunity(db: Session, opportunity_id: int, team_id: int | None = None) -> Opportunity | None:
    """Lock the customer before its opportunity; recheck the binding under the row lock."""
    with db.no_autoflush:
        binding = db.query(Opportunity.team_id, Opportunity.customer_id).filter(
            Opportunity.id == opportunity_id,
        ).first()
        if binding is None or (team_id is not None and binding.team_id != team_id):
            return None
        opportunity = db.query(Opportunity).filter(
            Opportunity.id == opportunity_id, Opportunity.team_id == binding.team_id,
        ).populate_existing().with_for_update().one_or_none()
        if opportunity is None or opportunity.customer_id != binding.customer_id:
            raise ValueError("商机客户归属已变更，请重试")
        return opportunity


def _procurement_start_stage(
    db: Session, opportunity: Opportunity, method_id: int | None
) -> "ProcurementStageTemplate":
    """Resolve the stage an opportunity enters when its procurement method changes."""
    from app.crud.procurement import procurement_stage_template_crud
    from app.models.procurement import ProcurementMethod

    if method_id is None:
        raise ValueError("采购方式不能为空")
    if opportunity.status != OpportunityStatus.FOLLOWING.value:
        raise ValueError("只有跟进中的商机可以修改采购方式")
    team_id = int(opportunity.team_id)
    method = db.query(ProcurementMethod).filter(
        ProcurementMethod.id == method_id,
        or_(ProcurementMethod.team_id == team_id, ProcurementMethod.team_id.is_(None)),
    ).one_or_none()
    if method is None:
        raise ValueError("采购方式不存在")
    if method.is_active != 1:
        raise ValueError("所选采购方式已停用，无法切换")
    stages = procurement_stage_template_crud.get_by_method(db, method_id, team_id)
    if not stages:
        raise ValueError("所选采购方式未配置阶段，无法切换")
    return next((stage for stage in stages if stage.is_default_start), stages[0])


def _enter_stage(
    db: Session,
    opportunity: Opportunity,
    stage: "ProcurementStageTemplate",
    current_snapshot: "OpportunityStageSnapshot | None",
    operator_id: str | None,
) -> "OpportunityStageSnapshot":
    """Close the current snapshot and make `stage` current; the caller bumps the version and commits."""
    from app.models.procurement import OpportunityStageSnapshot
    from app.services.deal_journey_service import deal_journey_service

    if current_snapshot is not None:
        current_snapshot.exited_at = business_now()
    snapshot = OpportunityStageSnapshot(
        team_id=opportunity.team_id,
        opportunity_id=opportunity.id,
        procurement_stage_template_id=stage.id,
        stage_name=stage.stage_name,
        win_probability=stage.win_probability,
        template_sort_order=stage.sort_order,
        template_code=stage.template_code,
        snapshot_version=stage.version,
        entered_at=business_now(),
    )
    db.add(snapshot)
    db.flush()
    opportunity.current_stage_snapshot_id = snapshot.id
    opportunity.current_stage_name = snapshot.stage_name
    opportunity.current_win_probability = snapshot.win_probability
    opportunity.current_stage_entered_at = snapshot.entered_at
    opportunity.win_probability = snapshot.win_probability
    deal_journey_service.record_opportunity_stage_changed(db, opportunity, snapshot, operator_id)
    return snapshot


def _close_open_stage_snapshot(db: Session, opportunity: Opportunity) -> None:
    """Close any open stage snapshot when an opportunity enters a terminal status (won/lost)."""
    if getattr(opportunity, "current_stage_snapshot_id", None) is None:
        return
    from app.models.procurement import OpportunityStageSnapshot

    now = business_now()
    open_snapshots = (
        db.query(OpportunityStageSnapshot)
        .filter(
            OpportunityStageSnapshot.team_id == opportunity.team_id,
            OpportunityStageSnapshot.opportunity_id == opportunity.id,
            OpportunityStageSnapshot.exited_at.is_(None),
        )
        .all()
    )
    for snap in open_snapshots:
        snap.exited_at = now



class OpportunityStageCRUD:
    def get_by_id(self, db: Session, stage_id: int) -> OpportunityStage | None:
        return db.query(OpportunityStage).filter(OpportunityStage.id == stage_id).first()

    def get_by_code(self, db: Session, stage_code: str, team_id: int | None = None) -> OpportunityStage | None:
        query = db.query(OpportunityStage).filter(OpportunityStage.stage_code == stage_code)
        if team_id is not None:
            query = query.filter(OpportunityStage.team_id == team_id)
        return query.first()

    def get_all_active(self, db: Session, team_id: int | None = None) -> list[OpportunityStage]:
        query = db.query(OpportunityStage).filter(OpportunityStage.is_active == 1)
        if team_id is not None:
            query = query.filter(OpportunityStage.team_id == team_id)
        return query.order_by(OpportunityStage.sort_order).all()

    def get_multi(
        self,
        db: Session,
        team_id: int | None = None,
        skip: int = 0,
        limit: int = 100,
        is_active: int | None = None
    ) -> tuple[list[OpportunityStage], int]:
        query = db.query(OpportunityStage)

        if team_id is not None:
            query = query.filter(OpportunityStage.team_id == team_id)
        if is_active is not None:
            query = query.filter(OpportunityStage.is_active == is_active)

        total = query.count()
        stages = query.order_by(OpportunityStage.sort_order).offset(skip).limit(limit).all()

        return stages, total

    def create(self, db: Session, obj_in: OpportunityStageCreate, team_id: int) -> OpportunityStage:
        stage_data = obj_in.model_dump()
        stage_data['team_id'] = team_id
        db_obj = OpportunityStage(**stage_data)
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def update(self, db: Session, db_obj: OpportunityStage, obj_in: OpportunityStageUpdate) -> OpportunityStage:
        update_data = obj_in.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(db_obj, field, value)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def delete(self, db: Session, stage_id: int) -> bool:
        stage = self.get_by_id(db, stage_id)
        if stage:
            db.delete(stage)
            db.commit()
            return True
        return False



class OpportunityCRUD:
    def _query(self, db: Session):
        return db.query(Opportunity).options(
            selectinload(Opportunity.product),
            selectinload(Opportunity.module_links).selectinload(OpportunityProductModule.module),
        )

    def get_by_id(self, db: Session, opportunity_id: int, team_id: int | None = None) -> Opportunity | None:
        query = self._query(db).filter(Opportunity.id == opportunity_id)
        if team_id is not None:
            query = query.filter(Opportunity.team_id == team_id)
        return query.first()

    def get_by_public_id(self, db: Session, public_id: str, team_id: int | None = None) -> Opportunity | None:
        query = self._query(db).filter(Opportunity.public_id == public_id)
        if team_id is not None:
            query = query.filter(Opportunity.team_id == team_id)
        return query.first()

    def get_by_customer_id(
        self,
        db: Session,
        customer_id: int,
        team_id: int | None = None,
        skip: int = 0,
        limit: int = 100
    ) -> tuple[list[Opportunity], int]:
        query = self._query(db).filter(Opportunity.customer_id == customer_id)
        if team_id is not None:
            query = query.filter(Opportunity.team_id == team_id)
        total = query.count()
        opportunities = query.order_by(Opportunity.created_time.desc()).offset(skip).limit(limit).all()
        return opportunities, total

    def search_by_name(
        self,
        db: Session,
        keyword: str,
        team_id: int,
        limit: int = 5,
    ) -> list[Opportunity]:
        """
        按名称关键词搜索商机（Agent 专用）

        Args:
            db: 数据库会话
            keyword: 搜索关键词
            team_id: 团队 ID（必传，遵循规范）
            limit: 返回数量限制

        Returns:
            List[Opportunity]: 商机列表

        遵循规范：
        - CRUD 统一入口
        - team_id 必传
        - 不直接 query
        """
        from sqlalchemy import or_

        query = self._query(db).filter(
            and_(
                Opportunity.team_id == team_id,
                or_(
                    Opportunity.opportunity_name.like(f"%{keyword}%"),
                    Opportunity.customer.has(Customer.account_name.like(f"%{keyword}%")),
                )
            )
        )

        opportunities = query.order_by(Opportunity.created_time.desc()).limit(limit).all()

        return opportunities


    def build_population_query(
        self,
        db: Session,
        *,
        team_id: int,
        status: str | None = None,
        status_exclude: str | None = None,
        stage_id: int | None = None,
        owner_id: str | None = None,
        owner_id_exclude: str | None = None,
        customer_id: int | None = None,
        keyword: str | None = None,
        customer_keyword: str | None = None,
        search: str | None = None,
        license_type: str | None = None,
        license_type_exclude: str | None = None,
        purchase_type: str | None = None,
        purchase_type_exclude: str | None = None,
        stage_name: str | None = None,
        expected_closing_date_start: date | None = None,
        expected_closing_date_end: date | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> Query[Opportunity]:
        query = self._query(db).filter(Opportunity.team_id == team_id)
        context = ListQueryContext(db=db, team_id=team_id, current_user_id=owner_id)
        if uses_unified_list_query(filters=filters, sorts=sorts):
            effective_filters = filters
            status_values = _split_int_csv(status)
            if status_values:
                query = query.filter(Opportunity.status.in_(status_values))
                effective_filters = without_filter_field(filters, "status")
            if owner_id is not None:
                query = query.filter(Opportunity.owner_id.in_(_split_csv(owner_id)))
            if customer_id is not None:
                query = query.filter(Opportunity.customer_id == customer_id)
            _, ordered = build_optional_list_query(
                query, OPPORTUNITIES_LIST_QUERY_CATALOG, filters=effective_filters,
                sorts=sorts, context=context, search=search,
            )
            return ordered.order_by(Opportunity.id.asc())

        status_values = _split_int_csv(status)
        if status_values:
            query = query.filter(Opportunity.status.in_(status_values))
        status_exclude_values = _split_int_csv(status_exclude)
        if status_exclude_values:
            query = query.filter(Opportunity.status.notin_(status_exclude_values))
        if stage_id is not None:
            query = query.filter(Opportunity.procurement_stage_id == stage_id)
        if owner_id is not None:
            query = query.filter(Opportunity.owner_id.in_(_split_csv(owner_id)))
        if owner_id_exclude:
            query = query.filter(Opportunity.owner_id.notin_(_split_csv(owner_id_exclude)))
        if customer_id is not None:
            query = query.filter(Opportunity.customer_id == customer_id)
        if keyword:
            query = query.filter(Opportunity.opportunity_name.like(f"%{keyword}%"))
        if customer_keyword:
            query = query.filter(Opportunity.customer.has(Customer.account_name.like(f"%{customer_keyword}%")))
        query = apply_search(query, OPPORTUNITIES_LIST_QUERY_CATALOG, search, context=context)
        if license_type:
            query = query.filter(Opportunity.license_type.in_(_split_csv(license_type)))
        if license_type_exclude:
            query = query.filter(Opportunity.license_type.notin_(_split_csv(license_type_exclude)))
        if purchase_type:
            query = query.filter(Opportunity.purchase_type.in_(_split_csv(purchase_type)))
        if purchase_type_exclude:
            query = query.filter(Opportunity.purchase_type.notin_(_split_csv(purchase_type_exclude)))
        if stage_name:
            query = query.filter(Opportunity.current_stage_name.like(f"%{stage_name}%"))
        if expected_closing_date_start:
            query = query.filter(Opportunity.expected_closing_date >= expected_closing_date_start)
        if expected_closing_date_end:
            query = query.filter(Opportunity.expected_closing_date <= expected_closing_date_end)
        allowed = {
            "created_time", "opportunity_name", "customer_name", "total_amount",
            "status", "license_type", "purchase_type", "expected_closing_date",
            "stage_name", "owner_id",
        }
        if order_by in allowed and order_dir:
            if order_by == "customer_name":
                query = query.join(Customer, Opportunity.customer_id == Customer.id)
                column = Customer.account_name
            elif order_by == "stage_name":
                column = Opportunity.current_stage_name
            else:
                column = getattr(Opportunity, order_by)
            query = query.order_by(column.desc() if order_dir.lower() == "desc" else column.asc())
        else:
            query = query.order_by(Opportunity.created_time.desc())
        return query

    def build_list_query(
        self,
        db: Session,
        *,
        team_id: int,
        status: str | None = None,
        owner_id: str | None = None,
        customer_id: int | None = None,
        search: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> Query[Opportunity]:
        """Return the filtered, ordered opportunity query without count or pagination."""
        effective_status = status
        effective_filters = filters
        if status is not None and not _split_int_csv(status):
            effective_status = None
            effective_filters = without_filter_field(filters, "status")
        return self.build_population_query(
            db,
            team_id=team_id,
            status=effective_status,
            owner_id=owner_id,
            customer_id=customer_id,
            search=search,
            filters=effective_filters,
            sorts=sorts,
        )

    def get_multi(
        self,
        db: Session,
        team_id: int,
        skip: int = 0,
        limit: int = 100,
        status: str | None = None,
        status_exclude: str | None = None,
        stage_id: int | None = None,
        owner_id: str | None = None,
        owner_id_exclude: str | None = None,
        customer_id: int | None = None,
        keyword: str | None = None,
        customer_keyword: str | None = None,
        search: str | None = None,
        license_type: str | None = None,
        license_type_exclude: str | None = None,
        purchase_type: str | None = None,
        purchase_type_exclude: str | None = None,
        stage_name: str | None = None,
        expected_closing_date_start: date | None = None,
        expected_closing_date_end: date | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> tuple[list[Opportunity], int]:
        query = self.build_population_query(
            db,
            team_id=team_id,
            status=status,
            status_exclude=status_exclude,
            stage_id=stage_id,
            owner_id=owner_id,
            owner_id_exclude=owner_id_exclude,
            customer_id=customer_id,
            keyword=keyword,
            customer_keyword=customer_keyword,
            search=search,
            license_type=license_type,
            license_type_exclude=license_type_exclude,
            purchase_type=purchase_type,
            purchase_type_exclude=purchase_type_exclude,
            stage_name=stage_name,
            expected_closing_date_start=expected_closing_date_start,
            expected_closing_date_end=expected_closing_date_end,
            order_by=order_by,
            order_dir=order_dir,
            filters=filters,
            sorts=sorts,
        )
        total = query.order_by(None).count()
        opportunities = query.offset(skip).limit(limit).all()
        return opportunities, total

    def create(self, db: Session, obj_in: OpportunityCreate, creator_id: str, team_id: int) -> Opportunity:
        db_obj = self.create_without_commit(db, obj_in, creator_id, team_id)
        db.commit()
        db.refresh(db_obj)
        self.log_created(db, db_obj, creator_id, team_id)
        return db_obj

    def create_without_commit(
        self, db: Session, obj_in: OpportunityCreate, creator_id: str, team_id: int
    ) -> Opportunity:
        from app.crud.procurement import procurement_stage_template_crud
        from app.crud.product import product_crud
        from app.models.procurement import OpportunityStageSnapshot
        from app.services.deal_journey_service import deal_journey_service
        from app.services.pricing import pricing_service

        product_crud.lock_catalog_team(db, team_id)
        customer = db.query(Customer).filter(
            Customer.id == obj_in.customer_id,
            Customer.team_id == team_id,
        ).one_or_none()
        if customer is None:
            raise ValueError("客户不存在")
        from app.services.trade_party import default_trade_party_id

        # 交易主体在创建时快照: 未显式指定则取客户默认; 两者都没有即客户自己 (NULL)。
        trade_party_customer_id: int | None = (
            int(obj_in.trade_party_customer_id) if obj_in.trade_party_customer_id is not None else None
        )
        if trade_party_customer_id is None:
            trade_party_customer_id = default_trade_party_id(db, team_id, int(customer.id))

        # 1. 确定采购方式
        if obj_in.procurement_method_id is not None:
            procurement_method_id = obj_in.procurement_method_id
        else:
            if customer.default_procurement_method_id:
                procurement_method_id = customer.default_procurement_method_id
            else:
                raise ValueError("未指定采购方式，且客户无默认采购方式")
        
        # 2. 确定初始阶段
        if obj_in.stage_id is not None:
            stage = procurement_stage_template_crud.get(db, obj_in.stage_id)
            if not stage:
                raise ValueError("指定的阶段不存在")
            if stage.procurement_method_id != procurement_method_id:
                raise ValueError("指定的阶段不属于所选采购方式")
        else:
            stage = procurement_stage_template_crud.get_default_stage(db, procurement_method_id)
            if not stage:
                raise ValueError(f"采购方式 {procurement_method_id} 没有配置默认起始阶段")
        
        # 3. 创建商机基础数据
        opportunity_data = {
            'opportunity_number': BusinessNumberGenerator.generate('OPP', db),
            'opportunity_name': self._build_opportunity_name(obj_in, customer),
            'customer_id': obj_in.customer_id,
            'trade_party_customer_id': trade_party_customer_id,
            'procurement_method_id': procurement_method_id,
            'total_amount': obj_in.total_amount,
            'user_count': obj_in.user_count,
            'license_type': obj_in.license_type.value,
            'subscription_years': obj_in.subscription_years,
            'purchase_type': obj_in.purchase_type.value,
            'decision_maker_count': obj_in.decision_maker_count,
            'expected_closing_date': obj_in.expected_closing_date,
            'owner_id': obj_in.owner_id if obj_in.owner_id else creator_id,  # 创建人自动成为负责人
            'creator_id': creator_id,
            'team_id': team_id,
            'status': 0,
            'win_probability': stage.win_probability
        }
        
        # 4. 计算单价
        unit_price = pricing_service.calculate_unit_price(
            total_amount=obj_in.total_amount,
            user_count=obj_in.user_count,
            license_type=obj_in.license_type,
            subscription_years=obj_in.subscription_years or 1
        )
        opportunity_data['unit_price'] = float(unit_price)
        # 5. 创建商机对象
        db_obj = Opportunity(**opportunity_data)
        db.add(db_obj)
        db.flush()
        
        # 6. 创建初始阶段快照
        snapshot = OpportunityStageSnapshot(
            team_id=team_id,
            opportunity_id=db_obj.id,
            procurement_stage_template_id=stage.id,
            stage_name=stage.stage_name,
            win_probability=stage.win_probability,
            template_sort_order=stage.sort_order,
            template_code=stage.template_code,
            snapshot_version=stage.version,
            entered_at=business_now()
        )
        db.add(snapshot)
        db.flush()
        
        # 7. 更新商机的当前阶段信息
        db_obj.current_stage_snapshot_id = snapshot.id
        db_obj.current_stage_name = snapshot.stage_name
        db_obj.current_win_probability = snapshot.win_probability
        db_obj.current_stage_entered_at = snapshot.entered_at

        deal_journey_service.record_opportunity_created(db, db_obj, creator_id)
        deal_journey_service.record_opportunity_stage_changed(
            db, db_obj, snapshot, creator_id, is_initial_stage=True
        )
        self.assign_product(
            db,
            db_obj,
            team_id=team_id,
            product_public_id=obj_in.product_public_id,
            module_public_ids=obj_in.product_module_public_ids,
            _creating=True,
        )

        return db_obj

    @staticmethod
    def _build_opportunity_name(obj_in: OpportunityCreate, customer: Customer) -> str:
        if obj_in.opportunity_name and obj_in.opportunity_name.strip():
            return obj_in.opportunity_name.strip()
        customer_name = (customer.account_name or "").strip() or f"客户 #{obj_in.customer_id}"
        user_count = obj_in.user_count or 1
        if obj_in.license_type == LicenseTypeEnum.SUBSCRIPTION:
            suffix = f"{user_count}人-订阅{obj_in.subscription_years or 1}年"
        else:
            suffix = f"{user_count}人-买断"
        max_customer_name_length = max(1, 255 - len(suffix) - 1)
        return f"{customer_name[:max_customer_name_length]}-{suffix}"

    def log_created(self, db: Session, db_obj: Opportunity, creator_id: str, team_id: int) -> None:
        from app.crud.user import user_crud
        from app.services.operation_log_service import operation_log_service

        operator = user_crud.get_by_id(db, int(creator_id))
        operator_name = operator.name if operator else None

        operation_log_service.log(
            db=db,
            event_type="OPPORTUNITY_CREATED",
            event_action="CREATE",
            resource_type="CUSTOMER",
            resource_id=db_obj.customer_id,
            secondary_resource_type="OPPORTUNITY",
            secondary_resource_id=db_obj.id,
            operator_id=creator_id,
            operator_name=operator_name,
            content={
                "opportunityName": db_obj.opportunity_name,
                "expectedAmount": float(db_obj.total_amount),
                "procurementMethodId": db_obj.procurement_method_id,
                "currentStage": db_obj.current_stage_name,
                "customerId": db_obj.customer_id
            },
            team_id=team_id
        )

    def update(
        self, db: Session, db_obj: Opportunity, obj_in: OpportunityUpdate, operator_id: str | None = None,
    ) -> Opportunity:
        update_data = obj_in.model_dump(exclude_unset=True)
        expected_version = update_data.pop("expected_version", None)
        if "product_public_id" in update_data or "product_module_public_ids" in update_data:
            from app.crud.product import product_crud

            product_crud.lock_catalog_team(db, int(db_obj.team_id))
        db_obj = _lock_opportunity(db, db_obj.id, team_id=int(db_obj.team_id))
        if db_obj is None:
            raise ValueError("商机不存在")
        if expected_version is not None and db_obj.version != expected_version:
            raise ConflictException("该记录已被他人修改，请刷新后重试")
        start_stage = None
        if (
            "procurement_method_id" in update_data
            and update_data["procurement_method_id"] != db_obj.procurement_method_id
        ):
            # Validate before mutating so a rejected switch leaves method and stage untouched.
            start_stage = _procurement_start_stage(db, db_obj, update_data["procurement_method_id"])
        from app.services.pricing import pricing_service

        product_fields_set = "product_public_id" in update_data or "product_module_public_ids" in update_data
        product_public_id = update_data.pop("product_public_id", None)
        module_public_ids = update_data.pop("product_module_public_ids", None)
        changed = any(
            Decimal(str(getattr(db_obj, field))) != Decimal(str(value))
            if field in {"total_amount", "unit_price"} and value is not None
            else getattr(db_obj, field) != value
            for field, value in update_data.items()
        )

        pricing_fields = ['total_amount', 'user_count', 'license_type', 'subscription_years']
        should_recalculate = any(field in update_data for field in pricing_fields)

        if should_recalculate:
            total_amount = update_data.get('total_amount', db_obj.total_amount)
            user_count = update_data.get('user_count', db_obj.user_count)
            license_type = update_data.get('license_type', db_obj.license_type)
            subscription_years = update_data.get('subscription_years', db_obj.subscription_years)

            unit_price = pricing_service.calculate_unit_price(
                total_amount=float(total_amount),
                user_count=int(user_count),
                license_type=str(license_type),
                subscription_years=int(subscription_years) if subscription_years else 1
            )
            update_data['unit_price'] = float(unit_price)
            changed = changed or Decimal(str(db_obj.unit_price)) != Decimal(str(unit_price))

        for field, value in update_data.items():
            setattr(db_obj, field, value)
        if start_stage is not None:
            from app.models.procurement import OpportunityStageSnapshot

            current_snapshot = db.query(OpportunityStageSnapshot).filter(
                OpportunityStageSnapshot.id == db_obj.current_stage_snapshot_id,
                OpportunityStageSnapshot.team_id == db_obj.team_id,
            ).one_or_none()
            _enter_stage(db, db_obj, start_stage, current_snapshot, operator_id)
        previous_product_id = db_obj.product_id
        previous_module_ids = {link.product_module_id for link in db_obj.module_links} if product_fields_set else set()
        if product_fields_set:
            self.assign_product(
                db,
                db_obj,
                team_id=int(db_obj.team_id),
                product_public_id=str(product_public_id or ""),
                module_public_ids=list(module_public_ids or []),
                _creating=True,
            )
        product_changed = product_fields_set and (previous_product_id != db_obj.product_id or
                                                  previous_module_ids != {link.product_module_id for link in db_obj.module_links})
        if changed or product_changed:
            _bump_opportunity_version(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def assign_product(
        self,
        db: Session,
        opportunity: Opportunity,
        *,
        team_id: int,
        product_public_id: str,
        module_public_ids: list[str],
        _creating: bool = False,
    ) -> Opportunity:
        from app.crud.product import product_crud
        if not _creating:
            product_crud.lock_catalog_team(db, team_id)
        opportunity = _lock_opportunity(db, opportunity.id, team_id=team_id) if not _creating else opportunity
        if opportunity is None:
            raise ValueError("商机不存在")

        unique_module_ids: list[str] = []
        seen: set[str] = set()
        for public_id in module_public_ids:
            if not public_id or public_id in seen:
                continue
            seen.add(public_id)
            unique_module_ids.append(public_id)
        if not product_public_id:
            from app.crud.product_intent import EMPTY_CATALOG_MESSAGE
            from app.models.product import Product

            with db.no_autoflush:
                has_catalog = db.query(Product.id).filter(
                    Product.team_id == team_id, Product.is_active.is_(True),
                ).with_for_update().first()
            if has_catalog is None:
                raise ValueError(EMPTY_CATALOG_MESSAGE)
            raise ValueError("请选择产品")
        if not unique_module_ids:
            raise ValueError("请至少选择一个产品模块")

        product = product_crud.current_catalog_product(db, team_id, product_public_id)
        if product is None or not bool(product.is_active):
            raise ValueError("产品不存在")

        modules: list[ProductModule] = []
        for public_id in unique_module_ids:
            with db.no_autoflush:
                module = db.query(ProductModule).filter(
                    ProductModule.public_id == public_id, ProductModule.team_id == team_id,
                    ProductModule.product_id == product.id,
                ).populate_existing().with_for_update().one_or_none()
            if module is None or int(module.product_id) != int(product.id):
                raise ValueError("产品模块不属于所选产品")
            if not bool(module.is_active):
                raise ValueError("产品模块已停用")
            modules.append(module)

        product_changed = opportunity.product_id != product.id or {
            link.product_module_id for link in opportunity.module_links
        } != {module.id for module in modules}
        if not product_changed:
            return opportunity
        if not _creating:
            _bump_opportunity_version(opportunity)
        opportunity.product_id = product.id
        opportunity.product = product
        opportunity.module_links.clear()
        db.flush()
        for module in modules:
            opportunity.module_links.append(
                OpportunityProductModule(
                    opportunity_id=opportunity.id,
                    product_module_id=module.id,
                    team_id=team_id,
                    module=module,
                )
            )
        db.flush()
        return opportunity

    def move_to_stage(
        self,
        db: Session,
        opportunity_id: int,
        target_stage_template_id: int,
        operator_id: str,
        assistant_command: AssistantCRMCommand | None = None,
    ) -> Opportunity:
        """推进商机到新阶段"""
        from app.crud.procurement import procurement_stage_template_crud
        from app.crud.user import user_crud
        from app.models.procurement import OpportunityStageSnapshot
        from app.services.operation_log_service import operation_log_service
        
        opportunity = _lock_opportunity(
            db, opportunity_id, team_id=assistant_command.team_id if assistant_command is not None else None,
        )
        if assistant_command is not None:
            if str(assistant_command.actor_id) != str(operator_id):
                raise ValueError("Assistant CRM command actor mismatch")
            with db.no_autoflush:
                existing = checked_effect(db, assistant_command, "opportunity_stage")
            if existing is not None:
                if opportunity is None or existing.target_public_id != opportunity.public_id:
                    db.rollback()
                    raise ValueError("Assistant CRM effect target mismatch")
                return opportunity
            if opportunity is None or assistant_command.expected_version is None or (
                assistant_command.expected_snapshot_id != opportunity.current_stage_snapshot_id
                or assistant_command.expected_version != opportunity.version
            ):
                db.rollback()
                raise AssistantCRMStaleTarget("Assistant CRM stage target changed")
            from app.services.opportunity_presenter import resolve_opportunity_approval_phase

            if resolve_opportunity_approval_phase(db, opportunity, assistant_command.team_id) != "approved":
                db.rollback()
                raise ValueError("商机审批通过后才能进行该操作")
            from app.crud.permission import permission_crud

            permission_codes = {
                permission.code for permission in permission_crud.get_user_permissions(
                    db, assistant_command.actor_id, assistant_command.team_id,
                )
            }
            if "opportunity:edit:all" not in permission_codes and not (
                "opportunity:edit:own" in permission_codes and opportunity.owner_id == str(operator_id)
            ):
                db.rollback()
                raise ValueError("Assistant CRM stage edit permission revoked")
        if not opportunity:
            raise ValueError("商机不存在")
        
        target_stage = procurement_stage_template_crud.get(db, target_stage_template_id)
        if not target_stage:
            raise ValueError("目标阶段不存在")
        
        if target_stage.procurement_method_id != opportunity.procurement_method_id:
            raise ValueError("目标阶段不属于商机的采购方式")
        
        current_snapshot = db.query(OpportunityStageSnapshot).filter(
            OpportunityStageSnapshot.id == opportunity.current_stage_snapshot_id
        ).first()

        stages = procurement_stage_template_crud.get_by_method(
            db,
            opportunity.procurement_method_id,
            opportunity.team_id,
        )
        if current_snapshot:
            next_stages = [
                stage
                for stage in stages
                if stage.sort_order is not None
                and current_snapshot.template_sort_order is not None
                and stage.sort_order > current_snapshot.template_sort_order
            ]
            next_stage = next_stages[0] if next_stages else None
            if not next_stage or int(next_stage.id) != int(target_stage.id):
                raise ValueError("商机阶段只能按采购流程逐阶段推进")
        else:
            default_stage = next((stage for stage in stages if stage.is_default_start), None)
            first_stage = stages[0] if stages else None
            allowed_start_stage = default_stage or first_stage
            if not allowed_start_stage or int(allowed_start_stage.id) != int(target_stage.id):
                raise ValueError("商机起始阶段只能设置为采购流程的默认起始阶段")
        previous_snapshot_id = opportunity.current_stage_snapshot_id
        previous_version = opportunity.version
        new_snapshot = _enter_stage(db, opportunity, target_stage, current_snapshot, operator_id)
        _bump_opportunity_version(opportunity)
        
        if assistant_command is not None:
            try:
                record_effect(
                    db, assistant_command, "opportunity_stage",
                    target_public_id=opportunity.public_id,
                    stage_snapshot_id=new_snapshot.id, previous_snapshot_id=previous_snapshot_id,
                    previous_version=previous_version, resulting_version=opportunity.version,
                )
                db.commit()
            except Exception:
                db.rollback()
                raise
        else:
            db.commit()
        db.refresh(opportunity)
        
        operator = user_crud.get_by_id(db, int(operator_id))
        operator_name = operator.name if operator else None
        
        if target_stage.win_probability == 100:
            from datetime import date as date_type

            from app.schemas.opportunity import OpportunityWin
            
            win_data = OpportunityWin(
                actual_amount=float(opportunity.total_amount),
                actual_closing_date=date_type.today()
            )
            # The stage receipt committed separately; establish the same lock order again.
            opportunity = _lock_opportunity(db, opportunity.id, team_id=opportunity.team_id)
            if opportunity is None:
                raise ValueError("商机不存在")
            if opportunity.current_stage_snapshot_id != new_snapshot.id or opportunity.version != previous_version + 1:
                db.rollback()
                raise AssistantCRMStaleTarget("Opportunity changed after stage target commit")
            opportunity.status = OpportunityStatus.WON.value
            opportunity.actual_amount = win_data.actual_amount
            opportunity.actual_closing_date = win_data.actual_closing_date
            opportunity.win_probability = 100
            _close_open_stage_snapshot(db, opportunity)
            _bump_opportunity_version(opportunity)
            
            if assistant_command is not None:
                try:
                    record_effect(
                        db, assistant_command, "opportunity_auto_won",
                        target_public_id=opportunity.public_id,
                        stage_snapshot_id=new_snapshot.id,
                        previous_snapshot_id=previous_snapshot_id,
                        previous_version=previous_version, resulting_version=opportunity.version,
                    )
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            else:
                db.commit()
            db.refresh(opportunity)
            
            operation_log_service.log(
                db=db,
                event_type="OPPORTUNITY_AUTO_WON",
                event_action="AUTO_WIN",
                resource_type="OPPORTUNITY",
                resource_id=opportunity.id,
                operator_id=operator_id,
                operator_name=operator_name,
                content={
                    "opportunityName": opportunity.opportunity_name,
                    "actualAmount": float(opportunity.actual_amount),
                    "actualClosingDate": opportunity.actual_closing_date.isoformat()
                    if opportunity.actual_closing_date
                    else None,
                    "stageName": new_snapshot.stage_name,
                    "autoWon": True,
                    "reason": "推进到100%赢率阶段，自动标记为赢单"
                },
                team_id=opportunity.team_id
            )
        else:
            operation_log_service.log(
                db=db,
                event_type="OPPORTUNITY_STAGE_CHANGED",
                event_action="UPDATE",
                resource_type="OPPORTUNITY",
                resource_id=opportunity.id,
                operator_id=operator_id,
                operator_name=operator_name,
                content={
                    "fromStage": current_snapshot.stage_name if current_snapshot else "初始",
                    "toStage": new_snapshot.stage_name,
                    "winProbability": new_snapshot.win_probability
                },
                team_id=opportunity.team_id
            )

        return opportunity

    def set_procurement_method(
        self,
        db: Session,
        opportunity_id: int,
        procurement_method_id: int,
        operator_id: str
    ) -> Opportunity:
        """设置商机采购方式，自动进入默认起始阶段"""
        from app.crud.procurement import procurement_method_crud, procurement_stage_template_crud
        from app.crud.user import user_crud
        from app.models.procurement import OpportunityStageSnapshot
        from app.services.operation_log_service import operation_log_service

        opportunity = _lock_opportunity(db, opportunity_id)
        if not opportunity:
            raise ValueError("商机不存在")

        # 检查是否已有阶段
        existing_snapshot = db.query(OpportunityStageSnapshot).filter(
            OpportunityStageSnapshot.opportunity_id == opportunity_id,
            OpportunityStageSnapshot.exited_at.is_(None),
        ).first()
        if existing_snapshot:
            raise ValueError("商机已有阶段，不能修改采购方式")

        # 检查采购方式是否存在
        procurement_method = procurement_method_crud.get(db, procurement_method_id)
        if not procurement_method:
            raise ValueError(f"采购方式 {procurement_method_id} 不存在")

        # 获取默认起始阶段
        default_stage = procurement_stage_template_crud.get_default_stage(
            db, procurement_method_id
        )
        if not default_stage:
            raise ValueError(f"采购方式 {procurement_method_id} 没有设置默认起始阶段")

        # 创建阶段快照
        new_snapshot = OpportunityStageSnapshot(
            team_id=opportunity.team_id,
            opportunity_id=opportunity_id,
            procurement_stage_template_id=default_stage.id,
            stage_name=default_stage.stage_name,
            win_probability=default_stage.win_probability,
            template_sort_order=default_stage.sort_order,
            template_code=default_stage.template_code,
            snapshot_version=default_stage.version,
            entered_at=business_now(),
        )
        db.add(new_snapshot)
        db.flush()

        # 更新商机
        opportunity.procurement_method_id = procurement_method_id
        opportunity.current_stage_snapshot_id = new_snapshot.id
        opportunity.current_stage_name = new_snapshot.stage_name
        opportunity.current_win_probability = new_snapshot.win_probability
        opportunity.current_stage_entered_at = new_snapshot.entered_at
        _bump_opportunity_version(opportunity)
        from app.models.deal_journey import DealJourneyEventType, DealJourneySourceType
        from app.services.automation.events import enqueue_deal_journey_event

        enqueue_deal_journey_event(
            db,
            team_id=int(opportunity.team_id),
            customer_id=int(opportunity.customer_id),
            deal_journey_id=opportunity.deal_journey_id,
            event_type=DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED,
            source_type=DealJourneySourceType.OPPORTUNITY_STAGE_SNAPSHOT,
            source_id=int(new_snapshot.id),
            event_time=new_snapshot.entered_at,
            actor_id=str(operator_id),
            summary=f"商机进入初始阶段: {new_snapshot.stage_name}",
            metadata={"opportunity_id": int(opportunity.id), "stage_name": new_snapshot.stage_name},
        )

        db.commit()
        db.refresh(opportunity)

        # 记录操作日志
        operator = user_crud.get_by_id(db, int(operator_id))
        operator_name = operator.name if operator else None

        operation_log_service.log(
            db=db,
            event_type="OPPORTUNITY_SET_PROCUREMENT_METHOD",
            event_action="UPDATE",
            resource_type="OPPORTUNITY",
            resource_id=opportunity.id,
            operator_id=operator_id,
            operator_name=operator_name,
            content={
                "opportunityName": opportunity.opportunity_name,
                "procurementMethodId": procurement_method_id,
                "procurementMethodName": procurement_method.name,
                "defaultStageName": default_stage.stage_name,
                "defaultWinProbability": default_stage.win_probability
            },
            team_id=opportunity.team_id
        )

        return opportunity

    def mark_as_won(
        self,
        db: Session,
        db_obj: Opportunity,
        win_data: OpportunityWin,
        operator_id: str
    ) -> Opportunity:
        from app.crud.user import user_crud
        from app.services.operation_log_service import operation_log_service
        
        db_obj = _lock_opportunity(db, db_obj.id, team_id=db_obj.team_id)
        if db_obj is None:
            raise ValueError("商机不存在")
        if db_obj.status == OpportunityStatus.WON.value:
            raise ValueError("商机已经是赢单状态")
        
        if db_obj.status == OpportunityStatus.LOST.value:
            raise ValueError("商机已输单，无法标记为赢单")
        
        won_stage = db.query(OpportunityStage).filter(
            OpportunityStage.stage_code == 'WON'
        ).first()
        
        if won_stage:
            db_obj.stage_id = won_stage.id
        db_obj.status = OpportunityStatus.WON.value
        db_obj.actual_amount = win_data.actual_amount
        db_obj.actual_closing_date = win_data.actual_closing_date
        db_obj.win_probability = 100
        _close_open_stage_snapshot(db, db_obj)
        _bump_opportunity_version(db_obj)
        from app.services.deal_journey_service import deal_journey_service
        deal_journey_service.mark_won(db, db_obj, operator_id)
        db.commit()
        db.refresh(db_obj)
        
        operator = user_crud.get_by_id(db, int(operator_id))
        operator_name = operator.name if operator else None
        
        customer = db.query(Customer).filter(Customer.id == db_obj.customer_id).first()
        
        operation_log_service.log(
            db=db,
            event_type="OPPORTUNITY_WON",
            event_action="WIN",
            resource_type="CUSTOMER",
            resource_id=db_obj.customer_id,
            secondary_resource_type="OPPORTUNITY",
            secondary_resource_id=db_obj.id,
            operator_id=operator_id,
            operator_name=operator_name,
            content={
                "opportunityName": db_obj.opportunity_name,
                "actualAmount": float(db_obj.actual_amount),
                "actualClosingDate": db_obj.actual_closing_date.isoformat() if db_obj.actual_closing_date else None,
                "customerId": db_obj.customer_id,
                "customerName": customer.account_name if customer else None
            },
            team_id=db_obj.team_id
        )
        
        return db_obj

    def mark_as_lost(
        self,
        db: Session,
        db_obj: Opportunity,
        lose_data: OpportunityLose,
        operator_id: str,
        assistant_command: AssistantCRMCommand | None = None,
    ) -> Opportunity:
        from app.crud.contract import contract_crud
        from app.crud.user import user_crud
        from app.services.operation_log_service import operation_log_service

        if db_obj is None:
            raise ValueError("商机不存在")
        db_obj = _lock_opportunity(
            db,
            db_obj.id,
            team_id=assistant_command.team_id if assistant_command is not None else db_obj.team_id,
        )
        if assistant_command is not None:
            if str(assistant_command.actor_id) != str(operator_id):
                raise ValueError("Assistant CRM command actor mismatch")
            with db.no_autoflush:
                existing = checked_effect(db, assistant_command, "opportunity_lose")
            if existing is not None:
                if db_obj is None or existing.target_public_id != db_obj.public_id:
                    db.rollback()
                    raise ValueError("Assistant CRM effect target mismatch")
                return db_obj
            if db_obj is None or assistant_command.expected_version is None or assistant_command.expected_version != db_obj.version:
                db.rollback()
                raise AssistantCRMStaleTarget("Assistant CRM loss target changed")
            from app.services.opportunity_presenter import resolve_opportunity_approval_phase
            if resolve_opportunity_approval_phase(db, db_obj, assistant_command.team_id) != "approved":
                db.rollback()
                raise ValueError("商机审批通过后才能进行该操作")
            from app.crud.permission import permission_crud
            permission_codes = {
                permission.code for permission in permission_crud.get_user_permissions(
                    db, assistant_command.actor_id, assistant_command.team_id,
                )
            }
            if "opportunity:edit:all" not in permission_codes and not (
                "opportunity:edit:own" in permission_codes and db_obj.owner_id == str(operator_id)
            ):
                db.rollback()
                raise ValueError("Assistant CRM loss permission revoked")
        if db_obj is None:
            raise ValueError("商机不存在")
        if db_obj.status == OpportunityStatus.LOST.value:
            raise ValueError("商机已经是输单状态")
        if db_obj.status == OpportunityStatus.WON.value and contract_crud.has_active_contract_for_opportunity(
            db, db_obj.id, db_obj.team_id,
        ):
            raise ValueError(CONTRACT_LOSS_BLOCK_REASON)
        previous_version = db_obj.version
        db_obj.status = OpportunityStatus.LOST.value
        db_obj.loss_reason = lose_data.loss_reason
        db_obj.win_probability = 0
        db_obj.actual_amount = None
        db_obj.actual_closing_date = None
        _close_open_stage_snapshot(db, db_obj)
        _bump_opportunity_version(db_obj)
        from app.services.deal_journey_service import deal_journey_service
        deal_journey_service.mark_lost(db, db_obj, operator_id)
        if assistant_command is not None:
            record_effect(
                db, assistant_command, "opportunity_lose",
                target_public_id=db_obj.public_id,
                previous_version=previous_version,
                resulting_version=db_obj.version,
            )
        db.commit()
        db.refresh(db_obj)

        operator = user_crud.get_by_id(db, int(operator_id))
        operator_name = operator.name if operator else None
        customer = db.query(Customer).filter(Customer.id == db_obj.customer_id).first()
        operation_log_service.log(
            db=db,
            event_type="OPPORTUNITY_LOST",
            event_action="LOSE",
            resource_type="CUSTOMER",
            resource_id=db_obj.customer_id,
            secondary_resource_type="OPPORTUNITY",
            secondary_resource_id=db_obj.id,
            operator_id=operator_id,
            operator_name=operator_name,
            content={
                "opportunityName": db_obj.opportunity_name,
                "lossReason": db_obj.loss_reason,
                "expectedAmount": float(db_obj.total_amount),
                "customerId": db_obj.customer_id,
                "customerName": customer.account_name if customer else None,
            },
            team_id=db_obj.team_id,
        )
        return db_obj

    def delete(self, db: Session, opportunity_id: int) -> bool:
        """删除商机

        注意：存在关联合同的商机无法删除
        """
        from app.models.contract import Contract
        from app.models.procurement import OpportunityStageSnapshot

        opportunity = _lock_opportunity(db, opportunity_id)
        if not opportunity:
            return False

        assert_deletable_approval_resource(
            db,
            resource=opportunity,
            business_type=BusinessType.OPPORTUNITY,
            business_id=opportunity_id,
            team_id=opportunity.team_id,
            resource_name="商机",
        )

        # 检查是否存在关联合同
        contracts = db.query(Contract).filter(
            Contract.opportunity_id == opportunity_id,
            Contract.deleted_at.is_(None)
        ).count()
        if contracts > 0:
            raise ValueError(f"该商机存在 {contracts} 个关联合同，无法删除。请先删除相关合同。")
        opportunity.current_stage_snapshot_id = None
        db.query(OpportunityStageSnapshot).filter(
            OpportunityStageSnapshot.opportunity_id == opportunity_id
        ).delete(synchronize_session=False)

        db.delete(opportunity)
        db.commit()
        return True

    def get_sales_funnel(
        self,
        db: Session,
        owner_id: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None
    ) -> list[dict]:
        query = db.query(
            OpportunityStage.id,
            OpportunityStage.stage_code,
            OpportunityStage.stage_name,
            OpportunityStage.win_probability,
            func.count(Opportunity.id).label('opportunity_count'),
            func.sum(Opportunity.total_amount).label('total_amount'),
            func.avg(Opportunity.total_amount).label('average_amount')
        ).join(
            Opportunity,
            OpportunityStage.id == Opportunity.stage_id
        ).filter(
            Opportunity.status == 0
        )
        
        if owner_id:
            query = query.filter(Opportunity.owner_id == owner_id)
        
        if start_date:
            query = query.filter(Opportunity.expected_closing_date >= start_date)
        
        if end_date:
            query = query.filter(Opportunity.expected_closing_date <= end_date)
        
        results = query.group_by(
            OpportunityStage.id,
            OpportunityStage.stage_code,
            OpportunityStage.stage_name,
            OpportunityStage.win_probability
        ).order_by(OpportunityStage.sort_order).all()
        
        return [
            {
                'stage_id': r.id,
                'stage_code': r.stage_code,
                'stage_name': r.stage_name,
                'win_probability': r.win_probability,
                'opportunity_count': r.opportunity_count or 0,
                'total_amount': float(r.total_amount or 0),
                'average_amount': float(r.average_amount or 0)
            }
            for r in results
        ]

    def get_stage_duration(
        self,
        db: Session,
        owner_id: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None
    ) -> list[dict]:
        subquery = db.query(
            Opportunity.id,
            Opportunity.stage_id,
            Opportunity.created_time,
            Opportunity.last_modified_time,
            func.datediff(
                cast(Opportunity.last_modified_time, Integer),
                cast(Opportunity.created_time, Integer)
            ).label('duration_days')
        ).filter(
            Opportunity.status == 0
        )
        
        if owner_id:
            subquery = subquery.filter(Opportunity.owner_id == owner_id)
        
        if start_date:
            subquery = subquery.filter(Opportunity.created_time >= datetime.combine(start_date, datetime.min.time()))
        
        if end_date:
            subquery = subquery.filter(Opportunity.created_time <= datetime.combine(end_date, datetime.max.time()))
        
        subquery = subquery.subquery()
        
        query = db.query(
            OpportunityStage.id,
            OpportunityStage.stage_code,
            OpportunityStage.stage_name,
            func.avg(subquery.c.duration_days).label('average_days'),
            func.min(subquery.c.duration_days).label('min_days'),
            func.max(subquery.c.duration_days).label('max_days'),
            func.count(subquery.c.id).label('opportunity_count')
        ).join(
            OpportunityStage,
            OpportunityStage.id == subquery.c.stage_id
        ).group_by(
            OpportunityStage.id,
            OpportunityStage.stage_code,
            OpportunityStage.stage_name
        ).order_by(OpportunityStage.sort_order)
        
        results = query.all()
        
        return [
            {
                'stage_id': r.id,
                'stage_code': r.stage_code,
                'stage_name': r.stage_name,
                'average_days': float(r.average_days or 0),
                'min_days': float(r.min_days or 0),
                'max_days': float(r.max_days or 0),
                'opportunity_count': r.opportunity_count or 0
            }
            for r in results
        ]
    
    def get_available_for_contract(
        self,
        db: Session,
        customer_id: int,
        team_id: int | None = None
    ) -> list[Opportunity]:
        """返回新建合同下拉里要看到的商机。

        已赢单且审批通过、没有未删除合同的可以创建。跟进中且没有未删除合同的只展示。
        已输单和已有未删除合同不返回。
        """
        from app.models.contract import Contract

        query = db.query(Opportunity).filter(
            Opportunity.customer_id == customer_id,
            or_(
                Opportunity.status == OpportunityStatus.FOLLOWING.value,
                and_(
                    Opportunity.status == OpportunityStatus.WON.value,
                    Opportunity.approval_phase == "approved",
                ),
            ),
        )

        if team_id is not None:
            query = query.filter(Opportunity.team_id == team_id)

        contract_query = db.query(Contract.opportunity_id).filter(
            Contract.opportunity_id.isnot(None),
            non_revoked_contract_clause(Contract),
        )
        if team_id is not None:
            contract_query = contract_query.filter(Contract.team_id == team_id)

        contract_opportunity_ids = {row.opportunity_id for row in contract_query.all()}
        if contract_opportunity_ids:
            query = query.filter(Opportunity.id.not_in(contract_opportunity_ids))

        return query.order_by(Opportunity.created_time.desc()).all()


opportunity_stage_crud = OpportunityStageCRUD()
opportunity_crud = OpportunityCRUD()
