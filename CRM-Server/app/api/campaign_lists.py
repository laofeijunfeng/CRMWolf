# ruff: noqa: RUF001 -- Chinese OpenAPI summaries and error messages.
"""FastAPI router for Campaign Lists ("专题作战清单") (CRM-320)."""

from __future__ import annotations

import json
from typing import Annotated, Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session  # noqa: TC002 -- FastAPI resolves dependency types at runtime.

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.core.list_export import ListExportError, list_export_file_response
from app.models.user import User  # noqa: TC001 -- FastAPI resolves dependency types at runtime.
from app.schemas.campaign_list import (
    CampaignCandidateEntitiesResponse,
    CampaignListBatchAddRequest,
    CampaignListBatchAddResponse,
    CampaignListCellPatchRequest,
    CampaignListCellPatchResponse,
    CampaignListCollectionResponse,
    CampaignListCreateRequest,
    CampaignListCreateResponse,
    CampaignListExportRequest,
    CampaignListItemsResponse,
    CampaignListResponse,
    CampaignListUpdateRequest,
    CampaignTemplateResponse,
    EntityCampaignBacklinksResponse,
)
from app.services.campaign_list_service import (
    CampaignListNotFoundError,
    CampaignListPermissionError,
    CampaignListReadOnlyError,
    CampaignListValidationError,
    campaign_list_service,
)

router = APIRouter(prefix="/v1/campaign-lists", tags=["专题作战清单"])


