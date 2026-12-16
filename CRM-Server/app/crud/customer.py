from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import and_, exists, or_
from sqlalchemy.orm import Query, Session, selectinload

from app.core.exceptions import ConflictException, DuplicateRecordError
from app.core.list_query import (
    FilterCondition,
    ListQueryContext,
    SortCondition,
    apply_search,
    build_optional_list_query,
    paginate_optional_list_query,
    uses_unified_list_query,
)
from app.core.list_query.catalogs import CUSTOMERS_LIST_QUERY_CATALOG
from app.crud.child_dedupe import persist_guarding_duplicate
from app.crud.industry import industry_crud
from app.crud.operation_log import operation_log_crud
from app.crud.product import product_crud
from app.crud.product_intent import (
    EMPTY_CATALOG_MESSAGE,
    INACTIVE_PRODUCT_MESSAGE,
    MISSING_PRODUCT_MESSAGE,
    PRODUCT_NOT_FOUND_MESSAGE,
    ProductNotFoundError,
    match_catalog_product,
    replace_product_links,
)
from app.models.contract import Contract
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct
from app.models.customer_license import CustomerLicense
from app.models.lead import Lead, LeadProduct, LeadStatus
from app.models.opportunity import Opportunity
from app.models.product import Product
from app.schemas.customer import (
    ContactCreate,
    ContactUpdate,
    CustomerCreate,
    CustomerLicenseSnapshotUpdate,
    CustomerUpdate,
    normalize_customer_license_pair,
)
from app.services.acquisition_source_service import get_by_id, resolve_source_for_entity_write
from app.services.customer_license import (
    LICENSE_PRODUCT_REQUIRED_MESSAGE,
    load_manual_license,
    write_manual_license,
)
from app.utils.dedupe_normalizer import mobile_dedupe_key, normalize_mobile
from app.utils.name_normalizer import build_customer_name_dedupe_key
from app.utils.time import business_now

# 客户表单里手填授权的输入字段与审计字段 (CRM-298)
LICENSE_INPUT_FIELDS = (
    "license_type",
    "license_expiry_date",
    "license_is_permanent",
    "license_authorized_users",
    "license_product_public_id",
)
LICENSE_AUDIT_FIELDS = LICENSE_INPUT_FIELDS
LICENSE_USERS_REQUIRE_LICENSE_MESSAGE = "手填授权需要先填写授权类型和到期日"


@dataclass(frozen=True)
class ManualLicenseChange:
    license_type: str | None
    is_permanent: bool
    expiry_date: date | None
    authorized_users: int | None
    users_provided: bool
    product_id: int | None
    before: dict[str, Any]
    after: dict[str, Any]


def _manual_license_audit(db: Session, manual: CustomerLicense | None) -> dict[str, Any]:
    """手填授权行的审计视图: 没有手填行时等同于一组空值。"""
    if manual is None:
        return {
            "license_type": None,
            "license_expiry_date": None,
            "license_is_permanent": False,
            "license_authorized_users": None,
            "license_product_public_id": None,
        }
    product_public_id = None
    if manual.product_id is not None:
        with db.no_autoflush:
            product_public_id = db.query(Product.public_id).filter(Product.id == manual.product_id).scalar()
    return {
        "license_type": manual.license_type,
        "license_expiry_date": None if manual.is_permanent else manual.expiry_date,
        "license_is_permanent": bool(manual.is_permanent),
        "license_authorized_users": manual.authorized_users,
        "license_product_public_id": product_public_id,
    }


def _locked_source_customer(db: Session, *, team_id: int, customer_id: int) -> Customer:
    with db.no_autoflush:
        return db.query(Customer).filter(
            Customer.id == customer_id, Customer.team_id == team_id,
        ).populate_existing().with_for_update().one()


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


def _resolve_create_industry_code(db: Session, industry: str | None) -> str | None:
    if industry is None:
        return None
    industry_value = industry.strip()
    if not industry_value:
        return None

    by_code = industry_crud.get_by_code(db, industry_value)
    if by_code is not None and by_code.is_active == 1:
        return by_code.code

    name_matches = [
        row for row in industry_crud.get_all_active(db) if row.name == industry_value
    ]
    if len(name_matches) == 1:
        return name_matches[0].code

    raise ValueError("行业代码不存在或已停用")



