from datetime import datetime, time, timedelta
from enum import Enum
from typing import Any

from sqlalchemy import and_, case, exists, func, or_
from sqlalchemy.orm import Query, Session, selectinload

from app.core.exceptions import ConflictException
from app.core.list_query import (
    FilterCondition,
    ListQueryContext,
    SortCondition,
    apply_search,
    build_optional_list_query,
    has_filter_field,
    paginate_optional_list_query,
    uses_unified_list_query,
)
from app.core.list_query.catalogs import LEADS_LIST_QUERY_CATALOG
from app.crud.product_intent import (
    EMPTY_CATALOG_MESSAGE,
    first_active_product,
    replace_product_links,
    resolve_writable_product,
)
from app.models.lead import CompanyScale, Lead, LeadFollowUp, LeadProduct, LeadStatus
from app.models.product import Product
from app.schemas.lead import LeadCreate, LeadFollowUpCreate, LeadUpdate
from app.services.acquisition_source_service import (
    resolve_for_import,
    resolve_public_ids_to_ids,
    resolve_source_for_entity_write,
)
from app.utils.time import business_now


class LeadCRUD:
    def get_by_id(self, db: Session, lead_id: int | None, team_id: int | None = None) -> Lead | None:
        query = db.query(Lead).options(
            selectinload(Lead.product_links).selectinload(LeadProduct.product)
        ).filter(Lead.id == lead_id)
        if team_id is not None:
            query = query.filter(Lead.team_id == team_id)
        return query.first()

    def get_by_public_id(self, db: Session, public_id: str, team_id: int | None = None) -> Lead | None:
        query = db.query(Lead).options(
            selectinload(Lead.product_links).selectinload(LeadProduct.product)
        ).filter(Lead.public_id == public_id)
        if team_id is not None:
            query = query.filter(Lead.team_id == team_id)
        return query.first()

    def get_by_contact_phone(self, db: Session, contact_phone: str, team_id: int | None = None) -> Lead | None:
        query = db.query(Lead).filter(Lead.contact_phone == contact_phone)
        if team_id is not None:
            query = query.filter(Lead.team_id == team_id)
        return query.first()

    def get_by_name(self, db: Session, lead_name: str, team_id: int | None = None) -> Lead | None:
        query = db.query(Lead).filter(Lead.lead_name == lead_name)
        if team_id is not None:
            query = query.filter(Lead.team_id == team_id)
        return query.first()

    def build_list_query(
        self,
        db: Session,
        *,
        team_id: int,
        owner_id: str | None,
        search: str | None,
        filters: list[FilterCondition] | None,
        sorts: list[SortCondition] | None,
    ) -> Query:
        """Return the filtered, ordered lead query without count or pagination."""
        query = db.query(Lead).options(
            selectinload(Lead.product_links).selectinload(LeadProduct.product)
        ).filter(Lead.team_id == team_id)

        if uses_unified_list_query(filters=filters, sorts=sorts):
            if not has_filter_field(filters, "status"):
                query = query.filter(Lead.status != LeadStatus.CONVERTED)
            if owner_id:
                query = query.filter(Lead.owner_id == owner_id)
            _, ordered = build_optional_list_query(
                query,
                LEADS_LIST_QUERY_CATALOG,
                filters=filters,
                sorts=sorts,
                context=ListQueryContext(db=db, team_id=team_id, current_user_id=owner_id),
                search=search,
            )
            return ordered.order_by(Lead.id.asc())

        return self._apply_legacy_list_filters(query, owner_id=owner_id, search=search)

    def _apply_legacy_list_filters(self, query: Query, *, owner_id: str | None, search: str | None) -> Query:
        """Legacy get_multi branches; unified protocol bypasses this."""
        if owner_id:
            query = query.filter(Lead.owner_id == owner_id)
        return apply_search(
            query,
            LEADS_LIST_QUERY_CATALOG,
            search,
            context=ListQueryContext(),
        )

    def get_multi(
        self,
        db: Session,
        team_id: int,
        skip: int = 0,
        limit: int = 100,
        status: LeadStatus | None = None,
        source_ids: list[int] | None = None,
        city: str | None = None,
        owner_id: str | None = None,
        creator_id: str | None = None,
        keyword: str | None = None,
        search: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
        order_by: str | None = None,
        order_dir: str | None = None
    ) -> tuple[list[Lead], int]:
        query = db.query(Lead).options(
            selectinload(Lead.product_links).selectinload(LeadProduct.product)
        ).filter(Lead.team_id == team_id)

        if uses_unified_list_query(filters=filters, sorts=sorts):
            if not has_filter_field(filters, "status"):
                query = query.filter(Lead.status != LeadStatus.CONVERTED)
            if owner_id:
                query = query.filter(Lead.owner_id == owner_id)
            return paginate_optional_list_query(
                query,
                LEADS_LIST_QUERY_CATALOG,
                skip=skip,
                limit=limit,
                filters=filters,
                sorts=sorts,
                context=ListQueryContext(db=db, team_id=team_id, current_user_id=owner_id),
                search=search,
            )

        if status is not None:
            query = query.filter(Lead.status == status)
        else:
            query = query.filter(Lead.status != LeadStatus.CONVERTED)

        if source_ids is not None:
            query = query.filter(Lead.source_id.in_(source_ids))
        if city:
            query = query.filter(Lead.city == city)
        if owner_id:
            query = query.filter(Lead.owner_id == owner_id)
        if creator_id:
            query = query.filter(Lead.creator_id == creator_id)
        if keyword:
            query = query.filter(
                or_(
                    Lead.lead_name.like(f"%{keyword}%"),
                    Lead.contact_name.like(f"%{keyword}%"),
                    Lead.contact_phone.like(f"%{keyword}%"),
                    exists().where(
                        LeadProduct.lead_id == Lead.id,
                        LeadProduct.team_id == Lead.team_id,
                        Product.id == LeadProduct.product_id,
                        Product.name.like(f"%{keyword}%"),
                    ),
                )
            )
        if filters:
            query = self._apply_filters(query, filters, db=db, team_id=team_id)
        query = apply_search(
            query,
            LEADS_LIST_QUERY_CATALOG,
            search,
            context=ListQueryContext(db=db, team_id=team_id, current_user_id=owner_id),
        )

        total = query.count()

        query = self._apply_sort(query, order_by, order_dir)

        leads = query.offset(skip).limit(limit).all()

        return leads, total

    def _apply_filters(self, query, filters: list[dict[str, Any]], db: Session, team_id: int):
        field_map = {
            "lead_name": (Lead.lead_name, "text"),
            "contact_name": (Lead.contact_name, "text"),
            "contact_phone": (Lead.contact_phone, "text"),
            "city": (Lead.city, "text"),
            "source": (Lead.source_id, "source_id"),
            "company_scale": (Lead.company_scale, "company_scale"),
            "status": (Lead.status, "status"),
            "owner_id": (Lead.owner_id, "text"),
            "created_time": (Lead.created_time, "date"),
            "last_modified_time": (Lead.last_modified_time, "date"),
        }

        for condition in filters:
            field = condition.get("field")
            op = condition.get("op")
            value = condition.get("value")

            if field not in field_map or not op:
                continue

            column, field_type = field_map[field]

            if op == "is_empty":
                if field_type == "source_id":
                    query = query.filter(column.is_(None))
                elif field_type in {"text", "company_scale"}:
                    query = query.filter(or_(column.is_(None), column == ""))
                else:
                    query = query.filter(column.is_(None))
                continue

            if op == "is_not_empty":
                if field_type == "source_id":
                    query = query.filter(column.is_not(None))
                elif field_type in {"text", "company_scale"}:
                    query = query.filter(and_(column.is_not(None), column != ""))
                else:
                    query = query.filter(column.is_not(None))
                continue

            if field_type == "source_id":
                raw_values = value if isinstance(value, list) else [value]
                source_ids = resolve_public_ids_to_ids(db, team_id, raw_values)
                if op in {"eq", "contains"}:
                    query = query.filter(column.in_(source_ids))
                elif op in {"neq", "not_contains"}:
                    if source_ids:
                        query = query.filter(or_(column.is_(None), column.notin_(source_ids)))
                continue

            parsed_value = self._parse_filter_value(field_type, value)
            if parsed_value is None:
                continue

            if field_type == "date":
                if op == "eq":
                    start = datetime.combine(parsed_value.date(), time.min)
                    end = datetime.combine(parsed_value.date(), time.max)
                    query = query.filter(and_(column >= start, column <= end))
                elif op == "before":
                    query = query.filter(column < parsed_value)
                elif op == "after":
                    query = query.filter(column > parsed_value)
                continue

            if isinstance(parsed_value, list):
                filter_values = [
                    item.name if isinstance(item, Enum) else item
                    for item in parsed_value
                ]
                if len(filter_values) == 0:
                    continue

                if op in {"eq", "contains"}:
                    query = query.filter(column.in_(filter_values))
                elif op in {"neq", "not_contains"}:
                    query = query.filter(column.notin_(filter_values))
                continue

            filter_value = parsed_value.name if isinstance(parsed_value, Enum) else parsed_value

            if op == "eq":
                query = query.filter(column == filter_value)
            elif op == "neq":
                query = query.filter(column != filter_value)
            elif op == "contains" and field_type == "text":
                query = query.filter(column.like(f"%{parsed_value}%"))
            elif op == "not_contains" and field_type == "text":
                query = query.filter(column.notlike(f"%{parsed_value}%"))

        return query

    def _parse_filter_value(self, field_type: str, value: Any):
        if value is None or value == "":
            return None

        if isinstance(value, list):
            parsed_values = [
                self._parse_filter_value(field_type, item)
                for item in value
            ]
            return [item for item in parsed_values if item is not None]

        try:
            if field_type == "status":
                return self._parse_enum_value(LeadStatus, value)
            if field_type == "company_scale":
                return self._parse_enum_value(CompanyScale, value)
            if field_type == "number":
                return int(value)
            if field_type == "date":
                value_text = str(value)
                if len(value_text) == 10:
                    return datetime.fromisoformat(f"{value_text}T00:00:00")
                return datetime.fromisoformat(value_text)
        except (TypeError, ValueError):
            return None

        return str(value).strip()

    def _parse_enum_value(self, enum_class, value: Any):
        value_text = str(value).strip()

        for member in enum_class:
            if value == member.value or value_text == str(member.value) or value_text == member.name:
                return member

        return None

    def create(
        self,
        db: Session,
        obj_in: LeadCreate,
        creator_id: str,
        team_id: int,
        *,
        import_by_name: bool = False,
        # False lets the caller commit the lead together with its command record (CRM-306).
        commit: bool = True,
    ) -> Lead:
        product = self._resolve_product_for_write(db, team_id, obj_in.product_public_id)
        lead_data = obj_in.model_dump(exclude={"source_public_id", "source", "product_public_id"})
        if import_by_name:
            source_row = resolve_for_import(db, team_id, obj_in.source or "")
        else:
            source_row = resolve_source_for_entity_write(
                db,
                team_id,
                source_public_id=obj_in.source_public_id,
                legacy_source=obj_in.source,
                required=True,
            )
        lead_data['source_id'] = source_row.id
        lead_data['source'] = source_row.name
        lead_data['creator_id'] = creator_id
        lead_data['owner_id'] = creator_id  # 创建人自动成为负责人
        lead_data['status'] = LeadStatus.FOLLOWING  # 有负责人,状态应为跟进中
        lead_data['team_id'] = team_id

        db_obj = Lead(**lead_data)
        db.add(db_obj)
        db.flush()
        replace_product_links(
            db,
            team_id=team_id,
            link_cls=LeadProduct,
            owner_id=db_obj.id,
            owner_fk="lead_id",
            product=product,
        )
        if commit:
            db.commit()
            db.refresh(db_obj)

        return db_obj

    def _lock_lead(self, db: Session, lead_id: int, team_id: int | None = None) -> Lead | None:
        query = db.query(Lead).filter(Lead.id == lead_id)
        if team_id is not None:
            query = query.filter(Lead.team_id == team_id)
        return query.populate_existing().with_for_update().first()

    def update(self, db: Session, db_obj: Lead, obj_in: LeadUpdate) -> Lead:
        locked = self._lock_lead(db, db_obj.id, team_id=int(db_obj.team_id))
        if locked is None:
            raise ValueError("线索不存在")

        if obj_in.expected_version is not None and locked.version != obj_in.expected_version:
            raise ConflictException("该记录已被他人修改，请刷新后重试")

        fields_set = obj_in.model_fields_set
        if "status" in fields_set and obj_in.status is not None:
            if obj_in.status != locked.status and obj_in.status in (LeadStatus.CONVERTED, LeadStatus.INVALID):
                raise ValueError("已转化或无效状态请通过专用操作流转")
            if locked.status in (LeadStatus.CONVERTED, LeadStatus.INVALID) and obj_in.status != locked.status:
                raise ValueError("已转化或无效线索不支持直接修改状态")
        update_data = obj_in.model_dump(
            exclude_unset=True,
            exclude={"source_public_id", "source", "product_public_id", "expected_version"},
        )
        if "source_public_id" in fields_set or "source" in fields_set:
            source_row = resolve_source_for_entity_write(
                db,
                locked.team_id,
                source_public_id=obj_in.source_public_id if "source_public_id" in fields_set else None,
                legacy_source=obj_in.source if "source" in fields_set else None,
                current_source_id=locked.source_id,
                required=True,
            )
            update_data["source_id"] = source_row.id
            update_data["source"] = source_row.name

        for field, value in update_data.items():
            setattr(locked, field, value)

        if "product_public_id" in fields_set:
            product = self._resolve_product_for_write(db, locked.team_id, obj_in.product_public_id)
            replace_product_links(
                db,
                team_id=locked.team_id,
                link_cls=LeadProduct,
                owner_id=locked.id,
                owner_fk="lead_id",
                product=product,
            )

        locked.version += 1
        db.commit()
        db.refresh(locked)
        return locked

    def _resolve_product_for_write(
        self, db: Session, team_id: int, product_public_id: str | None
    ):
        if first_active_product(db, team_id) is None:
            raise ValueError(EMPTY_CATALOG_MESSAGE)
        return resolve_writable_product(db, team_id, product_public_id)


    def delete(self, db: Session, lead_id: int) -> Lead | None:
        """删除线索\uff0c同时删除关联的跟进记录

        注意\uff1a已转化的线索无法删除\uff08需先删除对应的客户\uff09
        """
        obj = db.query(Lead).filter(Lead.id == lead_id).first()
        if not obj:
            return None

        # 检查是否已转化
        if obj.status == LeadStatus.CONVERTED:
            # 检查是否有对应的客户
            from app.models.customer import Customer
            customer = db.query(Customer).filter(Customer.source_lead_id == lead_id).first()
            if customer:
                raise ValueError(f"该线索已转化为客户「{customer.account_name}」\uff0c无法直接删除。请先删除客户。")

        # 删除关联的跟进记录
        follow_ups = db.query(LeadFollowUp).filter(LeadFollowUp.lead_id == lead_id).all()
        for follow_up in follow_ups:
            db.delete(follow_up)

        db.delete(obj)
        db.commit()
        return obj

    def assign(
        self,
        db: Session,
        lead_id: int,
        owner_id: str,
        *,
        team_id: int | None = None,
        expected_version: int | None = None,
        commit: bool = True,
    ) -> Lead | None:
        lead = self._lock_lead(db, lead_id, team_id=team_id)
        if not lead:
            return None
        if expected_version is not None and lead.version != expected_version:
            raise ConflictException("该记录已被他人修改，请刷新后重试")
        if lead.status in (LeadStatus.CONVERTED, LeadStatus.INVALID):
            raise ValueError("已转化或无效线索不支持分配")
        lead.owner_id = owner_id
        lead.status = LeadStatus.FOLLOWING
        lead.version += 1
        if commit:
            db.commit()
            db.refresh(lead)
        else:
            db.flush()
        return lead

    def claim(
        self,
        db: Session,
        lead_id: int,
        user_id: str,
        team_id: int,
        *,
        expected_version: int | None = None,
        commit: bool = True,
    ) -> Lead | None:
        lead = self._lock_lead(db, lead_id, team_id=team_id)
        if not lead:
            return None
        if expected_version is not None and lead.version != expected_version:
            raise ConflictException("该记录已被他人修改，请刷新后重试")
        if lead.status in (LeadStatus.CONVERTED, LeadStatus.INVALID):
            raise ValueError("已转化或无效线索不支持领取")
        if lead.owner_id is not None:
            raise ValueError("该线索已被领取")
        lead.owner_id = user_id
        lead.status = LeadStatus.FOLLOWING
        lead.version += 1
        if commit:
            db.commit()
            db.refresh(lead)
        else:
            db.flush()
        return lead

    def return_to_pool(
        self,
        db: Session,
        lead_id: int,
        team_id: int,
        *,
        expected_version: int | None = None,
        commit: bool = True,
    ) -> Lead | None:
        lead = self._lock_lead(db, lead_id, team_id=team_id)
        if not lead:
            return None
        if expected_version is not None and lead.version != expected_version:
            raise ConflictException("该记录已被他人修改，请刷新后重试")
        if lead.status in (LeadStatus.CONVERTED, LeadStatus.INVALID):
            raise ValueError("已转化或无效线索不支持退回公海")
        if lead.owner_id is None:
            raise ValueError("该线索已在公海中")
        lead.owner_id = None
        lead.status = LeadStatus.NEW
        lead.version += 1
        if commit:
            db.commit()
            db.refresh(lead)
        else:
            db.flush()
        return lead

    def convert(self, db: Session, lead_id: int) -> Lead | None:
        lead = db.query(Lead).filter(Lead.id == lead_id).first()
        if lead:
            lead.status = LeadStatus.CONVERTED
            lead.version += 1
            db.commit()
            db.refresh(lead)
        return lead

    def mark_invalid(
        self,
        db: Session,
        lead_id: int,
        reason: str,
        operator_id: str | None = None,
        operator_name: str | None = None,
        team_id: int | None = None,
    ) -> Lead | None:
        """标记线索为无效\uff0c记录无效原因"""
        from app.services.operation_log_service import operation_log_service

        lead = db.query(Lead).filter(Lead.id == lead_id).first()
        if lead:
            lead.status = LeadStatus.INVALID
            lead.invalid_reason = reason
            lead.version += 1
            db.commit()
            db.refresh(lead)

            operation_log_service.log(
                db=db,
                event_type="LEAD_MARKED_INVALID",
                event_action="UPDATE",
                resource_type="LEAD",
                resource_id=lead.id,
                operator_id=operator_id or "system",
                operator_name=operator_name,
                team_id=team_id or lead.team_id,
                content={
                    "leadName": lead.lead_name,
                    "invalidReason": reason
                }
            )

        return lead

    def get_conversion_stats(self, db: Session, team_id: int):
        return (
            db.query(
                Lead.source_id.label("source_id"),
                func.count(Lead.id).label("total"),
                func.sum(case((Lead.status == LeadStatus.CONVERTED, 1), else_=0)).label("converted"),
            )
            .filter(Lead.team_id == team_id)
            .group_by(Lead.source_id)
            .all()
        )
    def build_public_list_query(
        self,
        db: Session,
        *,
        team_id: int,
        search: str | None,
        filters: list[FilterCondition] | None,
        sorts: list[SortCondition] | None,
    ) -> Query:
        """Return the filtered, ordered public-pool lead query without pagination."""
        query = db.query(Lead).filter(
            and_(
                Lead.team_id == team_id,
                Lead.owner_id.is_(None),
                Lead.status != LeadStatus.CONVERTED
            )
        )
        _, ordered = build_optional_list_query(
            query,
            LEADS_LIST_QUERY_CATALOG,
            filters=filters,
            sorts=sorts,
            context=ListQueryContext(db=db, team_id=team_id),
            search=search,
        )
        return ordered.order_by(Lead.id.asc())

    def get_public_leads(
        self,
        db: Session,
        team_id: int,
        skip: int = 0,
        limit: int = 100,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
        search: str | None = None,
        order_by: str | None = None,
        order_dir: str | None = None
    ) -> tuple[list[Lead], int]:
        query = db.query(Lead).options(
            selectinload(Lead.product_links).selectinload(LeadProduct.product)
        ).filter(
            and_(
                Lead.team_id == team_id,
                Lead.owner_id.is_(None),
                Lead.status != LeadStatus.CONVERTED
            )
        )
        return paginate_optional_list_query(
            query,
            LEADS_LIST_QUERY_CATALOG,
            skip=skip,
            limit=limit,
            filters=filters,
            sorts=sorts,
            context=ListQueryContext(db=db, team_id=team_id),
            search=search,
            legacy_filters=(
                (lambda legacy_query: self._apply_filters(legacy_query, filters, db=db, team_id=team_id))
                if filters
                else None
            ),
            legacy_sorts=lambda legacy_query: self._apply_sort(legacy_query, order_by, order_dir),
        )

    def _apply_sort(self, query, order_by: str | None, order_dir: str | None):
        allowed_sort_fields = [
            'created_time',
            'lead_name',
            'contact_name',
            'contact_phone',
            'source',
            'city',
            'company_scale',
            'owner_id',
            'status',
            'last_modified_time',
        ]
        if order_by and order_dir and order_by in allowed_sort_fields:
            order_column = getattr(Lead, order_by)
            if order_dir.lower() == 'desc':
                return query.order_by(order_column.desc())
            return query.order_by(order_column.asc())
        return query.order_by(Lead.created_time.desc())

    def get_statistics(self, db: Session, team_id: int, owner_id: str | None = None) -> dict:
        from sqlalchemy import case

        query = db.query(
            func.count(Lead.id).label('total'),
            func.sum(case((Lead.status == LeadStatus.NEW, 1), else_=0)).label('new'),
            func.sum(case((Lead.status == LeadStatus.FOLLOWING, 1), else_=0)).label('following'),
            func.sum(case((Lead.status == LeadStatus.CONVERTED, 1), else_=0)).label('converted'),
            func.sum(case((Lead.status == LeadStatus.INVALID, 1), else_=0)).label('invalid')
        ).filter(Lead.team_id == team_id)

        if owner_id:
            query = query.filter(Lead.owner_id == owner_id)
        
        result = query.first()
        
        return {
            'total': result.total or 0,
            'new': result.new or 0,
            'following': result.following or 0,
            'converted': result.converted or 0,
            'invalid': result.invalid or 0
        }


