"""文件存储服务\uff1a本地存储发票文件\uff0c支持团队隔离和路径安全校验。"""

import os
import stat
import uuid
from dataclasses import dataclass
from typing import Literal

from app.core.config import get_settings
from app.core.logging import get_logger
from app.utils.time import business_now

logger = get_logger(__name__)


class FileStorageError(Exception):
    """文件存储错误"""
    pass


# 允许的文件扩展名(发票常见格式)
INVOICE_ALLOWED_EXTENSIONS = {
    ".pdf",   # PDF 发票
    ".jpg",   # 图片发票
    ".jpeg",
    ".png",
    ".ofd",   # 电子发票格式
}
CONTRACT_ALLOWED_EXTENSIONS = {
    ".pdf",
    ".docx",
}
ALLOWED_EXTENSIONS = INVOICE_ALLOWED_EXTENSIONS
# 销售助手图片附件:扩展名白名单 + 以文件头识别出的真实类型决定落盘扩展名
ASSISTANT_ATTACHMENT_ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
AssistantImageMime = Literal["image/png", "image/jpeg", "image/webp"]
ASSISTANT_ATTACHMENT_EXTENSIONS_BY_MIME: dict[AssistantImageMime, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}
ASSISTANT_ATTACHMENT_ROOT = "assistant_attachments"
# 销售助手附件保留期:文件 mtime 满该天数即被清理,历史消息同一口径判定「已过期」
ASSISTANT_ATTACHMENT_RETENTION_DAYS = 90

# 最大文件大小(10MB)
MAX_FILE_SIZE = 10 * 1024 * 1024


def detect_image_mime(content: bytes) -> AssistantImageMime | None:
    """按文件头(magic bytes)识别 PNG/JPEG/WEBP;不信任客户端声明的 Content-Type。"""
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True)
class AssistantAttachmentPurgeStats:
    scanned: int
    deleted: int
    failed: int


