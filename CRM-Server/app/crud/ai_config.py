"""AI 配置 CRUD"""
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.ai_config import AIConfig
from app.schemas.ai_config import AIConfigCreate, StructuredOutputMode, ThinkingPolicy


class AIConfigCRUD:
    def get_config(self, db: Session, team_id: int) -> AIConfig | None:
        return db.query(AIConfig).filter(AIConfig.team_id == team_id).first()

    def create_config(
        self, db: Session, obj_in: AIConfigCreate, updated_by: int | None = None, team_id: int = 1
    ) -> AIConfig:
        if not obj_in.api_key:
            raise ValueError("首次配置必须提供 API Key")
        db_obj = AIConfig(
            team_id=team_id,
            api_host=obj_in.api_host,
            api_key_encrypted=AIConfig.encrypt_api_key(obj_in.api_key),
            model_name=obj_in.model_name,
            temperature=0.1,
            max_tokens=1024,
            structured_output_mode="json_object",
            thinking_policy="compatible",
            assistant_verified_fingerprint=None,
            assistant_verified_at=None,
            updated_by=updated_by,
        )
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def update_config(
        self, db: Session, db_obj: AIConfig, obj_in: AIConfigCreate, updated_by: int | None = None
    ) -> AIConfig:
        db_obj.api_host = obj_in.api_host
        if obj_in.api_key:
            db_obj.api_key_encrypted = AIConfig.encrypt_api_key(obj_in.api_key)
        db_obj.model_name = obj_in.model_name
        db_obj.structured_output_mode = "json_object"
        db_obj.thinking_policy = "compatible"
        db_obj.assistant_verified_fingerprint = None
        db_obj.assistant_verified_at = None
        db_obj.updated_by = updated_by
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def get_decrypted_api_key(self, db: Session, team_id: int) -> str | None:
        config = self.get_config(db, team_id)
        if config:
            return AIConfig.decrypt_api_key(config.api_key_encrypted)
        return None

    def save_or_update(
        self, db: Session, obj_in: AIConfigCreate, updated_by: int | None = None, team_id: int = 1
    ) -> AIConfig:
        existing = self.get_config(db, team_id)
        if existing:
            return self.update_config(db, existing, obj_in, updated_by)
        return self.create_config(db, obj_in, updated_by, team_id)

    def mark_assistant_verified(
        self,
        db: Session,
        *,
        team_id: int,
        expected_api_host: str,
        expected_api_key_encrypted: str,
        expected_model_name: str,
        tested_fingerprint: str,
        verified_at: datetime,
        output_mode: StructuredOutputMode = "json_object",
        thinking_policy: ThinkingPolicy = "compatible",
    ) -> bool:
        """Atomically certify only the credential snapshot that was actually tested."""
        config = db.query(AIConfig).filter(AIConfig.team_id == team_id).populate_existing().first()
        if config is None:
            return False
        if (
            config.api_host != expected_api_host
            or config.api_key_encrypted != expected_api_key_encrypted
            or config.model_name != expected_model_name
        ):
            db.rollback()
            return False
        try:
            api_key = AIConfig.decrypt_api_key(config.api_key_encrypted)
        except Exception:
            db.rollback()
            return False
        tested = AIConfig.capability_fingerprint(
            config.api_host, api_key, config.model_name, output_mode, thinking_policy,
        )
        if tested != tested_fingerprint:
            db.rollback()
            return False
        changed = db.query(AIConfig).filter(
            AIConfig.id == config.id,
            AIConfig.team_id == team_id,
            AIConfig.api_host == expected_api_host,
            AIConfig.api_key_encrypted == expected_api_key_encrypted,
            AIConfig.model_name == expected_model_name,
        ).update({
            AIConfig.structured_output_mode: output_mode,
            AIConfig.thinking_policy: thinking_policy,
            AIConfig.assistant_verified_fingerprint: tested_fingerprint,
            AIConfig.assistant_verified_at: verified_at,
        }, synchronize_session=False)
        db.commit()
        db.expire_all()
        return changed == 1

    def mark_assistant_unverified(
        self,
        db: Session,
        *,
        team_id: int,
        expected_api_host: str | None = None,
        expected_api_key_encrypted: str | None = None,
        expected_model_name: str | None = None,
    ) -> bool:
        """Clear stale verification claim and thinking policy, guarded by snapshot CAS when supplied."""
        query = db.query(AIConfig).filter(AIConfig.team_id == team_id)
        if expected_api_host is not None:
            query = query.filter(AIConfig.api_host == expected_api_host)
        if expected_api_key_encrypted is not None:
            query = query.filter(AIConfig.api_key_encrypted == expected_api_key_encrypted)
        if expected_model_name is not None:
            query = query.filter(AIConfig.model_name == expected_model_name)
        changed = query.update({
            AIConfig.thinking_policy: "compatible",
            AIConfig.assistant_verified_fingerprint: None,
            AIConfig.assistant_verified_at: None,
        }, synchronize_session=False)
        db.commit()
        db.expire_all()
        return changed == 1


ai_config_crud = AIConfigCRUD()