class CustomerCRUD:
    def get_by_id(self, db: Session, customer_id: int, team_id: int | None = None) -> Customer | None:
        query = db.query(Customer).options(
            selectinload(Customer.product_links).selectinload(CustomerProduct.product)
        ).filter(Customer.id == customer_id)
        if team_id is not None:
            query = query.filter(Customer.team_id == team_id)
        return query.first()

    def get_by_public_id(self, db: Session, public_id: str, team_id: int | None = None) -> Customer | None:
        query = db.query(Customer).options(
            selectinload(Customer.product_links).selectinload(CustomerProduct.product)
        ).filter(Customer.public_id == public_id)
        if team_id is not None:
            query = query.filter(Customer.team_id == team_id)
        return query.first()

    def get_by_name(self, db: Session, account_name: str, team_id: int | None = None) -> Customer | None:
        dedupe_key = build_customer_name_dedupe_key(account_name)
        if dedupe_key is None:
            return None
        query = db.query(Customer).filter(
            or_(Customer.account_name_dedupe_key == dedupe_key, Customer.account_name == account_name)
        )
        if team_id is not None:
            query = query.filter(Customer.team_id == team_id)
        return query.first()

    def get_by_source_lead_id(self, db: Session, lead_id: int, team_id: int | None = None) -> Customer | None:
        query = db.query(Customer).filter(Customer.source_lead_id == lead_id)
        if team_id is not None:
            query = query.filter(Customer.team_id == team_id)
        return query.first()

    def build_population_query(
        self,
        db: Session,
        *,
        team_id: int,
        status: str | None = None,
        status_exclude: str | None = None,
        industry: str | None = None,
        industry_exclude: str | None = None,
        city: str | None = None,
        source_ids: Sequence[int] | None = None,
        source_ids_exclude: Sequence[int] | None = None,
        company_scale: str | None = None,
        company_scale_exclude: str | None = None,
        owner_id: str | None = None,
        owner_id_exclude: str | None = None,
        keyword: str | None = None,
        search: str | None = None,
        created_time_start: date | None = None,
        created_time_end: date | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        scope: str | None = None,
        current_user_id: str | None = None,
        include_collaborated: bool = False,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
        chart_question: str | None = None,
        chart_bucket: str | None = None,
    ) -> Query[Customer]:
        query = db.query(Customer).options(
            selectinload(Customer.product_links).selectinload(CustomerProduct.product)
        ).filter(Customer.team_id == team_id)
        current_user_id = str(current_user_id) if current_user_id is not None else None
        if scope == "collaborated" and current_user_id:
            query = query.filter(db.query(CustomerMember.id).filter(
                CustomerMember.team_id == team_id,
                CustomerMember.customer_id == Customer.id,
                CustomerMember.user_id == current_user_id,
                CustomerMember.is_active.is_(True),
            ).exists())
        elif scope == "owned_or_collaborated" and current_user_id:
            query = query.filter(
                Customer.owner_id.isnot(None),
                or_(
                    Customer.owner_id == current_user_id,
                    db.query(CustomerMember.id).filter(
                        CustomerMember.team_id == team_id,
                        CustomerMember.customer_id == Customer.id,
                        CustomerMember.user_id == current_user_id,
                        CustomerMember.is_active.is_(True),
                    ).exists(),
                ),
            )
        elif include_collaborated and current_user_id:
            query = query.filter(or_(
                Customer.owner_id == current_user_id,
                db.query(CustomerMember.id).filter(
                    CustomerMember.team_id == team_id,
                    CustomerMember.customer_id == Customer.id,
                    CustomerMember.user_id == current_user_id,
                    CustomerMember.is_active.is_(True),
                ).exists(),
            ))

        context = ListQueryContext(db=db, team_id=team_id, current_user_id=current_user_id)
        if uses_unified_list_query(filters=filters, sorts=sorts):
            if owner_id:
                query = query.filter(Customer.owner_id.in_(_split_csv(owner_id)))
            _, ordered = build_optional_list_query(
                query, CUSTOMERS_LIST_QUERY_CATALOG, filters=filters, sorts=sorts,
                context=context, search=search,
            )
        else:
            status_values = _split_int_csv(status)
            if status_values:
                query = query.filter(Customer.status.in_(status_values))
            status_exclude_values = _split_int_csv(status_exclude)
            if status_exclude_values:
                query = query.filter(Customer.status.notin_(status_exclude_values))
            if industry:
                query = query.filter(Customer.industry.in_(_split_csv(industry)))
            if industry_exclude:
                query = query.filter(Customer.industry.notin_(_split_csv(industry_exclude)))
            if city:
                query = query.filter(Customer.city == city)
            if source_ids is not None:
                query = query.filter(Customer.source_id.in_(source_ids))
            if source_ids_exclude is not None:
                query = query.filter(or_(
                    Customer.source_id.is_(None), Customer.source_id.notin_(source_ids_exclude),
                ))
            if company_scale:
                query = query.filter(Customer.company_scale.in_(_split_csv(company_scale)))
            if company_scale_exclude:
                query = query.filter(Customer.company_scale.notin_(_split_csv(company_scale_exclude)))
            if owner_id:
                query = query.filter(Customer.owner_id.in_(_split_csv(owner_id)))
            if owner_id_exclude:
                query = query.filter(Customer.owner_id.notin_(_split_csv(owner_id_exclude)))
            if keyword:
                query = query.filter(or_(
                    Customer.account_name.like(f"%{keyword}%"),
                    Customer.industry.like(f"%{keyword}%"),
                    Customer.city.like(f"%{keyword}%"),
                    exists().where(
                        CustomerProduct.customer_id == Customer.id,
                        CustomerProduct.team_id == Customer.team_id,
                        Product.id == CustomerProduct.product_id,
                        Product.name.like(f"%{keyword}%"),
                    ),
                ))
            query = apply_search(query, CUSTOMERS_LIST_QUERY_CATALOG, search, context=context)
            if created_time_start:
                query = query.filter(Customer.created_time >= datetime.combine(created_time_start, time.min))
            if created_time_end:
                query = query.filter(Customer.created_time <= datetime.combine(created_time_end, time.max))
            allowed = {
                "created_time": Customer.created_time,
                "account_name": Customer.account_name,
                "status": Customer.status,
                "industry": Customer.industry,
                "source": Customer.source,
                "city": Customer.city,
                "company_scale": Customer.company_scale,
                "owner_id": Customer.owner_id,
            }
            if order_by in allowed and order_dir:
                column = allowed[order_by]
                direction = column.desc() if order_dir.lower() == "desc" else column.asc()
                query = query.order_by(direction)
            else:
                query = query.order_by(Customer.created_time.desc())
            ordered = query
        return self._apply_chart_bucket(db, team_id, ordered, chart_question, chart_bucket)

    def _apply_chart_bucket(
        self,
        db: Session,
        team_id: int,
        query: Query[Customer],
        chart_question: str | None,
        chart_bucket: str | None,
    ) -> Query[Customer]:
        """Preserve the existing unfiltered chart population until its route owns this filter."""
        del db, team_id, chart_question, chart_bucket
        return query

    def build_list_query(
        self,
        db: Session,
        *,
        team_id: int,
        owner_id: str | None,
        scope: str | None,
        current_user_id: str | None,
        include_collaborated: bool,
        search: str | None,
        filters: list[FilterCondition] | None,
        sorts: list[SortCondition] | None,
    ) -> Query[Customer]:
        """Return the filtered, ordered customer query without count or pagination."""
        query = self.build_population_query(
            db,
            team_id=team_id,
            owner_id=owner_id,
            scope=scope,
            current_user_id=current_user_id,
            include_collaborated=include_collaborated,
            search=search,
            filters=filters,
            sorts=sorts,
        )
        if uses_unified_list_query(filters=filters, sorts=sorts):
            return query.order_by(Customer.id.asc())
        return query

    def get_multi(
        self,
        db: Session,
        team_id: int,
        skip: int = 0,
        limit: int = 100,
        status: str | None = None,
        status_exclude: str | None = None,
        industry: str | None = None,
        industry_exclude: str | None = None,
        city: str | None = None,
        source_ids: list[int] | None = None,
        source_ids_exclude: list[int] | None = None,
        company_scale: str | None = None,
        company_scale_exclude: str | None = None,
        owner_id: str | None = None,
        owner_id_exclude: str | None = None,
        keyword: str | None = None,
        search: str | None = None,
        created_time_start: date | None = None,
        created_time_end: date | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        scope: str | None = None,
        current_user_id: str | None = None,
        include_collaborated: bool = False,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> tuple[list[Customer], int]:
        query = self.build_population_query(
            db,
            team_id=team_id,
            status=status,
            status_exclude=status_exclude,
            industry=industry,
            industry_exclude=industry_exclude,
            city=city,
            source_ids=source_ids,
            source_ids_exclude=source_ids_exclude,
            company_scale=company_scale,
            company_scale_exclude=company_scale_exclude,
            owner_id=owner_id,
            owner_id_exclude=owner_id_exclude,
            keyword=keyword,
            search=search,
            created_time_start=created_time_start,
            created_time_end=created_time_end,
            order_by=order_by,
            order_dir=order_dir,
            scope=scope,
            current_user_id=current_user_id,
            include_collaborated=include_collaborated,
            filters=filters,
            sorts=sorts,
        )
        total = query.order_by(None).count()
        customers = query.offset(skip).limit(limit).all()
        return customers, total

    def create(
        self,
        db: Session,
        obj_in: CustomerCreate,
        creator_id: str,
        team_id: int,
        operator_name: str | None = None,
        *,
        commit: bool = True,
    ) -> Customer:
        from app.services.operation_log_service import operation_log_service

        # Catalog edits take the Team lock before scanning Customer rows. A new
        # customer must enter that same order before it chooses a product.
        product_crud.lock_catalog_team(db, team_id)
        product = self._resolve_product_for_write(db, team_id, obj_in.product_public_id)
        customer_data = obj_in.model_dump(
            exclude={
                "primary_contact",
                "source_public_id",
                "source",
                "product_public_id",
                "license_product_public_id",
                *LICENSE_INPUT_FIELDS,
            }
        )
        source_row = resolve_source_for_entity_write(
            db,
            team_id,
            source_public_id=obj_in.source_public_id,
            legacy_source=obj_in.source,
            required=False,
        )
        if source_row is not None:
            customer_data["source_id"] = source_row.id
            customer_data["source"] = source_row.name
        customer_data["creator_id"] = creator_id
        customer_data["status"] = obj_in.status
        customer_data["team_id"] = team_id
        customer_data["industry"] = _resolve_create_industry_code(db, obj_in.industry)

        if not customer_data.get("owner_id"):
            customer_data["owner_id"] = creator_id

        db_obj = Customer(**customer_data)
        db.add(db_obj)
        db.flush()
        replace_product_links(
            db,
            team_id=team_id,
            link_cls=CustomerProduct,
            owner_id=db_obj.id,
            owner_fk="customer_id",
            product=product,
        )
        self._write_manual_license(db, team_id, db_obj, obj_in)
        if commit:
            db.commit()
            db.refresh(db_obj)

        operation_log_service.log(
            db=db,
            event_type="CUSTOMER_CREATED",
            event_action="CREATE",
            resource_type="CUSTOMER",
            resource_id=db_obj.id,
            operator_id=creator_id,
            operator_name=operator_name,
            content={
                "customerName": db_obj.account_name,
                "industry": db_obj.industry,
                "city": db_obj.city,
                "source": db_obj.source,
                "fromLead": False,
            },
            team_id=team_id,  # ✅ 必须传递 team_id(团队隔离)
            commit=commit,
        )

        return db_obj

    def _resolve_license_product(self, db: Session, team_id: int, product_public_id: str | None) -> Product:
        """手填授权的产品必须是本团队启用中的产品。"""
        if product_public_id is None or not str(product_public_id).strip():
            raise ValueError(LICENSE_PRODUCT_REQUIRED_MESSAGE)
        return self._resolve_product_for_write(db, team_id, product_public_id)

    def _write_manual_license(self, db: Session, team_id: int, customer: Customer, obj_in: CustomerCreate) -> None:
        if obj_in.license_type is None:
            if obj_in.license_authorized_users is not None and "license_authorized_users" in obj_in.model_fields_set:
                raise ValueError(LICENSE_USERS_REQUIRE_LICENSE_MESSAGE)
            return
        product = self._resolve_license_product(db, team_id, obj_in.license_product_public_id)
        write_manual_license(
            db,
            team_id,
            customer,
            license_type=obj_in.license_type,
            is_permanent=bool(obj_in.license_is_permanent),
            expiry_date=obj_in.license_expiry_date,
            authorized_users=obj_in.license_authorized_users,
            users_provided=True,
            product_id=product.id,
            today=business_now().date(),
        )

    def _resolve_manual_license_change(
        self,
        db: Session,
        locked_customer: Customer,
        obj_in: CustomerUpdate,
    ) -> ManualLicenseChange | None:
        """以手填授权行为基准合并请求里的授权字段, 只计算不落库。"""
        fields_set = obj_in.model_fields_set
        if not any(field in fields_set for field in LICENSE_INPUT_FIELDS):
            return None
        team_id = int(locked_customer.team_id)
        manual = load_manual_license(db, team_id, int(locked_customer.id))
        before = _manual_license_audit(db, manual)
        license_type = obj_in.license_type if "license_type" in fields_set else before["license_type"]
        license_expiry_date = (
            obj_in.license_expiry_date if "license_expiry_date" in fields_set else before["license_expiry_date"]
        )
        if "license_is_permanent" in fields_set:
            license_is_permanent = bool(obj_in.license_is_permanent)
        elif "license_expiry_date" in fields_set and obj_in.license_expiry_date is not None:
            # An explicit date means the License is no longer permanent.
            license_is_permanent = False
        else:
            license_is_permanent = bool(before["license_is_permanent"])
        license_type, license_expiry_date, license_is_permanent = normalize_customer_license_pair(
            license_type, license_expiry_date, license_is_permanent
        )
        users_provided = "license_authorized_users" in fields_set
        if license_type is None and users_provided and obj_in.license_authorized_users is not None and manual is None:
            raise ValueError(LICENSE_USERS_REQUIRE_LICENSE_MESSAGE)
        authorized_users = obj_in.license_authorized_users if users_provided else before["license_authorized_users"]
        product_id: int | None
        product_public_id: str | None
        if "license_product_public_id" in fields_set:
            resolved = (
                None
                if obj_in.license_product_public_id is None
                else self._resolve_license_product(db, team_id, obj_in.license_product_public_id)
            )
            product_id = resolved.id if resolved is not None else None
            product_public_id = resolved.public_id if resolved is not None else None
        else:
            product_id = manual.product_id if manual is not None else None
            product_public_id = before["license_product_public_id"]
        after = {
            "license_type": license_type,
            "license_expiry_date": license_expiry_date,
            "license_is_permanent": license_is_permanent,
            "license_authorized_users": authorized_users,
            "license_product_public_id": product_public_id,
        }
        return ManualLicenseChange(
            license_type=license_type,
            is_permanent=license_is_permanent,
            expiry_date=license_expiry_date,
            authorized_users=authorized_users,
            users_provided=users_provided,
            product_id=product_id,
            before=before,
            after=after,
        )

    @staticmethod
    def _apply_manual_license_change(db: Session, locked_customer: Customer, change: ManualLicenseChange) -> None:
        write_manual_license(
            db,
            int(locked_customer.team_id),
            locked_customer,
            license_type=change.license_type,
            is_permanent=change.is_permanent,
            expiry_date=change.expiry_date,
            authorized_users=change.authorized_users,
            users_provided=change.users_provided,
            product_id=change.product_id,
            today=business_now().date(),
        )

    def update_with_audit(
        self,
        db: Session,
        db_obj: Customer,
        obj_in: CustomerUpdate,
    ) -> tuple[Customer, dict[str, Any], dict[str, Any]]:
        if "product_public_id" in obj_in.model_fields_set:
            product_crud.lock_catalog_team(db, int(db_obj.team_id))
        with db.no_autoflush:
            locked_customer = (
                db.query(Customer)
                .options(selectinload(Customer.product_links).selectinload(CustomerProduct.product))
                .filter(Customer.id == db_obj.id, Customer.team_id == db_obj.team_id)
                .populate_existing()
                .with_for_update()
                .first()
            )
        if locked_customer is None:
            raise ConflictException("客户已不存在\uff0c请刷新后确认最新状态")
        if obj_in.expected_version is not None and locked_customer.version != obj_in.expected_version:
            raise ConflictException("客户已发生变化\uff0c请刷新后确认最新状态")

        fields_set = obj_in.model_fields_set
        proposed: dict[str, Any] = {}

        if "industry" in fields_set:
            if obj_in.industry is None:
                proposed["industry"] = None
            else:
                industry = industry_crud.get_by_code_with_parent(db, obj_in.industry)
                if industry is None:
                    raise ValueError("行业代码不存在或已停用")
                if industry.is_active == 1:
                    proposed["industry"] = industry.code
                elif industry.code == locked_customer.industry:
                    proposed["industry"] = locked_customer.industry
                else:
                    raise ValueError("行业代码不存在或已停用")

        if "status" in fields_set:
            if locked_customer.status not in (0, 1):
                raise ValueError("仅允许更新跟进中或已成交客户的状态")
            proposed["status"] = obj_in.status

        license_change = self._resolve_manual_license_change(db, locked_customer, obj_in)

        current_source_row = None
        next_source_row = None
        if "source_public_id" in fields_set or "source" in fields_set:
            current_source_row = get_by_id(db, locked_customer.source_id, locked_customer.team_id)
            next_source_row = resolve_source_for_entity_write(
                db,
                locked_customer.team_id,
                source_public_id=obj_in.source_public_id if "source_public_id" in fields_set else None,
                legacy_source=obj_in.source if "source" in fields_set else None,
                current_source_id=locked_customer.source_id,
                required=False,
            )
            proposed["source_id"] = next_source_row.id if next_source_row else None
            proposed["source"] = next_source_row.name if next_source_row else None

        for field in ("account_name", "city", "address", "company_scale", "default_procurement_method_id"):
            if field in fields_set:
                proposed[field] = getattr(obj_in, field)

        current_product_public_id = None
        next_product_public_id = None
        if "product_public_id" in fields_set:
            current_links = sorted(locked_customer.product_links or [], key=lambda link: link.product_id)
            current_product = current_links[0].product if current_links else None
            current_product_public_id = current_product.public_id if current_product is not None else None
            product = self._resolve_product_for_write(
                db, locked_customer.team_id, obj_in.product_public_id
            )
            next_product_public_id = product.public_id
            product_links_changed = {link.product_id for link in current_links} != {product.id}

        audit_fields = (
            "account_name",
            "city",
            "address",
            "company_scale",
            "source_public_id",
            "default_procurement_method_id",
            "industry",
            "status",
            *LICENSE_AUDIT_FIELDS,
            "product_public_id",
        )

        def _current_audit_value(field: str) -> Any:
            if field == "source_public_id":
                return getattr(current_source_row, "public_id", None)
            if field == "product_public_id":
                return current_product_public_id
            if license_change is not None and field in license_change.before:
                return license_change.before[field]
            return getattr(locked_customer, field)

        def _next_audit_value(field: str) -> Any:
            if field == "source_public_id":
                return getattr(next_source_row, "public_id", None)
            if field == "product_public_id":
                return next_product_public_id
            if field in proposed:
                return proposed[field]
            if license_change is not None and field in license_change.after:
                return license_change.after[field]
            return getattr(locked_customer, field)

        def _field_was_requested(field: str) -> bool:
            if field == "source_public_id":
                return "source_public_id" in fields_set or "source" in fields_set
            if field in LICENSE_AUDIT_FIELDS:
                return license_change is not None
            return field in fields_set

        before: dict[str, Any] = {}
        after: dict[str, Any] = {}
        for field in audit_fields:
            if not _field_was_requested(field):
                continue
            old_value = _current_audit_value(field)
            new_value = _next_audit_value(field)
            if old_value != new_value:
                before[field] = old_value
                after[field] = new_value

        if before or any(getattr(locked_customer, field) != value for field, value in proposed.items()) or (
            "product_public_id" in fields_set and product_links_changed
        ):
            for field, value in proposed.items():
                setattr(locked_customer, field, value)
            if "product_public_id" in fields_set and product_links_changed:
                replace_product_links(
                    db,
                    team_id=locked_customer.team_id,
                    link_cls=CustomerProduct,
                    owner_id=locked_customer.id,
                    owner_fk="customer_id",
                    product=product,
                )
            if license_change is not None and any(field in before for field in LICENSE_AUDIT_FIELDS):
                self._apply_manual_license_change(db, locked_customer, license_change)
            locked_customer.version += 1
            db.commit()
            db.refresh(locked_customer)
        elif "product_public_id" in fields_set:
            # Preserve the command version receipt without rewriting unchanged links.
            locked_customer.version += 1
            db.commit()
            db.refresh(locked_customer)

        return locked_customer, before, after

    def update(self, db: Session, db_obj: Customer, obj_in: CustomerUpdate) -> Customer:
        customer, _before, _after = self.update_with_audit(db, db_obj, obj_in)
        return customer


    def update_license_snapshot(
        self,
        db: Session,
        db_obj: Customer,
        obj_in: CustomerLicenseSnapshotUpdate,
    ) -> tuple[Customer, dict[str, Any], dict[str, Any]]:
        with db.no_autoflush:
            locked_customer = (
                db.query(Customer)
                .filter(Customer.id == db_obj.id, Customer.team_id == db_obj.team_id)
                .populate_existing()
                .with_for_update()
                .first()
            )
        if locked_customer is None:
            raise ConflictException("客户已不存在\uff0c请刷新后确认最新状态")
        if locked_customer.version != obj_in.expected_version:
            raise ConflictException("客户已发生变化\uff0c请刷新后确认最新状态")

        team_id = int(locked_customer.team_id)
        manual = load_manual_license(db, team_id, int(locked_customer.id))
        before = _manual_license_audit(db, manual)
        product_id = manual.product_id if manual is not None else None
        if "license_product_public_id" in obj_in.model_fields_set:
            product_id = (
                self._resolve_license_product(db, team_id, obj_in.license_product_public_id).id
                if obj_in.license_product_public_id is not None
                else None
            )
        requested = {
            "license_type": obj_in.license_type,
            "license_expiry_date": obj_in.license_expiry_date,
            "license_is_permanent": bool(obj_in.license_is_permanent),
        }
        if all(before.get(field) == value for field, value in requested.items()) and product_id == (
            manual.product_id if manual is not None else None
        ):
            locked_customer.version += 1
            db.commit()
            db.refresh(locked_customer)
            return locked_customer, {field: before[field] for field in requested}, dict(requested)
        write_manual_license(
            db,
            team_id,
            locked_customer,
            license_type=obj_in.license_type,
            is_permanent=bool(obj_in.license_is_permanent),
            expiry_date=obj_in.license_expiry_date,
            authorized_users=manual.authorized_users if manual is not None else None,
            users_provided=False,
            product_id=product_id,
            today=business_now().date(),
        )
        locked_customer.version += 1
        after = dict(requested)
        db.commit()
        db.refresh(locked_customer)
        return locked_customer, {field: before[field] for field in requested}, after

    def update_status(self, db: Session, db_obj: Customer, status: int) -> Customer:
        locked_customer = _locked_source_customer(db, team_id=db_obj.team_id, customer_id=db_obj.id)
        if locked_customer.status == status:
            locked_customer.version += 1
            db.commit()
            db.refresh(locked_customer)
            return locked_customer
        locked_customer.status = status
        locked_customer.version += 1
        db.commit()
        db.refresh(locked_customer)
        return locked_customer

    def update_status_with_version(
        self,
        db: Session,
        db_obj: Customer,
        *,
        status: int,
        expected_version: int,
    ) -> Customer:
        with db.no_autoflush:
            locked_customer = (
                db.query(Customer)
                .filter(Customer.id == db_obj.id, Customer.team_id == db_obj.team_id)
                .populate_existing()
                .with_for_update()
                .first()
            )
        if locked_customer is None:
            raise ConflictException("客户已不存在\uff0c请刷新后确认最新状态")
        if locked_customer.version != expected_version:
            raise ConflictException("客户已发生变化\uff0c请刷新后确认最新状态")
        if locked_customer.status == status:
            locked_customer.version += 1
            db.commit()
            db.refresh(locked_customer)
            return locked_customer
        locked_customer.status = status
        locked_customer.version += 1
        db.commit()
        db.refresh(locked_customer)
        return locked_customer

    def update_industry(self, db: Session, customer_id: int, industry: str, team_id: int) -> Customer:
        """更新客户行业字段"""
        with db.no_autoflush:
            customer = (
                db.query(Customer)
                .filter(Customer.id == customer_id, Customer.team_id == team_id)
                .populate_existing()
                .with_for_update()
                .first()
            )
        if not customer:
            raise ValueError("客户不存在")
        if customer.industry == industry:
            return customer
        customer.industry = industry
        customer.version += 1
        db.commit()
        db.refresh(customer)
        return customer

    def delete(
        self, db: Session, db_obj: Customer, operator_id: str | None = None, team_id: int | None = None
    ) -> Customer:
        """删除客户\uff0c如果客户来源于线索\uff0c则恢复线索状态为 FOLLOWING

        注意\uff1a删除前会检查是否存在关联合同\uff0c如有则抛出异常
        """
        from app.services.operation_log_service import operation_log_service

        # Use customer's team_id if not provided
        if team_id is None:
            team_id = db_obj.team_id
        if db_obj.team_id != team_id:
            raise ValueError("客户不存在")
        db_obj = _locked_source_customer(db, team_id=team_id, customer_id=db_obj.id)

        # 检查是否存在关联合同
        contracts = db.query(Contract).filter(
            Contract.customer_id == db_obj.id,
            Contract.team_id == team_id,
            Contract.deleted_at.is_(None),
        ).count()
        if contracts > 0:
            raise ValueError(f"该客户存在 {contracts} 个关联合同\uff0c无法删除。请先删除相关合同。")

        source_lead_id = db_obj.source_lead_id

        if source_lead_id:
            lead = db.query(Lead).filter(Lead.id == source_lead_id).first()
            if lead and lead.status == LeadStatus.CONVERTED:
                lead.status = LeadStatus.FOLLOWING
                lead.version += 1

                operation_log_service.log(
                    db=db,
                    event_type="LEAD_STATUS_RESTORED",
                    event_action="UPDATE",
                    resource_type="LEAD",
                    resource_id=lead.id,
                    operator_id=operator_id or "system",
                    team_id=team_id,
                    content={
                        "leadName": lead.lead_name,
                        "reason": "客户被删除\uff0c恢复线索状态",
                        "oldStatus": "CONVERTED",
                        "newStatus": "FOLLOWING",
                        "deletedCustomerId": db_obj.id,
                        "deletedCustomerName": db_obj.account_name,
                    },
                    commit=False,
                )

        customer_name = db_obj.account_name
        customer_id = db_obj.id

        db.delete(db_obj)
        db.commit()

        operation_log_service.log(
            db=db,
            event_type="CUSTOMER_DELETED",
            event_action="DELETE",
            resource_type="CUSTOMER",
            resource_id=customer_id,
            operator_id=operator_id or "system",
            team_id=team_id,
            content={
                "customerName": customer_name,
                "sourceLeadId": source_lead_id,
                "leadRestored": source_lead_id is not None,
            },
        )

        return db_obj

    def convert_from_lead(
        self,
        db: Session,
        lead_id: int,
        account_name: str | None,
        address: str | None,
        creator_id: str,
        team_id: int,
        default_procurement_method_id: int | None = None,
        operator_name: str | None = None,
        contact_name: str | None = None,
        contact_phone: str | None = None,
        industry: str | None = None,
        product_public_id: str | None = None,
        *,
        commit: bool = True,
    ) -> tuple[Customer, Contact]:
        from app.crud.customer_activity import customer_activity_crud
        from app.services.operation_log_service import operation_log_service

        # Take the catalog Team lock before reading the lead or inserting a
        # customer; catalog edits otherwise miss this new source in their scan.
        product_crud.lock_catalog_team(db, team_id)
        lead = (
            db.query(Lead)
            .options(selectinload(Lead.product_links).selectinload(LeadProduct.product))
            .filter(
                Lead.id == lead_id,
                Lead.team_id == team_id,
            )
            .first()
        )
        if not lead:
            raise ValueError("线索不存在")

        existing_customer = self.get_by_source_lead_id(db, lead_id, team_id)
        if existing_customer:
            raise ValueError("该线索已被转化")

        if not lead.source_id:
            raise ValueError("线索获客来源缺失\uff0c无法转化")
        source_row = get_by_id(db, lead.source_id, team_id)
        if source_row is None:
            raise ValueError("线索获客来源不存在\uff0c无法转化")

        customer = Customer(
            account_name=account_name or lead.lead_name,
            city=lead.city,
            address=address or None,
            company_scale=lead.company_scale.value if lead.company_scale else None,
            industry=_resolve_create_industry_code(db, industry),
            source=source_row.name,
            source_id=lead.source_id,
            status=0,
            owner_id=lead.owner_id or creator_id,
            source_lead_id=lead_id,
            team_id=team_id,
            default_procurement_method_id=default_procurement_method_id,
            creator_id=creator_id,
        )

        db.add(customer)
        db.flush()
        product = self._resolve_convert_product(db, team_id, lead, product_public_id)
        replace_product_links(
            db,
            team_id=team_id,
            link_cls=CustomerProduct,
            owner_id=customer.id,
            owner_fk="customer_id",
            product=product,
        )


        contact = contact_crud.add(
            db,
            values={
                "name": contact_name or lead.contact_name,
                "mobile": contact_phone or lead.contact_phone or "",
                "is_decision_maker": True,
            },
            customer_id=customer.id,
            team_id=team_id,
            is_primary=True,
            commit=False,
        )

        customer_activity_crud.migrate_from_lead(db, lead_id, customer.id, team_id, commit=False)

        lead.status = LeadStatus.CONVERTED
        lead.version += 1

        db.flush()

        operation_log_service.log_lead_converted(
            db=db,
            lead_id=lead_id,
            lead_name=lead.lead_name,
            customer_id=customer.id,
            customer_name=customer.account_name,
            operator_id=creator_id,
            operator_name=operator_name,
            team_id=team_id,
            commit=False,
        )

        operation_log_crud.migrate_lead_logs_to_customer(
            db=db,
            lead_id=lead_id,
            customer_id=customer.id,
            commit=False,
        )

        if commit:
            db.commit()
            db.refresh(customer)
            db.refresh(contact)

        return customer, contact

    def get_statistics(self, db: Session, team_id: int, owner_id: str | None = None) -> dict:
        query = db.query(Customer).filter(Customer.team_id == team_id)

        if owner_id:
            query = query.filter(Customer.owner_id == owner_id)

        customers = query.all()

        return {
            "total": len(customers),
            "following": len([c for c in customers if c.status == 0]),
            "won": len([c for c in customers if c.status == 1]),
            "lost": len([c for c in customers if c.status == 2]),
            "inactive": len([c for c in customers if c.status == 3]),
        }

    def get_trend(self, db: Session, team_id: int, days: int = 30, owner_id: str | None = None) -> list[dict]:
        now = business_now()
        start_date = now - timedelta(days=days)

        query = db.query(Customer).filter(Customer.team_id == team_id, Customer.created_time >= start_date)

        if owner_id:
            query = query.filter(Customer.owner_id == owner_id)

        customers = query.all()

        trend_data = {}
        for customer in customers:
            date_str = customer.created_time.strftime("%Y-%m-%d")
            trend_data[date_str] = trend_data.get(date_str, 0) + 1

        result = []
        for i in range(days):
            date_str = (now - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
            result.append({"date": date_str, "count": trend_data.get(date_str, 0)})

        return result

    def return_to_pool(
        self,
        db: Session,
        customer: Customer,
        return_reason: str,
        team_id: int,
        detailed_reason: str | None = None,
        *,
        expected_version: int | None = None,
        commit: bool = True,
    ) -> Customer:
        locked_customer = _locked_source_customer(db, team_id=team_id, customer_id=customer.id)
        if locked_customer.owner_id is None:
            raise ValueError("该客户已在公海池中")
        if expected_version is not None and locked_customer.version != expected_version:
            raise ValueError("RESOURCE_VERSION_CONFLICT")

        locked_customer.owner_id = None
        locked_customer.return_reason = return_reason
        if detailed_reason:
            locked_customer.return_reason = f"{return_reason}: {detailed_reason}"
        locked_customer.returned_time = business_now()
        locked_customer.version += 1

        if commit:
            db.commit()
            db.refresh(locked_customer)
        return locked_customer

    def build_public_list_query(
        self,
        db: Session,
        *,
        team_id: int,
        search: str | None,
        filters: list[FilterCondition] | None,
        sorts: list[SortCondition] | None,
    ) -> Query:
        """Return the filtered, ordered public-pool customer query without pagination."""
        query = db.query(Customer).filter(Customer.team_id == team_id, Customer.owner_id.is_(None))

        effective_sorts = sorts if sorts else [SortCondition(field="returned_time", direction="desc")]
        _, ordered = build_optional_list_query(
            query,
            CUSTOMERS_LIST_QUERY_CATALOG,
            filters=filters,
            sorts=effective_sorts,
            context=ListQueryContext(db=db, team_id=team_id),
            search=search,
        )
        return ordered.order_by(Customer.id.asc())

    def get_public_customers(
        self,
        db: Session,
        team_id: int,
        skip: int = 0,
        limit: int = 100,
        status: int | None = None,
        city: str | None = None,
        keyword: str | None = None,
        search: str | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> tuple[list[Customer], int]:
        query = db.query(Customer).options(
            selectinload(Customer.product_links).selectinload(CustomerProduct.product)
        ).filter(Customer.team_id == team_id, Customer.owner_id.is_(None))

        if uses_unified_list_query(filters=filters, sorts=sorts):
            effective_sorts = sorts if sorts else [SortCondition(field="returned_time", direction="desc")]
            return paginate_optional_list_query(
                query,
                CUSTOMERS_LIST_QUERY_CATALOG,
                skip=skip,
                limit=limit,
                filters=filters,
                sorts=effective_sorts,
                context=ListQueryContext(db=db, team_id=team_id),
                search=search,
            )

        if status is not None:
            query = query.filter(Customer.status == status)
        if city:
            query = query.filter(Customer.city == city)
        if keyword:
            query = query.filter(
                or_(
                    Customer.account_name.like(f"%{keyword}%"),
                    Customer.industry.like(f"%{keyword}%"),
                    exists().where(
                        CustomerProduct.customer_id == Customer.id,
                        CustomerProduct.team_id == Customer.team_id,
                        Product.id == CustomerProduct.product_id,
                        Product.name.like(f"%{keyword}%"),
                    ),
                )
            )
        query = apply_search(
            query,
            CUSTOMERS_LIST_QUERY_CATALOG,
            search,
            context=ListQueryContext(db=db, team_id=team_id),
        )

        total = query.count()

        allowed_sort_fields = ["returned_time", "account_name", "city", "status", "created_time"]
        if order_by and order_dir and order_by in allowed_sort_fields:
            order_column = getattr(Customer, order_by)
            if order_dir.lower() == "desc":
                query = query.order_by(order_column.desc())
            else:
                query = query.order_by(order_column.asc())
        else:
            query = query.order_by(Customer.returned_time.desc())

        customers = query.offset(skip).limit(limit).all()

        return customers, total

    def claim_customer(
        self,
        db: Session,
        customer: Customer,
        owner_id: str,
        team_id: int,
        *,
        expected_version: int | None = None,
        commit: bool = True,
    ) -> Customer:
        locked_customer = _locked_source_customer(db, team_id=team_id, customer_id=customer.id)
        if locked_customer.owner_id is not None:
            raise ValueError("该客户已有负责人\uff0c无法领取")
        if expected_version is not None and locked_customer.version != expected_version:
            raise ValueError("RESOURCE_VERSION_CONFLICT")

        locked_customer.owner_id = owner_id
        locked_customer.return_reason = None
        locked_customer.returned_time = None
        locked_customer.version += 1

        if commit:
            db.commit()
            db.refresh(locked_customer)

        return locked_customer

    def get_assignment_preview(
        self,
        db: Session,
        customer: Customer,
        team_id: int,
        opportunity_transfer_scope: str = "none",
    ) -> dict[str, object]:
        """Return a read-only impact estimate using the same selection rules as transfer."""
        opportunity_count = 0
        contract_count = 0
        locked_contracts: list[dict[str, str]] = []
        if opportunity_transfer_scope in {"following", "all"}:
            opportunity_query = db.query(Opportunity).filter(
                Opportunity.team_id == team_id, Opportunity.customer_id == customer.id
            )
            if opportunity_transfer_scope == "following":
                opportunity_query = opportunity_query.filter(Opportunity.status == 0)
            opportunities = opportunity_query.all()
            opportunity_count = len(opportunities)
            for opportunity in opportunities:
                contracts = db.query(Contract).filter(
                    Contract.team_id == team_id, Contract.opportunity_id == opportunity.id
                ).all()
                for contract in contracts:
                    approval_phase = str(contract.approval_phase or "").lower()
                    contract_status = str(contract.status or "").upper()
                    if approval_phase == "pending_review" or contract_status in {"PENDING_REVIEW", "SIGNED"}:
                        locked_contracts.append({
                            "public_id": str(contract.contract_number),
                            "object_type": "contract",
                            "status": "SKIPPED_LOCKED",
                            "detail": "合同处于审批中或已签署状态\uff0c提交后不会同步负责人",
                        })
                    else:
                        contract_count += 1
        return {
            "customer_id": customer.public_id,
            "customer_version": customer.version,
            "opportunity_count": opportunity_count,
            "contract_count": contract_count,
            "locked_contract_count": len(locked_contracts),
            "locked_contracts": locked_contracts,
        }

    def assign_customer(
        self,
        db: Session,
        customer: Customer,
        new_owner_id: str,
        team_id: int,
        opportunity_transfer_scope: str = "none",
        *,
        expected_version: int | None = None,
        reason: str | None = None,
        commit: bool = True,
        return_details: bool = False,
    ) -> tuple[Customer, int, int] | dict[str, object]:
        """Transfer ownership atomically and report every affected object.

        ``return_details=False`` preserves the historical three-value return
        used by old callers. New command callers opt into the explicit result
        summary and keep the transaction under API control.
        """
        locked_customer = _locked_source_customer(db, team_id=team_id, customer_id=customer.id)
        if expected_version is not None and locked_customer.version != expected_version:
            raise ValueError("RESOURCE_VERSION_CONFLICT")

        previous_owner_id = locked_customer.owner_id
        if previous_owner_id == new_owner_id:
            raise ValueError("目标负责人已是当前负责人\uff0c无需重复移交")

        locked_customer.owner_id = new_owner_id
        if locked_customer.status == 3:
            locked_customer.status = 0
            locked_customer.return_reason = None
            locked_customer.returned_time = None
        locked_customer.version += 1

        transferred_opportunities = 0
        transferred_contracts = 0
        updated_objects: list[dict[str, str]] = []
        skipped_objects: list[dict[str, str]] = []

        if opportunity_transfer_scope in {"following", "all"}:
            opportunity_query = db.query(Opportunity).filter(
                Opportunity.team_id == team_id, Opportunity.customer_id == locked_customer.id
            )
            if opportunity_transfer_scope == "following":
                opportunity_query = opportunity_query.filter(Opportunity.status == 0)
            opportunities = opportunity_query.with_for_update().all()
            transferred_opportunities = len(opportunities)

            for opportunity in opportunities:
                opportunity.owner_id = new_owner_id
                updated_objects.append({
                    "public_id": opportunity.public_id,
                    "object_type": "opportunity",
                    "status": "SYNCED",
                })

                contracts = (
                    db.query(Contract)
                    .filter(
                        Contract.team_id == team_id,
                        Contract.opportunity_id == opportunity.id,
                    )
                    .with_for_update()
                    .all()
                )
                for contract in contracts:
                    approval_phase = str(contract.approval_phase or "").lower()
                    contract_status = str(contract.status or "").upper()
                    if approval_phase == "pending_review" or contract_status in {"PENDING_REVIEW", "SIGNED"}:
                        skipped_objects.append({
                            "public_id": str(contract.contract_number),
                            "object_type": "contract",
                            "status": "SKIPPED_LOCKED",
                            "detail": "合同处于审批中或已签署状态\uff0c未同步负责人",
                        })
                        continue
                    contract.owner_id = new_owner_id
                    transferred_contracts += 1
                    updated_objects.append({
                        "public_id": str(contract.contract_number),
                        "object_type": "contract",
                        "status": "SYNCED",
                    })

        if commit:
            db.commit()
            db.refresh(locked_customer)

        if not return_details:
            return locked_customer, transferred_opportunities, transferred_contracts
        return {
            "customer": locked_customer,
            "previous_owner_id": previous_owner_id,
            "new_owner_id": new_owner_id,
            "transferred_opportunities": transferred_opportunities,
            "transferred_contracts": transferred_contracts,
            "updated_objects": updated_objects,
            "skipped_objects": skipped_objects,
        }

    def mark_as_lost(
        self,
        db: Session,
        customer: Customer,
        loss_reason: str,
        operator_id: str | None = None,
        operator_name: str | None = None,
    ) -> Customer:
        """标记客户为输单\uff0c记录输单原因"""
        from app.services.operation_log_service import operation_log_service
        customer = _locked_source_customer(db, team_id=customer.team_id, customer_id=customer.id)

        customer.status = 2
        customer.loss_reason = loss_reason
        customer.version += 1

        db.commit()
        db.refresh(customer)

        operation_log_service.log(
            db=db,
            event_type="CUSTOMER_MARKED_LOST",
            event_action="UPDATE",
            resource_type="CUSTOMER",
            resource_id=customer.id,
            operator_id=operator_id or "system",
            operator_name=operator_name,
            team_id=customer.team_id,
            content={"customerName": customer.account_name, "lossReason": loss_reason},
        )

        return customer

    def _resolve_product_for_write(
        self, db: Session, team_id: int, product_public_id: str | None
    ) -> Product:
        # The caller already owns the Team fence. A repeatable-read snapshot
        # may predate a newly added product; read the current catalog instead.
        with db.no_autoflush:
            active = db.query(Product).filter(
                Product.team_id == team_id, Product.is_active.is_(True),
            ).order_by(Product.id).populate_existing().with_for_update().all()
        if not active:
            raise ValueError(EMPTY_CATALOG_MESSAGE)
        if product_public_id is None or not str(product_public_id).strip():
            raise ValueError(MISSING_PRODUCT_MESSAGE)
        matched = match_catalog_product(active, product_public_id)
        if matched is not None:
            return matched
        current = product_crud.current_catalog_product(db, team_id, str(product_public_id).strip())
        if current is None:
            raise ProductNotFoundError(PRODUCT_NOT_FOUND_MESSAGE)
        if not current.is_active:
            raise ValueError(INACTIVE_PRODUCT_MESSAGE)
        return current

    def _resolve_convert_product(
        self,
        db: Session,
        team_id: int,
        lead: Lead,
        product_public_id: str | None,
    ):
        requested = str(product_public_id).strip() if product_public_id is not None else ""
        if requested:
            return self._resolve_product_for_write(db, team_id, requested)
        links = sorted(lead.product_links or [], key=lambda link: link.product_id)
        if links:
            return self._resolve_product_for_write(db, team_id, links[0].product.public_id)
        raise ValueError(MISSING_PRODUCT_MESSAGE)



class ContactCRUD:
    @staticmethod
    def _locked_contact(db: Session, contact: Contact) -> Contact:
        with db.no_autoflush:
            current = db.query(Contact).filter(
                Contact.id == contact.id,
                Contact.team_id == contact.team_id,
                Contact.customer_id == contact.customer_id,
            ).populate_existing().first()
        if current is None:
            raise ValueError("联系人不存在")
        return current

    def get_by_id(self, db: Session, contact_id: int, team_id: int | None = None) -> Contact | None:
        """获取联系人详情

        Args:
            db: 数据库 session
            contact_id: 联系人 ID
            team_id: 团队 ID\uff08可选\uff0c用于团队隔离\uff09

        Returns:
            联系人对象或 None
        """
        query = db.query(Contact).filter(Contact.id == contact_id)
        if team_id is not None:
            query = query.filter(Contact.team_id == team_id)
        return query.first()

    def get_by_customer_id(self, db: Session, customer_id: int, team_id: int | None = None) -> list[Contact]:
        """获取客户下的联系人列表

        Args:
            db: 数据库 session
            customer_id: 客户 ID
            team_id: 团队 ID\uff08可选\uff0c用于团队隔离\uff09

        Returns:
            联系人列表
        """
        query = db.query(Contact).filter(Contact.customer_id == customer_id)
        if team_id is not None:
            query = query.filter(Contact.team_id == team_id)
        return query.all()

    def get_primary_by_customer_id(
        self, db: Session, customer_id: int, team_id: int | None = None
    ) -> Contact | None:
        """获取客户的主联系人

        Args:
            db: 数据库 session
            customer_id: 客户 ID
            team_id: 团队 ID\uff08可选\uff0c用于团队隔离\uff09

        Returns:
            主联系人对象或 None
        """
        query = db.query(Contact).filter(and_(Contact.customer_id == customer_id, Contact.is_primary == 1))
        if team_id is not None:
            query = query.filter(Contact.team_id == team_id)
        return query.first()

    def get_card_contact(self, db: Session, *, customer_id: int, team_id: int) -> Contact | None:
        """Contact shown on notification cards: primary first, else the newest."""
        return (
            db.query(Contact)
            .filter(Contact.team_id == team_id, Contact.customer_id == customer_id)
            .order_by(Contact.is_primary.desc(), Contact.created_time.desc(), Contact.id.desc())
            .first()
        )

    @staticmethod
    def find_duplicate(
        db: Session, *, customer_id: int, team_id: int, mobile: str | None, exclude_id: int | None = None
    ) -> DuplicateRecordError | None:
        """Return the error for an existing contact of this customer with the same normalized mobile."""
        key = mobile_dedupe_key(mobile)
        if key is None:
            return None
        query = db.query(Contact.id, Contact.name).filter(
            Contact.team_id == team_id,
            Contact.customer_id == customer_id,
            Contact.mobile_dedupe_key == key,
        )
        if exclude_id is not None:
            query = query.filter(Contact.id != exclude_id)
        existing = query.order_by(Contact.id).first()
        if existing is None:
            return None
        return DuplicateRecordError(
            entity="contact",
            existing_id=existing.id,
            existing_name=existing.name,
            detail=f"该客户下已有这个手机号的联系人：{existing.name}",  # noqa: RUF001
        )

    def create(
        self,
        db: Session,
        obj_in: ContactCreate,
        customer_id: int,
        team_id: int,
        is_primary: bool = False,
        *,
        commit: bool = True,
    ) -> Contact:
        """创建联系人

        Args:
            db: 数据库 session
            obj_in: 联系人创建 schema
            customer_id: 客户 ID
            team_id: 团队 ID
            is_primary: 是否为主联系人

        Returns:
            创建的联系人对象
        """
        return self.add(
            db, values=obj_in.model_dump(), customer_id=customer_id, team_id=team_id,
            is_primary=is_primary, commit=commit,
        )

    def add(
        self,
        db: Session,
        *,
        values: dict[str, Any],
        customer_id: int,
        team_id: int,
        is_primary: bool,
        commit: bool,
    ) -> Contact:
        """Insert a contact from already-validated values; blocks a duplicate mobile within the customer.

        Internal writers (lead conversion) may pass an empty mobile, which never counts as a duplicate.
        """
        contact_data = dict(values)
        contact_data["mobile"] = normalize_mobile(contact_data.get("mobile"))
        contact_data["customer_id"] = customer_id
        contact_data["team_id"] = team_id
        contact_data["is_primary"] = 1 if is_primary else 0

        mobile = contact_data["mobile"]
        duplicate = self.find_duplicate(db, customer_id=customer_id, team_id=team_id, mobile=mobile)
        if duplicate is not None:
            raise duplicate

        if is_primary:
            existing_primary = self.get_primary_by_customer_id(db, customer_id, team_id)
            if existing_primary:
                existing_primary.is_primary = 0
                existing_primary.post_commit_revision = int(
                    getattr(existing_primary, "post_commit_revision", None) or 1
                ) + 1

        db_obj = Contact(**contact_data)
        db.add(db_obj)
        persist_guarding_duplicate(
            db,
            commit=commit,
            find_duplicate=lambda: self.find_duplicate(
                db, customer_id=customer_id, team_id=team_id, mobile=mobile
            ),
        )
        if commit:
            db.refresh(db_obj)
        return db_obj

    def update(self, db: Session, db_obj: Contact, obj_in: ContactUpdate, *, commit: bool = True) -> Contact:
        update_data = obj_in.model_dump(exclude_unset=True)
        if not update_data:
            return db_obj
        if "mobile" in update_data:
            update_data["mobile"] = normalize_mobile(update_data["mobile"])
        db_obj = self._locked_contact(db, db_obj)
        changed_fields = {field for field, value in update_data.items() if getattr(db_obj, field, None) != value}
        if not changed_fields:
            if commit:
                db.commit()
                db.refresh(db_obj)
            return db_obj
        contact_id, customer_id, team_id = db_obj.id, db_obj.customer_id, db_obj.team_id
        mobile = update_data.get("mobile")
        check_mobile = "mobile" in changed_fields and mobile_dedupe_key(mobile) != db_obj.mobile_dedupe_key

        def find_duplicate() -> DuplicateRecordError | None:
            if not check_mobile:
                return None
            return self.find_duplicate(
                db, customer_id=customer_id, team_id=team_id, mobile=mobile, exclude_id=contact_id
            )

        duplicate = find_duplicate()
        if duplicate is not None:
            db.rollback()
            raise duplicate
        for field, value in update_data.items():
            setattr(db_obj, field, value)
        db_obj.post_commit_revision = int(getattr(db_obj, "post_commit_revision", None) or 1) + 1
        persist_guarding_duplicate(db, commit=commit, find_duplicate=find_duplicate)
        if commit:
            db.refresh(db_obj)
        return db_obj

    def set_primary(self, db: Session, contact: Contact, team_id: int | None = None) -> Contact:
        """设置联系人为主联系人

        Args:
            db: 数据库 session
            contact: 联系人对象
            team_id: 团队 ID\uff08可选\uff0c用于团队隔离\uff09

        Returns:
            更新后的联系人对象
        """
        if team_id is not None and contact.team_id != team_id:
            raise ValueError("联系人不存在")
        contact = self._locked_contact(db, contact)
        customer_id = contact.customer_id
        existing_primary = self.get_primary_by_customer_id(db, customer_id, contact.team_id)
        if contact.is_primary and (existing_primary is None or existing_primary.id == contact.id):
            db.commit()
            db.refresh(contact)
            return contact
        if existing_primary and existing_primary.id != contact.id:
            existing_primary.is_primary = 0
            existing_primary.post_commit_revision = int(
                getattr(existing_primary, "post_commit_revision", None) or 1
            ) + 1
        if not contact.is_primary:
            contact.is_primary = 1
            contact.post_commit_revision = int(getattr(contact, "post_commit_revision", None) or 1) + 1
        db.commit()
        db.refresh(contact)
        return contact

    def delete(self, db: Session, db_obj: Contact) -> Contact:
        db_obj = self._locked_contact(db, db_obj)
        if db_obj.is_primary:
            raise ValueError("不能删除主联系人")
        db.delete(db_obj)
        db.commit()
        return db_obj


customer_crud = CustomerCRUD()
contact_crud = ContactCRUD()