class LeadFollowUpCRUD:
    def get_by_id(self, db: Session, follow_up_id: int) -> LeadFollowUp | None:
        return db.query(LeadFollowUp).filter(LeadFollowUp.id == follow_up_id).first()

    def get_by_lead_id(self, db: Session, lead_id: int, skip: int = 0, limit: int = 100) -> list[LeadFollowUp]:
        follow_ups = (
            db.query(LeadFollowUp)
            .filter(LeadFollowUp.lead_id == lead_id)
            .order_by(LeadFollowUp.created_time.desc(), LeadFollowUp.id.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )
        follow_ups.reverse()
        return follow_ups

    def create(
        self,
        db: Session,
        obj_in: LeadFollowUpCreate,
        lead_id: int,
        creator_id: str,
        team_id: int,
        operator_name: str | None = None
    ) -> LeadFollowUp:
        from app.services.operation_log_service import operation_log_service

        follow_up_data = obj_in.model_dump()
        follow_up_data['lead_id'] = lead_id
        follow_up_data['creator_id'] = creator_id
        follow_up_data['team_id'] = team_id

        db_obj = LeadFollowUp(**follow_up_data)
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)

        # 记录操作日志
        operation_log_service.log_lead_follow_up(
            db=db,
            lead_id=lead_id,
            follow_up_content=db_obj.content,
            method=db_obj.method,
            operator_id=creator_id,
            operator_name=operator_name,
            next_follow_time=db_obj.next_follow_time.strftime("%Y-%m-%d") if db_obj.next_follow_time else None,
            next_action=db_obj.next_action,
            team_id=team_id,
            follow_up_id=db_obj.id
        )

        return db_obj

    def delete(self, db: Session, follow_up_id: int) -> LeadFollowUp | None:
        obj = db.query(LeadFollowUp).filter(LeadFollowUp.id == follow_up_id).first()
        if obj:
            db.delete(obj)
            db.commit()
        return obj

    def get_upcoming_follow_ups(self, db: Session, team_id: int, user_id: str, days: int = 7) -> list[LeadFollowUp]:
        cutoff_date = business_now() + timedelta(days=days)
        return db.query(LeadFollowUp).join(Lead, Lead.id == LeadFollowUp.lead_id).filter(
            and_(
                Lead.team_id == team_id,
                Lead.owner_id == user_id,
                LeadFollowUp.next_follow_time.isnot(None),
                LeadFollowUp.next_follow_time <= cutoff_date
            )
        ).order_by(LeadFollowUp.next_follow_time.asc()).all()

    def get_latest_by_lead_id(self, db: Session, lead_id: int) -> LeadFollowUp | None:
        """获取线索的最新一条跟进记录"""
        return db.query(LeadFollowUp).filter(
            LeadFollowUp.lead_id == lead_id
        ).order_by(LeadFollowUp.created_time.desc()).first()

    def get_latest_for_team(self, db: Session, *, lead_id: int, team_id: int) -> LeadFollowUp | None:
        return (
            db.query(LeadFollowUp)
            .filter(LeadFollowUp.team_id == team_id, LeadFollowUp.lead_id == lead_id)
            .order_by(LeadFollowUp.created_time.desc(), LeadFollowUp.id.desc())
            .first()
        )

    def update_next_time(
        self,
        db: Session,
        db_obj: LeadFollowUp,
        next_follow_time: datetime,
        next_action: str | None = None
    ) -> LeadFollowUp:
        """更新跟进记录的下次跟进时间和下一步动作"""
        db_obj.next_follow_time = next_follow_time
        if next_action:
            db_obj.next_action = next_action
        db.commit()
        db.refresh(db_obj)
        return db_obj


lead_crud = LeadCRUD()
lead_follow_up_crud = LeadFollowUpCRUD()
