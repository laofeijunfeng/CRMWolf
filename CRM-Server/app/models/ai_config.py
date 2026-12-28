"""
AI 配置模型
"""
import base64
import hashlib
import json
import os
from datetime import datetime

from cryptography.fernet import Fernet
from sqlalchemy import BigInteger, DateTime, Float, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


# 生成有效的 Fernet key(从固定种子生成)
# Fernet key 必须是 32 url-safe base64-encoded bytes
def _generate_fernet_key(seed: str) -> bytes:
    """从种子字符串生成有效的 Fernet key"""
    # 使用种子字符串生成 32 字节的 key,然后 base64 编码
    seed_bytes = seed.encode('utf-8')
    # 填充或截断到 32 字节
    padded = seed_bytes.ljust(32)[:32]
    # 转换为 URL-safe base64 编码(Fernet 要求)
    return base64.urlsafe_b64encode(padded)


# 加密密钥(从环境变量获取,或使用默认值)
_ENCRYPTION_SEED = os.environ.get("AI_KEY_ENCRYPTION_KEY", "CRMWolf_AI_Encryption_Key_2024!!")
ENCRYPTION_KEY = _generate_fernet_key(_ENCRYPTION_SEED)


class AIConfig(Base):
    """AI 配置模型\uff08单条记录存储\uff09"""
    __tablename__ = "crm_ai_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)  # 固定为1,只存储一条配置
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    api_host: Mapped[str] = mapped_column(String(255), nullable=False, comment="AI接口基础地址\uff08如 https://api.deepseek.com/v1\uff09")
    api_key_encrypted: Mapped[str] = mapped_column(String(255), nullable=False, comment="加密后的API密钥")
    model_name: Mapped[str] = mapped_column(String(100), nullable=False, comment="模型名称\uff08如 deepseek-chat\uff09")
    temperature: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.1, comment="温度参数\uff08固定0.1\uff09"
    )
    max_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1024, comment="最大tokens\uff08固定1024\uff09"
    )
    structured_output_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="json_object", server_default="json_object"
    )
    thinking_policy: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="compatible",
        server_default="compatible",
        comment="深度思考策略 (compatible | disable_thinking)",
    )
    assistant_verified_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assistant_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间"
    )
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="更新人ID")

    __table_args__ = (
        Index('idx_crm_ai_config_team_id', 'team_id'),
        {'comment': 'AI配置表'}
    )

    def __repr__(self) -> str:
        return f"<AIConfig(id={self.id}, api_host={self.api_host}, model_name={self.model_name})>"

    @staticmethod
    def encrypt_api_key(api_key: str) -> str:
        """加密 API Key"""
        fernet = Fernet(ENCRYPTION_KEY)
        return fernet.encrypt(api_key.encode()).decode()

    @staticmethod
    def decrypt_api_key(encrypted_key: str) -> str:
        """解密 API Key"""
        fernet = Fernet(ENCRYPTION_KEY)
        return fernet.decrypt(encrypted_key.encode()).decode()

    @staticmethod
    def capability_fingerprint(
        api_host: str,
        api_key: str,
        model: str,
        output_mode: str = "json_object",
        thinking_policy: str = "compatible",
    ) -> str:
        """Bind assistant verification to the exact credentials, protocol, and thinking policy."""
        value = json.dumps(
            [api_host, api_key, model, output_mode, thinking_policy],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @staticmethod
    def mask_api_key(api_key: str) -> str:
        """掩码 API Key\uff08返回前8位 + ****\uff09"""
        if len(api_key) <= 8:
            return "****"
        return api_key[:8] + "****"