def _handle_service_error(exc: Exception) -> NoReturn:
    if isinstance(exc, CampaignListNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, CampaignListPermissionError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, CampaignListReadOnlyError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, (CampaignListValidationError, ListExportError)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    raise exc


@router.get("/templates", response_model=list[CampaignTemplateResponse], summary="获取内置专题清单模板")
def list_campaign_templates(
    _team_id: Annotated[int, Depends(get_current_user_team)],
    _current_user: Annotated[User, Depends(get_current_active_user)],
) -> list[CampaignTemplateResponse]:
    return campaign_list_service.list_templates()


@router.get(
    "/entity-backlinks",
    response_model=EntityCampaignBacklinksResponse,
    summary="查询单据所属进行中专题清单反显",
)
def get_entity_campaign_backlinks(
    entity_type: Annotated[str, Query(description="业务对象类型: LEAD / CUSTOMER / DEAL_JOURNEY")],
    entity_id: Annotated[str, Query(min_length=1, max_length=64, description="业务对象对外ID")],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> EntityCampaignBacklinksResponse:
    try:
        return campaign_list_service.get_entity_backlinks(
            db,
            team_id=team_id,
            user_id=current_user.id,
            entity_type=entity_type,
            entity_public_id=entity_id,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.get("", response_model=CampaignListCollectionResponse, summary="查询当前用户可见专题清单列表")
def list_campaign_lists(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    list_status: Annotated[str | None, Query(alias="status", description="清单状态: ACTIVE / ARCHIVED")] = None,
    entity_type: Annotated[
        str | None,
        Query(description="绑定对象类型: LEAD / CUSTOMER / DEAL_JOURNEY"),
    ] = None,
) -> CampaignListCollectionResponse:
    try:
        return campaign_list_service.list_campaign_lists(
            db,
            team_id=team_id,
            user_id=current_user.id,
            status=list_status,
            entity_type=entity_type,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.post(
    "",
    response_model=CampaignListCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="新建专题作战清单",
)
def create_campaign_list(
    payload: CampaignListCreateRequest,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CampaignListCreateResponse:
    try:
        return campaign_list_service.create_campaign_list(
            db,
            team_id=team_id,
            user_id=current_user.id,
            payload=payload,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.patch("/{list_id}", response_model=CampaignListResponse, summary="更新专题清单元信息与专属列")
def update_campaign_list(
    payload: CampaignListUpdateRequest,
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CampaignListResponse:
    try:
        return campaign_list_service.update_campaign_list(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
            payload=payload,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.post("/{list_id}/archive", response_model=CampaignListResponse, summary="归档专题清单为只读")
def archive_campaign_list(
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CampaignListResponse:
    try:
        return campaign_list_service.archive_campaign_list(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.post("/{list_id}/restore", response_model=CampaignListResponse, summary="恢复已归档专题清单为进行中")
def restore_campaign_list(
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CampaignListResponse:
    try:
        return campaign_list_service.restore_campaign_list(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.delete("/{list_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除专题清单（不删主业务记录）")
def delete_campaign_list(
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    try:
        campaign_list_service.delete_campaign_list(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except Exception as exc:
        _handle_service_error(exc)


@router.get(
    "/{list_id}/items",
    response_model=CampaignListItemsResponse,
    summary="查询专题清单行数据与权限裁剪全量汇总",
)
def list_campaign_list_items(
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    search: Annotated[str | None, Query(max_length=120)] = None,
    column_filters: Annotated[str | None, Query(description="JSON dict: {column_key: value}")] = None,
    focus_entity_id: Annotated[str | None, Query(max_length=64, description="定位目标业务对象对外ID")] = None,
    auto_locate_focus: Annotated[bool, Query(description="命中 focus_entity_id 时自动切换到所在页")] = True,
) -> CampaignListItemsResponse:
    parsed_filters: dict[str, str] | None = None
    if column_filters:
        try:
            loaded: Any = json.loads(column_filters)
            if not isinstance(loaded, dict):
                raise ValueError("column_filters 必须是 JSON 对象")
            parsed_filters = {str(k): str(v) for k, v in loaded.items() if v is not None}
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的专属列筛选条件") from exc

    try:
        return campaign_list_service.list_items(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
            page=page,
            page_size=page_size,
            search=search,
            column_filters=parsed_filters,
            focus_entity_id=focus_entity_id,
            auto_locate_focus=auto_locate_focus,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.post(
    "/{list_id}/items/batch",
    response_model=CampaignListBatchAddResponse,
    summary="批量加入业务记录到专题清单（自动去重）",
)
def batch_add_campaign_list_items(
    payload: CampaignListBatchAddRequest,
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CampaignListBatchAddResponse:
    try:
        return campaign_list_service.batch_add_items(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
            entity_public_ids=payload.entity_ids,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.patch(
    "/{list_id}/items/{item_id}/cells",
    response_model=CampaignListCellPatchResponse,
    summary="行内修改单个专属列单元格",
)
def patch_campaign_list_item_cell(
    payload: CampaignListCellPatchRequest,
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    item_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CampaignListCellPatchResponse:
    try:
        return campaign_list_service.patch_item_cell(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
            item_public_id=item_id,
            payload=payload,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.delete(
    "/{list_id}/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="从专题清单移出单条记录（不删主记录）",
)
def remove_campaign_list_item(
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    item_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    try:
        campaign_list_service.remove_item(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
            item_public_id=item_id,
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except Exception as exc:
        _handle_service_error(exc)


@router.get(
    "/{list_id}/candidate-entities",
    response_model=CampaignCandidateEntitiesResponse,
    summary="搜索可加入当前专题清单的业务记录",
)
def search_campaign_candidate_entities(
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    search: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 30,
) -> CampaignCandidateEntitiesResponse:
    try:
        return campaign_list_service.search_candidate_entities(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
            search=search,
            limit=limit,
        )
    except Exception as exc:
        _handle_service_error(exc)


@router.post("/{list_id}/export", response_class=FileResponse, summary="导出专题清单可见数据（XLSX）")
def export_campaign_list_items(
    payload: CampaignListExportRequest,
    list_id: Annotated[str, Path(min_length=1, max_length=64)],
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> FileResponse:
    try:
        generated = campaign_list_service.export_items(
            db,
            team_id=team_id,
            user_id=current_user.id,
            list_public_id=list_id,
            payload=payload,
        )
        return list_export_file_response(generated)
    except Exception as exc:
        _handle_service_error(exc)
