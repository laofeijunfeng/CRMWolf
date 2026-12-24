import logging
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import case, func
from sqlalchemy.orm import Query, Session

from app.constants.business_types import BusinessType
from app.core.list_query import (
    FilterCondition,
    ListQueryContext,
    SortCondition,
    apply_search,
    build_optional_list_query,
    uses_unified_list_query,
    without_filter_field,
)
from app.core.list_query.catalogs import CONTRACTS_LIST_QUERY_CATALOG
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer
from app.models.license_application import LicenseApplication
from app.models.opportunity import Opportunity
from app.schemas.contract import ContractInternalCreate, ContractUpdate
from app.services.business_number_generator import BusinessNumberGenerator
from app.services.contract import ContractPricingService
from app.utils.approval_delete_guard import assert_deletable_approval_resource
from app.utils.time import business_now

if TYPE_CHECKING:
    from app.models.approval import Approval

logger = logging.getLogger(__name__)


def _split_csv(value: str | None) -> list[str]:
    if value is None:
        return []
    raw_value = value.value if hasattr(value, "value") else value
    return [item.strip() for item in str(raw_value).split(",") if item.strip()]


class ApprovalService:
    """审批服务"""

    @staticmethod
    def submit_for_approval(db: Session, contract_id: int) -> Optional['Approval']:
        """
        创建合同后自动提交审批

        业务规则\uff1a
        - 创建合同后自动提交到审批流程
        - 只有草稿状态的合同可以提交
        - 系统自动匹配对应的审批流程
        - 创建审批实例并流转到第一个节点
        - 向首个节点的审批人发送通知\uff08由 API 层异步发送\uff09

        注意\uff1a
        - 保留撤回功能\uff0c用户可以手动撤回审批
        - 撤回后合同回到草稿状态\uff0c可以修改后重新提交

        Returns:
            Approval: 创建的审批实例\uff08如果成功\uff09\uff0cNone\uff08如果失败或跳过\uff09
        """
        from app.crud.approval import approval_crud, approval_flow_crud
        from app.models.approval import ApprovalStatus
        from app.models.contract import Contract

        contract = db.query(Contract).filter(Contract.id == contract_id).first()
        if not contract:
            return None

        if contract.status != ContractStatus.DRAFT:
            return None

        existing_approval = approval_crud.get_by_contract_id(db, contract_id)
        if existing_approval and existing_approval.status == ApprovalStatus.PENDING:
            return None

        # A5 修复:match_flow(contract) 返回 tuple (flow, error_msg),需要正确解构
        flow, error_msg = approval_flow_crud.match_flow(db, contract)
        if not flow:
            logger.warning(f"合同自动提交审批失败\uff1a{error_msg or '未匹配审批流程'}")
            return None

        try:
            from app.crud.user import user_crud

            submitter_id = contract.creator_id
            submitter = user_crud.get_by_id(db, int(submitter_id))
            submitter_name = submitter.name if submitter else "系统"

            approval = approval_crud.create_approval(
                db,
                contract,
                flow,
                submitter_id,
                submitter_name
            )

            db.refresh(approval)

            # 注意:通知发送移至 API 层(异步上下文)
            # CRUD 层不再包含异步通知逻辑,避免 "no running event loop" 错误
            # API 层通过返回的 approval 对象发送通知

            return approval

        except Exception as e:
            logger.error(f"合同提交审批异常\uff08contract_id={contract_id}\uff09: {e}", exc_info=True)
            return None


