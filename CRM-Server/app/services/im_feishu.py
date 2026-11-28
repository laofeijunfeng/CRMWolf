"""Feishu event validation; the legacy Agent input channel is retired."""

import base64
import hashlib
import json
import logging
from typing import Any

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from sqlalchemy.orm import Session

from app.crud.oauth import oauth_provider_config_crud
from app.models.im_bot import IMBotProvider
from app.models.oauth import OAuthProviderConfig

logger = logging.getLogger(__name__)


class FeishuBotEventError(Exception):
    pass


class FeishuBotService:
    async def handle_event(
        self,
        db: Session,
        payload: dict[str, Any],
        raw_body: bytes,
    ) -> dict[str, Any]:
        del raw_body
        encrypted_config = None
        if "encrypt" in payload:
            payload, encrypted_config = self._decrypt_event_payload(db, payload["encrypt"])

        if payload.get("type") == "url_verification":
            self._resolve_url_verification_config(db, payload, encrypted_config)
            return {"challenge": payload.get("challenge")}

        header = payload.get("header") or {}
        event = payload.get("event") or {}
        app_id = header.get("app_id")
        logger.info(
            "收到飞书机器人事件: event_id=%s event_type=%s app_id=%s",
            header.get("event_id"),
            header.get("event_type"),
            app_id,
        )
        integration_config = encrypted_config or (
            oauth_provider_config_crud.get_by_app_id(db, IMBotProvider.FEISHU, app_id) if app_id else None
        )
        if not integration_config:
            raise FeishuBotEventError("未找到匹配的飞书第三方集成配置")
        if app_id and integration_config.app_id and app_id != integration_config.app_id:
            raise FeishuBotEventError("飞书事件 App ID 与第三方集成配置不匹配")
        payload_token = payload.get("token") or header.get("token")
        if integration_config.bot_verification_token and payload_token != integration_config.bot_verification_token:
            raise FeishuBotEventError("飞书事件校验 Token 不匹配")

        message = event.get("message") or {}
        event_id = (
            header.get("event_id") or message.get("message_id") or event.get("message_id") or event.get("messageId")
        )
        if not event_id:
            raise FeishuBotEventError("飞书事件缺少 event_id")

        # Retire new input before any inbound record, session, receipt, Agent or reply.
        # Historical bot_enabled values cannot reopen this channel.
        return {"message": "bot retired"}

    def _resolve_url_verification_config(
        self,
        db: Session,
        payload: dict[str, Any],
        integration_config: OAuthProviderConfig | None = None,
    ) -> OAuthProviderConfig:
        token = payload.get("token") or ((payload.get("header") or {}).get("token"))
        app_id = (payload.get("header") or {}).get("app_id")
        if integration_config and app_id and integration_config.app_id and app_id != integration_config.app_id:
            raise FeishuBotEventError("飞书事件 App ID 与第三方集成配置不匹配")
        if integration_config is None and app_id:
            integration_config = oauth_provider_config_crud.get_by_app_id(db, IMBotProvider.FEISHU, app_id)
        if integration_config is None and token:
            integration_config = oauth_provider_config_crud.get_by_verification_token(db, IMBotProvider.FEISHU, token)
        if not integration_config:
            raise FeishuBotEventError("未找到匹配的飞书第三方集成配置")
        if integration_config.bot_verification_token and token != integration_config.bot_verification_token:
            raise FeishuBotEventError("飞书事件校验 Token 不匹配")
        return integration_config

    def _decrypt_event_payload(self, db: Session, encrypted_payload: str) -> tuple[dict[str, Any], OAuthProviderConfig]:
        configs = oauth_provider_config_crud.list_with_encrypt_key(db, IMBotProvider.FEISHU)
        decrypted_candidates: list[tuple[dict[str, Any], OAuthProviderConfig]] = []
        for integration_config in configs:
            try:
                decrypted = self._decrypt_with_key(encrypted_payload, integration_config.bot_encrypt_key or "")
                payload = json.loads(decrypted)
                app_id = (payload.get("header") or {}).get("app_id")
                if app_id and integration_config.app_id == app_id:
                    return payload, integration_config
                decrypted_candidates.append((payload, integration_config))
            except Exception:
                continue
        if len(decrypted_candidates) == 1:
            return decrypted_candidates[0]
        if decrypted_candidates:
            raise FeishuBotEventError(
                "飞书加密事件匹配到多个第三方集成配置\N{FULLWIDTH COMMA}请检查 App ID 和 Encrypt Key"
            )
        raise FeishuBotEventError("飞书加密事件解密失败\N{FULLWIDTH COMMA}请检查 Encrypt Key 配置")

    def _decrypt_with_key(self, encrypted_payload: str, encrypt_key: str) -> str:
        key = hashlib.sha256(encrypt_key.encode("utf-8")).digest()
        encrypted_bytes = base64.b64decode(encrypted_payload)
        if len(encrypted_bytes) <= 16:
            raise ValueError("encrypted payload is too short")
        iv = encrypted_bytes[:16]
        encrypted_event = encrypted_bytes[16:]
        cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
        decryptor = cipher.decryptor()
        decrypted = decryptor.update(encrypted_event) + decryptor.finalize()
        padding = decrypted[-1]
        if padding < 1 or padding > 16:
            raise ValueError("invalid padding")
        return decrypted[:-padding].decode("utf-8")


feishu_bot_service = FeishuBotService()
