from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.models.customer import Customer, CustomerMember
from app.models.role import Role
from app.models.team import UserTeam
from app.models.user import User
from app.models.user_role import UserRole
from app.schemas.customer import (
    CustomerMemberAccessLevel,
    CustomerMemberCreate,
    CustomerMemberRole,
    CustomerMemberUpdate,
)

ACCESS_LEVEL_RANK = {
    "VIEW": 1,
    "FOLLOW_UP": 2,
    "EDIT": 3,
}


class CustomerMemberCRUD:
    def get_by_id(self, db: Session, member_id: int, team_id: int) -> CustomerMember | None:
        return db.query(CustomerMember).filter(
            CustomerMember.id == member_id,
            CustomerMember.team_id == team_id,
            CustomerMember.is_active == True
        ).first()

    def get_active_member(
        self,
        db: Session,
        team_id: int,
        customer_id: int,
        user_id: str,
    ) -> CustomerMember | None:
        return db.query(CustomerMember).filter(
            CustomerMember.team_id == team_id,
            CustomerMember.customer_id == customer_id,
            CustomerMember.user_id == str(user_id),
            CustomerMember.is_active == True
        ).first()

    def has_access(
        self,
        db: Session,
        team_id: int,
        customer_id: int,
        user_id: str,
        required_level: str,
    ) -> bool:
        member = self.get_active_member(db, team_id, customer_id, str(user_id))
        if not member:
            return False
        return ACCESS_LEVEL_RANK.get(member.access_level, 0) >= ACCESS_LEVEL_RANK.get(required_level, 0)

    def active_customer_ids(
        self,
        db: Session,
        team_id: int,
        user_id: int,
        customer_ids: Iterable[int],
    ) -> set[int]:
        """当前用户在其中是有效协作成员 (任意访问级别) 的客户 id; 一次查询, 供列表/看板批量判定."""
        ids = list({int(customer_id) for customer_id in customer_ids})
        if not ids:
            return set()
        rows = (
            db.query(CustomerMember.customer_id)
            .filter(
                CustomerMember.team_id == team_id,
                CustomerMember.user_id == str(user_id),
                CustomerMember.is_active.is_(True),
                CustomerMember.access_level.in_(tuple(ACCESS_LEVEL_RANK)),
                CustomerMember.customer_id.in_(ids),
            )
            .all()
        )
        return {int(row[0]) for row in rows}

    def get_by_customer(self, db: Session, team_id: int, customer_id: int) -> list[CustomerMember]:
        return db.query(CustomerMember).filter(
            CustomerMember.team_id == team_id,
            CustomerMember.customer_id == customer_id,
            CustomerMember.is_active == True
        ).order_by(CustomerMember.created_time.asc()).all()

    def create_or_restore(
        self,
        db: Session,
        team_id: int,
        customer_id: int,
        obj_in: CustomerMemberCreate,
        created_by: str,
        *,
        commit: bool = True,
    ) -> CustomerMember:
        user_id = str(obj_in.user_id)
        existing = db.query(CustomerMember).filter(
            CustomerMember.team_id == team_id,
            CustomerMember.customer_id == customer_id,
            CustomerMember.user_id == user_id,
        ).order_by(CustomerMember.id.desc()).first()

        if existing:
            next_values = {
                "member_role": obj_in.member_role.value,
                "access_level": obj_in.access_level.value,
                "remark": obj_in.remark,
                "created_by": created_by,
                "is_active": True,
            }
            changed = any(getattr(existing, field) != value for field, value in next_values.items())
            for field, value in next_values.items():
                setattr(existing, field, value)
            if changed:
                existing.post_commit_revision = int(getattr(existing, "post_commit_revision", None) or 0) + 1
            if commit:
                db.commit()
                db.refresh(existing)
            else:
                db.flush()
            return existing

        db_obj = CustomerMember(
            team_id=team_id,
            customer_id=customer_id,
            user_id=user_id,
            member_role=obj_in.member_role.value,
            access_level=obj_in.access_level.value,
            remark=obj_in.remark,
            created_by=created_by,
        )
        db.add(db_obj)
        if commit:
            db.commit()
            db.refresh(db_obj)
        else:
            db.flush()
        return db_obj

    def ensure_at_least_access(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        user_id: str,
        member_role: CustomerMemberRole,
        min_access_level: CustomerMemberAccessLevel,
        created_by: str,
        remark: str,
        commit: bool = False,
    ) -> tuple[CustomerMember, bool]:
        """Grant or upgrade customer collaborator access without ever downgrading existing higher access."""
        existing = self.get_active_member(db, team_id, customer_id, str(user_id))
        if existing is not None:
            current_rank = ACCESS_LEVEL_RANK.get(existing.access_level, 0)
            target_rank = ACCESS_LEVEL_RANK.get(min_access_level.value, 0)
            if current_rank >= target_rank:
                return existing, False
        member = self.create_or_restore(
            db,
            team_id=team_id,
            customer_id=customer_id,
            obj_in=CustomerMemberCreate(
                user_id=str(user_id),
                member_role=member_role,
                access_level=min_access_level,
                remark=remark,
            ),
            created_by=str(created_by),
            commit=commit,
        )
        return member, True

    def update(self, db: Session, db_obj: CustomerMember, obj_in: CustomerMemberUpdate) -> CustomerMember:
        update_data = obj_in.model_dump(exclude_unset=True)
        normalized_data = {}
        for field, value in update_data.items():
            normalized_data[field] = value.value if hasattr(value, "value") else value
        changed = any(getattr(db_obj, field, None) != value for field, value in normalized_data.items())
        for field, value in normalized_data.items():
            setattr(db_obj, field, value)
        if changed:
            db_obj.post_commit_revision = int(getattr(db_obj, "post_commit_revision", None) or 0) + 1
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def deactivate(self, db: Session, db_obj: CustomerMember) -> None:
        if db_obj.is_active:
            db_obj.is_active = False
            db_obj.post_commit_revision = int(getattr(db_obj, "post_commit_revision", None) or 0) + 1
        db.commit()

    def get_candidates(self, db: Session, team_id: int, customer_id: int) -> list[dict]:
        customer = db.query(Customer).filter(
            Customer.team_id == team_id,
            Customer.id == customer_id,
        ).first()
        owner_id = customer.owner_id if customer else None
        active_member_user_ids = {
            item[0]
            for item in db.query(CustomerMember.user_id).filter(
                CustomerMember.team_id == team_id,
                CustomerMember.customer_id == customer_id,
                CustomerMember.is_active == True,
            ).all()
        }

        rows = db.query(User).join(
            UserTeam, User.id == UserTeam.user_id
        ).filter(
            UserTeam.team_id == team_id
        ).order_by(User.name.asc()).all()

        role_rows = db.query(UserRole.user_id, Role.name).join(
            Role, (UserRole.role_id == Role.id) & (Role.team_id == UserRole.team_id)
        ).filter(UserRole.team_id == team_id).all()
        roles_by_user: dict[str, list[str]] = {}
        for user_id, role_name in role_rows:
            roles_by_user.setdefault(str(user_id), []).append(role_name)

        return [
            {
                "id": str(user.id),
                "name": user.name,
                "avatar_url": user.avatar_url,
                "roles": roles_by_user.get(str(user.id), []),
                "already_member": str(user.id) == owner_id or str(user.id) in active_member_user_ids,
            }
            for user in rows
        ]


customer_member_crud = CustomerMemberCRUD()