class ContractCRUD:
    def get_by_id(self, db: Session, contract_id: int, team_id: int | None = None) -> Contract | None:
        query = db.query(Contract).filter(Contract.id == contract_id)
        if team_id is not None:
            query = query.filter(Contract.team_id == team_id)
        return query.first()

    def get_by_number(self, db: Session, contract_number: str, team_id: int | None = None) -> Contract | None:
        query = db.query(Contract).filter(Contract.contract_number == contract_number)
        if team_id is not None:
            query = query.filter(Contract.team_id == team_id)
        return query.first()

    def get_by_customer_id(
        self,
        db: Session,
        customer_id: int,
        team_id: int | None = None,
        skip: int = 0,
        limit: int = 100,
        status: str | None = None,
        owner_id: str | None = None,
    ) -> tuple[list[Contract], int]:
        query = db.query(Contract).filter(Contract.customer_id == customer_id)
        if team_id is not None:
            query = query.filter(Contract.team_id == team_id)

        if status:
            query = query.filter(Contract.status == status)
        if owner_id is not None:
            query = query.filter(Contract.owner_id == owner_id)

        total = query.count()
        contracts = query.order_by(Contract.created_time.desc()).offset(skip).limit(limit).all()
        return contracts, total

    def get_by_opportunity_id(
        self,
        db: Session,
        opportunity_id: int,
        team_id: int | None = None
    ) -> Contract | None:
        query = db.query(Contract).filter(
            Contract.opportunity_id == opportunity_id,
            Contract.deleted_at.is_(None),
            Contract.status != ContractStatus.REVOKED,
        )
        if team_id is not None:
            query = query.filter(Contract.team_id == team_id)
        return query.first()

    def has_active_contract_for_opportunity(
        self,
        db: Session,
        opportunity_id: int,
        team_id: int
    ) -> bool:
        return db.query(Contract.id).filter(
            Contract.opportunity_id == opportunity_id,
            Contract.team_id == team_id,
            Contract.deleted_at.is_(None),
            Contract.status != ContractStatus.REVOKED,
        ).first() is not None

    def build_population_query(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int | None = None,
        status: str | None = None,
        status_exclude: str | None = None,
        contract_number: str | None = None,
        license_type: str | None = None,
        license_type_exclude: str | None = None,
        purchase_type: str | None = None,
        purchase_type_exclude: str | None = None,
        subscription_years: int | None = None,
        subscription_years_exclude: int | None = None,
        license_authorized_users: int | None = None,
        license_authorized_users_exclude: int | None = None,
        standard_unit_price: Decimal | None = None,
        standard_unit_price_exclude: Decimal | None = None,
        keyword: str | None = None,
        customer_keyword: str | None = None,
        opportunity_keyword: str | None = None,
        search: str | None = None,
        owner_id: str | None = None,
        owner_id_exclude: str | None = None,
        signing_date_start: date | None = None,
        signing_date_end: date | None = None,
        effective_date_start: date | None = None,
        effective_date_end: date | None = None,
        expiry_date_start: date | None = None,
        expiry_date_end: date | None = None,
        license_expiry_date_start: date | None = None,
        license_expiry_date_end: date | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        include_deleted: bool = False,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> Query[Contract]:
        query = db.query(Contract).filter(Contract.team_id == team_id)
        latest_license_authorized_users = db.query(LicenseApplication.authorized_users).filter(
            LicenseApplication.contract_id == Contract.id,
            LicenseApplication.license_type == "OFFICIAL",
            LicenseApplication.status == "ISSUED",
        ).order_by(
            LicenseApplication.last_modified_time.desc(), LicenseApplication.id.desc(),
        ).limit(1).correlate(Contract).scalar_subquery()
        latest_license_expiry_date = db.query(LicenseApplication.expiry_date).filter(
            LicenseApplication.contract_id == Contract.id,
            LicenseApplication.license_type == "OFFICIAL",
            LicenseApplication.status == "ISSUED",
        ).order_by(
            LicenseApplication.last_modified_time.desc(), LicenseApplication.id.desc(),
        ).limit(1).correlate(Contract).scalar_subquery()
        latest_license_is_permanent = db.query(LicenseApplication.is_permanent).filter(
            LicenseApplication.contract_id == Contract.id,
            LicenseApplication.license_type == "OFFICIAL",
            LicenseApplication.status == "ISSUED",
        ).order_by(
            LicenseApplication.last_modified_time.desc(), LicenseApplication.id.desc(),
        ).limit(1).correlate(Contract).scalar_subquery()
        displayed_authorized_users = func.coalesce(latest_license_authorized_users, Contract.user_count)
        customer_name_sort = db.query(Customer.account_name).filter(
            Customer.id == Contract.customer_id,
        ).limit(1).correlate(Contract).scalar_subquery()
        opportunity_name_sort = db.query(Opportunity.opportunity_name).filter(
            Opportunity.id == Contract.opportunity_id,
        ).limit(1).correlate(Contract).scalar_subquery()
        purchase_type_sort = db.query(Opportunity.purchase_type).filter(
            Opportunity.id == Contract.opportunity_id,
        ).limit(1).correlate(Contract).scalar_subquery()
        if not include_deleted:
            query = query.filter(Contract.deleted_at.is_(None))

        context = ListQueryContext(db=db, team_id=team_id, current_user_id=owner_id)
        if uses_unified_list_query(filters=filters, sorts=sorts):
            effective_filters = filters
            if customer_id:
                query = query.filter(Contract.customer_id == customer_id)
            if status:
                query = query.filter(Contract.status.in_(_split_csv(status)))
                effective_filters = without_filter_field(filters, "status")
            if owner_id:
                query = query.filter(Contract.owner_id.in_(_split_csv(owner_id)))
            _, ordered = build_optional_list_query(
                query, CONTRACTS_LIST_QUERY_CATALOG, filters=effective_filters,
                sorts=sorts, context=context, search=search,
            )
            return ordered

        if customer_id:
            query = query.filter(Contract.customer_id == customer_id)
        if status:
            query = query.filter(Contract.status.in_(_split_csv(status)))
        if status_exclude:
            query = query.filter(Contract.status.notin_(_split_csv(status_exclude)))
        if contract_number:
            query = query.filter(Contract.contract_number.like(f"%{contract_number}%"))
        if license_type:
            query = query.filter(Contract.license_type.in_(_split_csv(license_type)))
        if license_type_exclude:
            query = query.filter(Contract.license_type.notin_(_split_csv(license_type_exclude)))
        if purchase_type:
            query = query.filter(Contract.opportunity.has(Opportunity.purchase_type.in_(_split_csv(purchase_type))))
        if purchase_type_exclude:
            query = query.filter(
                Contract.opportunity.has(Opportunity.purchase_type.notin_(_split_csv(purchase_type_exclude)))
            )
        if subscription_years is not None:
            query = query.filter(Contract.subscription_years == subscription_years)
        if subscription_years_exclude is not None:
            query = query.filter(Contract.subscription_years != subscription_years_exclude)
        if license_authorized_users is not None:
            query = query.filter(displayed_authorized_users == license_authorized_users)
        if license_authorized_users_exclude is not None:
            query = query.filter(displayed_authorized_users != license_authorized_users_exclude)
        if standard_unit_price is not None:
            query = query.filter(Contract.standard_unit_price == standard_unit_price)
        if standard_unit_price_exclude is not None:
            query = query.filter(Contract.standard_unit_price != standard_unit_price_exclude)
        if keyword:
            query = query.filter(Contract.contract_name.like(f"%{keyword}%"))
        if customer_keyword:
            query = query.filter(Contract.customer.has(Customer.account_name.like(f"%{customer_keyword}%")))
        if opportunity_keyword:
            query = query.filter(
                Contract.opportunity.has(Opportunity.opportunity_name.like(f"%{opportunity_keyword}%"))
            )
        query = apply_search(query, CONTRACTS_LIST_QUERY_CATALOG, search, context=context)
        if owner_id:
            query = query.filter(Contract.owner_id.in_(_split_csv(owner_id)))
        if owner_id_exclude:
            query = query.filter(Contract.owner_id.notin_(_split_csv(owner_id_exclude)))
        if signing_date_start:
            query = query.filter(Contract.signing_date >= signing_date_start)
        if signing_date_end:
            query = query.filter(Contract.signing_date <= signing_date_end)
        if effective_date_start:
            query = query.filter(Contract.effective_date >= effective_date_start)
        if effective_date_end:
            query = query.filter(Contract.effective_date <= effective_date_end)
        if expiry_date_start:
            query = query.filter(Contract.expiry_date >= expiry_date_start)
        if expiry_date_end:
            query = query.filter(Contract.expiry_date <= expiry_date_end)
        if license_expiry_date_start:
            query = query.filter(latest_license_expiry_date >= license_expiry_date_start)
        if license_expiry_date_end:
            query = query.filter(latest_license_expiry_date <= license_expiry_date_end)
        sort_columns = {
            "contract_number": Contract.contract_number,
            "contract_name": Contract.contract_name,
            "customer_name": customer_name_sort,
            "opportunity_name": opportunity_name_sort,
            "total_amount": Contract.total_amount,
            "license_type": Contract.license_type,
            "purchase_type": purchase_type_sort,
            "subscription_years": Contract.subscription_years,
            "license_authorized_users": displayed_authorized_users,
            "standard_unit_price": Contract.standard_unit_price,
            "license_expiry_date": latest_license_expiry_date,
            "status": Contract.status,
            "signing_date": Contract.signing_date,
            "effective_date": Contract.effective_date,
            "expiry_date": Contract.expiry_date,
            "created_time": Contract.created_time,
        }
        if order_by in sort_columns and order_dir:
            column = sort_columns[order_by]
            if order_by == "license_expiry_date":
                # Permanent Licenses have no expiry date; they follow every dated row in both directions.
                query = query.order_by(case((func.coalesce(latest_license_is_permanent, False), 1), else_=0).asc())
            query = query.order_by(column.desc() if order_dir.lower() == "desc" else column.asc())
        else:
            query = query.order_by(Contract.created_time.desc())
        return query

    def build_list_query(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int | None = None,
        status: str | None = None,
        owner_id: str | None = None,
        search: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> Query[Contract]:
        """Return the filtered, ordered contract query without count or pagination."""
        return self.build_population_query(
            db,
            team_id=team_id,
            customer_id=customer_id,
            status=status,
            owner_id=owner_id,
            search=search,
            filters=filters,
            sorts=sorts,
        ).order_by(Contract.id.asc())

    def get_multi(
        self,
        db: Session,
        team_id: int,
        skip: int = 0,
        limit: int = 100,
        customer_id: int | None = None,
        status: str | None = None,
        status_exclude: str | None = None,
        contract_number: str | None = None,
        license_type: str | None = None,
        license_type_exclude: str | None = None,
        purchase_type: str | None = None,
        purchase_type_exclude: str | None = None,
        subscription_years: int | None = None,
        subscription_years_exclude: int | None = None,
        license_authorized_users: int | None = None,
        license_authorized_users_exclude: int | None = None,
        standard_unit_price: Decimal | None = None,
        standard_unit_price_exclude: Decimal | None = None,
        keyword: str | None = None,
        customer_keyword: str | None = None,
        opportunity_keyword: str | None = None,
        search: str | None = None,
        owner_id: str | None = None,
        owner_id_exclude: str | None = None,
        signing_date_start: date | None = None,
        signing_date_end: date | None = None,
        effective_date_start: date | None = None,
        effective_date_end: date | None = None,
        expiry_date_start: date | None = None,
        expiry_date_end: date | None = None,
        license_expiry_date_start: date | None = None,
        license_expiry_date_end: date | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        include_deleted: bool = False,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> tuple[list[Contract], int]:
        query = self.build_population_query(
            db,
            team_id=team_id,
            customer_id=customer_id,
            status=status,
            status_exclude=status_exclude,
            contract_number=contract_number,
            license_type=license_type,
            license_type_exclude=license_type_exclude,
            purchase_type=purchase_type,
            purchase_type_exclude=purchase_type_exclude,
            subscription_years=subscription_years,
            subscription_years_exclude=subscription_years_exclude,
            license_authorized_users=license_authorized_users,
            license_authorized_users_exclude=license_authorized_users_exclude,
            standard_unit_price=standard_unit_price,
            standard_unit_price_exclude=standard_unit_price_exclude,
            keyword=keyword,
            customer_keyword=customer_keyword,
            opportunity_keyword=opportunity_keyword,
            search=search,
            owner_id=owner_id,
            owner_id_exclude=owner_id_exclude,
            signing_date_start=signing_date_start,
            signing_date_end=signing_date_end,
            effective_date_start=effective_date_start,
            effective_date_end=effective_date_end,
            expiry_date_start=expiry_date_start,
            expiry_date_end=expiry_date_end,
            license_expiry_date_start=license_expiry_date_start,
            license_expiry_date_end=license_expiry_date_end,
            order_by=order_by,
            order_dir=order_dir,
            include_deleted=include_deleted,
            filters=filters,
            sorts=sorts,
        )
        total = query.order_by(None).count()
        contracts = query.offset(skip).limit(limit).all()
        return contracts, total

    def create(
        self,
        db: Session,
        obj_in: ContractInternalCreate,
        creator_id: str,
        team_id: int
    ) -> Contract:
        from app.crud.customer import customer_crud
        from app.crud.user import user_crud
        from app.services.operation_log_service import operation_log_service
        
        contract_data = obj_in.model_dump()
        explicit_owner_id = contract_data.pop('owner_id', None)
        
        contract_number = BusinessNumberGenerator.generate('CT', db)
        
        standard_unit_price = ContractPricingService.calculate_standard_unit_price(
            total_amount=contract_data['total_amount'],
            user_count=contract_data['user_count'],
            license_type=contract_data['license_type'],
            subscription_years=contract_data.get('subscription_years')
        )
        
        expiry_date = ContractPricingService.calculate_expiry_date(
            effective_date=contract_data.get('effective_date'),
            license_type=contract_data['license_type'],
            subscription_years=contract_data.get('subscription_years')
        )
        
        from app.models.customer import Customer
        from app.models.opportunity import Opportunity

        with db.no_autoflush:
            opportunity = db.query(Opportunity).filter(
                Opportunity.id == contract_data['opportunity_id'],
                Opportunity.team_id == team_id,
            ).populate_existing().with_for_update().one_or_none()
        if opportunity is None:
            raise ValueError("商机不存在")
        if opportunity.customer_id != contract_data['customer_id']:
            raise ValueError("商机关联的客户与合同客户不一致")
        from app.models.opportunity import OpportunityStatus
        if opportunity.status != OpportunityStatus.WON.value:
            raise ValueError("只能从赢单商机创建合同")
        if self.has_active_contract_for_opportunity(db, opportunity.id, team_id):
            raise ValueError("该商机已创建合同")
        # 交易主体从商机快照继承, 合同生成后不再跟随商机变化。
        contract_data['trade_party_customer_id'] = opportunity.trade_party_customer_id
        customer = db.query(Customer).filter(
            Customer.id == contract_data['customer_id'],
            Customer.team_id == team_id
        ).first()
        owner_id = (
            explicit_owner_id
            or (opportunity.owner_id if opportunity else None)
            or (customer.owner_id if customer else None)
            or creator_id
        )

        deal_journey_id = opportunity.deal_journey_id if opportunity else None

        db_obj = Contract(
            contract_number=contract_number,
            standard_unit_price=standard_unit_price,
            expiry_date=expiry_date,
            status=ContractStatus.DRAFT,
            owner_id=owner_id,
            creator_id=creator_id,
            team_id=team_id,
            deal_journey_id=deal_journey_id,
            **contract_data
        )
        
        db.add(db_obj)
        db.flush()

        operator = user_crud.get_by_id(db, int(creator_id))
        operator_name = operator.name if operator else None
        
        customer = customer_crud.get_by_id(db, db_obj.customer_id)
        
        operation_log_service.log(
            db=db,
            event_type="CONTRACT_CREATED",
            event_action="CREATE",
            resource_type="CUSTOMER",
            resource_id=db_obj.customer_id,
            secondary_resource_type="CONTRACT",
            secondary_resource_id=db_obj.id,
            operator_id=creator_id,
            operator_name=operator_name,
            team_id=team_id,
            content={
                "contractNumber": db_obj.contract_number,
                "contractName": db_obj.contract_name,
                "totalAmount": float(db_obj.total_amount),
                "customerId": db_obj.customer_id,
                "customerName": customer.account_name if customer else None
            },
            commit=False,
        )

        from app.models.deal_journey import DealJourneyEventType, DealJourneySourceType
        from app.services.deal_journey_service import deal_journey_service
        deal_journey_service.record_event(
            db,
            deal_journey_id=db_obj.deal_journey_id,
            team_id=team_id,
            customer_id=db_obj.customer_id,
            event_type=DealJourneyEventType.CONTRACT_CREATED,
            source_type=DealJourneySourceType.CONTRACT,
            source_id=db_obj.id,
            event_time=db_obj.created_time,
            actor_id=creator_id,
            summary=f"创建合同\uff1a{db_obj.contract_name}",
        )
        # A new (unpaid) contract joins the journey: its derived status must be
        # re-evaluated now, before this transaction commits (CRM-311).
        deal_journey_service.refresh_closure_status(db, db_obj.deal_journey_id)
        db.commit()
        db.refresh(db_obj)

        # 注意:审批提交移至 API 层(异步上下文)
        # API 层调用 ApprovalService.submit_for_approval() 获取 approval 后发送通知

        return db_obj
    
    def create_from_opportunity(
        self,
        db: Session,
        opportunity_id: int,
        customer_id: int,
        signing_contact_id: int,
        contract_name: str,
        creator_id: str,
        team_id: int
    ) -> Contract:
        from app.models.customer import Customer
        from app.models.opportunity import Opportunity

        with db.no_autoflush:
            opportunity = db.query(Opportunity).filter(
                Opportunity.id == opportunity_id,
                Opportunity.team_id == team_id,
            ).populate_existing().with_for_update().one_or_none()
        if not opportunity:
            raise ValueError("商机不存在")
        from app.models.opportunity import OpportunityStatus
        if opportunity.status != OpportunityStatus.WON.value:
            raise ValueError("只能从赢单商机创建合同")
        if opportunity.customer_id != customer_id:
            raise ValueError("商机关联的客户与合同客户不一致")
        if self.has_active_contract_for_opportunity(db, opportunity_id, team_id):
            raise ValueError("该商机已创建合同")
        trade_party_customer_id = opportunity.trade_party_customer_id
        customer = db.query(Customer).filter(
            Customer.id == customer_id,
            Customer.team_id == team_id,
        ).first()
        owner_id = opportunity.owner_id or (customer.owner_id if customer else None) or creator_id

        contract_number = BusinessNumberGenerator.generate('CT', db)

        actual_amount = opportunity.actual_amount if opportunity.actual_amount else Decimal('0')
        standard_unit_price = ContractPricingService.calculate_standard_unit_price(
            total_amount=actual_amount,
            user_count=opportunity.user_count,
            license_type=opportunity.license_type,
            subscription_years=opportunity.subscription_years
        )

        db_obj = Contract(
            team_id=team_id,
            contract_number=contract_number,
            contract_name=contract_name,
            customer_id=customer_id,
            opportunity_id=opportunity_id,
            signing_contact_id=signing_contact_id,
            user_count=opportunity.user_count,
            total_amount=opportunity.actual_amount,
            license_type=opportunity.license_type,
            subscription_years=opportunity.subscription_years,
            standard_unit_price=standard_unit_price,
            status=ContractStatus.DRAFT,
            owner_id=owner_id,
            creator_id=creator_id,
            deal_journey_id=opportunity.deal_journey_id,
            trade_party_customer_id=trade_party_customer_id,
        )
        
        db.add(db_obj)
        db.flush()

        from app.models.deal_journey import DealJourneyEventType, DealJourneySourceType
        from app.services.deal_journey_service import deal_journey_service
        deal_journey_service.record_event(
            db,
            deal_journey_id=db_obj.deal_journey_id,
            team_id=team_id,
            customer_id=db_obj.customer_id,
            event_type=DealJourneyEventType.CONTRACT_CREATED,
            source_type=DealJourneySourceType.CONTRACT,
            source_id=db_obj.id,
            event_time=db_obj.created_time,
            actor_id=creator_id,
            summary=f"创建合同\uff1a{db_obj.contract_name}",
        )
        deal_journey_service.refresh_closure_status(db, db_obj.deal_journey_id)
        db.commit()
        db.refresh(db_obj)

        # 注意:审批提交移至 API 层(异步上下文)

        return db_obj
    
    def update(
        self,
        db: Session,
        db_obj: Contract,
        obj_in: ContractUpdate
    ) -> Contract:
        team_id = int(db_obj.team_id)
        customer_id = int(db_obj.customer_id)
        with db.no_autoflush:
            db_obj = db.query(Contract).filter(
                Contract.id == db_obj.id, Contract.team_id == team_id,
            ).populate_existing().with_for_update().one()
        if int(db_obj.customer_id) != customer_id:
            raise ValueError("合同所属客户已变更\uff0c请重试")
        update_data = obj_in.model_dump(exclude_unset=True)
        
        if 'total_amount' in update_data or 'user_count' in update_data or \
           'license_type' in update_data or 'subscription_years' in update_data:
            
            total_amount = update_data.get('total_amount', db_obj.total_amount)
            user_count = update_data.get('user_count', db_obj.user_count)
            license_type = update_data.get('license_type', db_obj.license_type)
            subscription_years = update_data.get('subscription_years', db_obj.subscription_years)
            
            standard_unit_price = ContractPricingService.calculate_standard_unit_price(
                total_amount=total_amount,
                user_count=user_count,
                license_type=license_type,
                subscription_years=subscription_years
            )
            update_data['standard_unit_price'] = standard_unit_price
            
            if 'effective_date' in update_data or 'license_type' in update_data or 'subscription_years' in update_data:
                effective_date = update_data.get('effective_date', db_obj.effective_date)
                expiry_date = ContractPricingService.calculate_expiry_date(
                    effective_date=effective_date,
                    license_type=license_type,
                    subscription_years=subscription_years
                )
                update_data['expiry_date'] = expiry_date
        
        for field, value in update_data.items():
            setattr(db_obj, field, value)
        
        db.commit()
        db.refresh(db_obj)
        return db_obj
    
    def delete(self, db: Session, contract_id: int) -> bool:
        """
        删除合同\uff08软删除\uff09

        业务规则\uff1a
        1. 只能删除草稿状态且未进入审批/审批未通过的合同
        2. 使用软删除\uff08设置 deleted_at 时间戳\uff09
        3. 审批中或审批通过的合同不允许删除
        4. 审批记录保留\uff0c不随合同删除

        Args:
            db: 数据库会话
            contract_id: 合同ID

        Returns:
            bool: 是否成功删除

        Raises:
            ValueError: 合同状态不允许删除
        """
        contract = self.get_by_id(db, contract_id)
        if not contract:
            return False
        team_id = int(contract.team_id)
        customer_id = int(contract.customer_id)
        with db.no_autoflush:
            contract = db.query(Contract).filter(
                Contract.id == contract_id, Contract.team_id == team_id,
            ).populate_existing().with_for_update().one_or_none()
        if contract is None or int(contract.customer_id) != customer_id:
            raise ValueError("合同所属客户已变更\uff0c请重试")

        if contract.deleted_at is not None:
            raise ValueError("合同已被删除")

        assert_deletable_approval_resource(
            db,
            resource=contract,
            business_type=BusinessType.CONTRACT,
            business_id=contract_id,
            team_id=contract.team_id,
            resource_name="合同",
            locked_business_statuses=(ContractStatus.PENDING_REVIEW,),
        )

        # 检查合同状态
        if contract.status != ContractStatus.DRAFT:
            raise ValueError("只有草稿状态的合同可以删除")
        # 软删除:设置 deleted_at 时间戳
        contract.deleted_at = business_now()
        contract.status = ContractStatus.DRAFT  # 合同状态回到草稿
        deal_journey_id = contract.deal_journey_id
        from app.services.deal_journey_service import deal_journey_service
        # The deleted contract leaves the journey; re-derive the status in the
        # same transaction so a journey can complete the moment its last
        # unpaid draft disappears (CRM-311).
        deal_journey_service.refresh_closure_status(db, deal_journey_id)

        db.commit()
        return True

    def get_deleted(
        self,
        db: Session,
        team_id: int,
        skip: int = 0,
        limit: int = 100
    ) -> tuple[list[Contract], int]:
        """
        查询已删除的合同列表\uff08管理员查询\uff09

        Args:
            db: 数据库会话
            team_id: 团队ID
            skip: 跳过记录数
            limit: 返回记录数上限

        Returns:
            Tuple[List[Contract], int]: 已删除合同列表和总数
        """
        query = db.query(Contract).filter(
            Contract.team_id == team_id,
            Contract.deleted_at.isnot(None)
        )

        total = query.count()
        contracts = query.order_by(Contract.deleted_at.desc()).offset(skip).limit(limit).all()
        return contracts, total

    def restore(self, db: Session, contract_id: int) -> bool:
        """
        恢复已删除的合同\uff08管理员操作\uff09

        Args:
            db: 数据库会话
            contract_id: 合同ID

        Returns:
            bool: 是否成功恢复
        """
        contract = self.get_by_id(db, contract_id)
        if not contract or not contract.deleted_at:
            return False
        team_id = int(contract.team_id)
        customer_id = int(contract.customer_id)
        with db.no_autoflush:
            contract = db.query(Contract).filter(
                Contract.id == contract_id, Contract.team_id == team_id,
            ).populate_existing().with_for_update().one_or_none()
        if contract is None or int(contract.customer_id) != customer_id:
            raise ValueError("合同所属客户已变更\uff0c请重试")
        if not contract.deleted_at:
            return False

        if self.has_active_contract_for_opportunity(db, contract.opportunity_id, contract.team_id):
            raise ValueError("该商机已创建合同\uff0c无法恢复该合同")
        contract.deleted_at = None
        db.commit()
        return True


contract_crud = ContractCRUD()