class FileStorageService:
    """发票文件本地存储服务"""

    def __init__(self, base_dir: str | None = None) -> None:
        """
        Args:
            base_dir: 上传文件基础目录\uff08容器内路径\uff09
        """
        self.base_dir = base_dir or get_settings().UPLOAD_DIR

    def _validate_filename(self, filename: str, allowed_extensions: set[str] | None = None) -> str:
        """校验文件名安全性

        1. 禁止路径穿越\uff08../\uff09
        2. 只允许白名单扩展名
        3. 返回安全的文件名
        """
        # 检查路径穿越
        if ".." in filename or "/" in filename or "\\" in filename:
            raise FileStorageError(f"非法文件名\uff1a{filename}")

        # 检查扩展名
        ext = os.path.splitext(filename)[1].lower()
        extensions = allowed_extensions or ALLOWED_EXTENSIONS
        if ext not in extensions:
            raise FileStorageError(
                f"不允许的文件类型\uff1a{ext}。允许类型\uff1a{', '.join(sorted(extensions))}"
            )

        return filename

    def _generate_safe_filename(self, original_filename: str, entity_id: int) -> str:
        """生成不可碰撞的安全存储文件名。"""
        ext = os.path.splitext(original_filename)[1].lower()
        timestamp = business_now().strftime("%Y%m%d_%H%M%S")
        return f"{entity_id}_{timestamp}_{uuid.uuid4().hex}{ext}"

    def save_invoice_file(
        self,
        team_id: int,
        invoice_id: int,
        filename: str,
        content: bytes,
    ) -> str:
        """保存发票文件

        Args:
            team_id: 团队 ID\uff08用于目录隔离\uff09
            invoice_id: 发票申请 ID
            filename: 原始文件名
            content: 文件内容\uff08bytes\uff09

        Returns:
            文件相对路径\uff08相对于 base_dir\uff09\uff0c用于存储到数据库

        Raises:
            FileStorageError: 文件名非法或存储失败
        """
        # 校验文件大小
        if len(content) > MAX_FILE_SIZE:
            raise FileStorageError(
                f"文件过大\uff1a{len(content)} 字节\uff0c最大允许 {MAX_FILE_SIZE} 字节"
            )

        # 校验文件名
        safe_filename = self._validate_filename(filename, INVOICE_ALLOWED_EXTENSIONS)
        storage_filename = self._generate_safe_filename(safe_filename, invoice_id)

        # 构建目录路径:{base_dir}/invoices/{team_id}/{invoice_id}/
        dir_path = os.path.join(self.base_dir, "invoices", str(team_id), str(invoice_id))

        try:
            # 创建目录(如果不存在)
            os.makedirs(dir_path, exist_ok=True)

            # 写文件
            full_path = os.path.join(dir_path, storage_filename)
            with open(full_path, "wb") as f:
                f.write(content)
        except OSError as e:
            raise FileStorageError(f"文件保存失败\uff1a{e}") from e

        # 返回相对路径
        relative_path = os.path.join("invoices", str(team_id), str(invoice_id), storage_filename)
        return relative_path

    def save_contract_file(
        self,
        team_id: int,
        contract_id: int,
        filename: str,
        content: bytes,
    ) -> str:
        """保存合同附件\uff0c仅允许 PDF 和 DOCX。"""
        return self._save_contract_document("contracts", team_id, contract_id, filename, content)

    def save_contract_change_file(
        self,
        team_id: int,
        contract_id: int,
        filename: str,
        content: bytes,
    ) -> str:
        """保存合同变更附件\uff0c仅允许 PDF 和 DOCX。"""
        return self._save_contract_document("contract_changes", team_id, contract_id, filename, content)

    def save_contract_revoke_file(
        self,
        team_id: int,
        contract_id: int,
        filename: str,
        content: bytes,
    ) -> str:
        """保存合同撤销凭证附件，仅允许 PDF 和 DOCX。"""
        return self._save_contract_document("contract_revokes", team_id, contract_id, filename, content)

    def _save_contract_document(
        self,
        root: str,
        team_id: int,
        contract_id: int,
        filename: str,
        content: bytes,
    ) -> str:
        if len(content) > MAX_FILE_SIZE:
            raise FileStorageError(
                f"文件过大\uff1a{len(content)} 字节\uff0c最大允许 {MAX_FILE_SIZE} 字节"
            )

        safe_filename = self._validate_filename(filename, CONTRACT_ALLOWED_EXTENSIONS)
        storage_filename = self._generate_safe_filename(safe_filename, contract_id)
        dir_path = os.path.join(self.base_dir, root, str(team_id), str(contract_id))

        try:
            os.makedirs(dir_path, exist_ok=True)
            full_path = os.path.join(dir_path, storage_filename)
            with open(full_path, "wb") as f:
                f.write(content)
        except OSError as e:
            raise FileStorageError(f"文件保存失败\uff1a{e}") from e

        return os.path.join(root, str(team_id), str(contract_id), storage_filename)

    def save_assistant_attachment(
        self,
        team_id: int,
        user_id: int,
        filename: str,
        content: bytes,
    ) -> str:
        """保存销售助手图片附件,按团队 + 用户隔离,返回相对路径。"""
        if len(content) > MAX_FILE_SIZE:
            raise FileStorageError(
                f"文件过大:{len(content)} 字节,最大允许 {MAX_FILE_SIZE} 字节"
            )
        self._validate_filename(filename, ASSISTANT_ATTACHMENT_ALLOWED_EXTENSIONS)
        mime_type = detect_image_mime(content)
        if mime_type is None:
            raise FileStorageError("文件内容不是 PNG、JPEG 或 WEBP 图片")

        storage_filename = f"{uuid.uuid4().hex}{ASSISTANT_ATTACHMENT_EXTENSIONS_BY_MIME[mime_type]}"
        relative_dir = os.path.join(ASSISTANT_ATTACHMENT_ROOT, str(team_id), str(user_id))
        try:
            os.makedirs(os.path.join(self.base_dir, relative_dir), exist_ok=True)
            with open(os.path.join(self.base_dir, relative_dir, storage_filename), "wb") as f:
                f.write(content)
        except OSError as e:
            raise FileStorageError(f"文件保存失败:{e}") from e

        return os.path.join(relative_dir, storage_filename)

    def get_full_path(self, relative_path: str) -> str:
        """获取文件完整路径

        Args:
            relative_path: 数据库存储的相对路径

        Returns:
            完整文件路径
        """
        # 安全校验:确保路径在 base_dir 内
        full_path = os.path.join(self.base_dir, relative_path)
        # 规范化路径,防止路径穿越
        real_path = os.path.realpath(full_path)
        real_base = os.path.realpath(self.base_dir)

        if not real_path.startswith(real_base):
            raise FileStorageError("非法路径\uff1a路径超出上传目录范围")

        return full_path

    def file_exists(self, relative_path: str) -> bool:
        """检查文件是否存在"""
        try:
            full_path = self.get_full_path(relative_path)
            return os.path.exists(full_path)
        except FileStorageError:
            return False

    def delete_file(self, relative_path: str) -> bool:
        """删除文件

        Returns:
            True 如果删除成功\uff0cFalse 如果文件不存在
        """
        try:
            full_path = self.get_full_path(relative_path)
            if os.path.exists(full_path):
                os.remove(full_path)
                return True
            return False
        except FileStorageError:
            return False

    def purge_expired_assistant_attachments(self, *, now: float) -> AssistantAttachmentPurgeStats:
        """删除 mtime 已满保留期的销售助手附件。

        只处理 assistant_attachments 下的普通文件(不跟随、不删除符号链接),保留目录;
        幂等,单个文件失败只记日志并继续。
        """
        root = os.path.join(self.base_dir, ASSISTANT_ATTACHMENT_ROOT)
        cutoff = now - ASSISTANT_ATTACHMENT_RETENTION_DAYS * 86400
        scanned = deleted = failed = 0
        if not os.path.isdir(root):
            return AssistantAttachmentPurgeStats(scanned, deleted, failed)

        def on_walk_error(error: OSError) -> None:
            nonlocal failed
            failed += 1
            logger.warning("销售助手附件目录读取失败: %s", error.filename, exc_info=error)

        for dirpath, _dirnames, filenames in os.walk(root, onerror=on_walk_error, followlinks=False):
            for name in filenames:
                path = os.path.join(dirpath, name)
                try:
                    info = os.lstat(path)
                except FileNotFoundError:
                    continue
                except OSError:
                    failed += 1
                    logger.warning("销售助手附件状态读取失败: %s", path, exc_info=True)
                    continue
                if not stat.S_ISREG(info.st_mode):
                    continue
                scanned += 1
                if info.st_mtime > cutoff:
                    continue
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass  # 已被并发删除,目标状态已达成
                except OSError:
                    failed += 1
                    logger.warning("销售助手附件清理失败: %s", path, exc_info=True)
                    continue
                deleted += 1
        return AssistantAttachmentPurgeStats(scanned, deleted, failed)


# 单例实例
file_storage_service = FileStorageService()
