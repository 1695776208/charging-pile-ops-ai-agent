from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db

# 4 级数据权限常量 (严格对应方案 3.3 & 3.4)
DATA_SCOPE_PERSONAL = "personal"  # 个人数据 / 个人管理员
DATA_SCOPE_STATION = "station"    # 站点数据 / 站点管理员
DATA_SCOPE_PROJECT = "project"    # 项目数据 / 项目管理员
DATA_SCOPE_PLATFORM = "platform"  # 平台数据 / 平台管理员

DATA_SCOPE_RANK = {
    DATA_SCOPE_PERSONAL: 1,
    DATA_SCOPE_STATION: 2,
    DATA_SCOPE_PROJECT: 3,
    DATA_SCOPE_PLATFORM: 4,
}

security_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=10)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not hashed_password:
        return False
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(data: dict[str, Any], expires_minutes: Optional[int] = None) -> str:
    settings = get_settings()
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes or settings.JWT_EXPIRE_MINUTES
    )
    to_encode.update({"exp": expire, "iat": datetime.now(timezone.utc)})
    return jwt.encode(to_encode, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录凭证无效或已过期，请重新登录",
        ) from exc


class CurrentUserContext:
    def __init__(
        self,
        user: Any,
        role: Any,
        permissions: list[str],
    ) -> None:
        self.id: str = user.id
        self.username: str = user.username
        self.real_name: str = user.real_name or user.username
        self.phone: str = user.phone or ""
        self.project_id: Optional[str] = user.project_id
        self.station_id: Optional[str] = user.station_id
        self.role_id: Optional[str] = user.role_id
        self.role_code: str = role.role_code if role else "staff"
        self.role_name: str = role.role_name if role else "个人运维员"
        self.data_scope: str = role.data_scope if role else DATA_SCOPE_PERSONAL
        self.permissions: set[str] = set(permissions)
        self.is_active: bool = bool(user.is_active)
        self.user_model = user
        self.role_model = role

    def has_permission(self, perm: str) -> bool:
        if self.data_scope == DATA_SCOPE_PLATFORM or "*" in self.permissions:
            return True
        return perm in self.permissions

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "real_name": self.real_name,
            "phone": self.phone,
            "project_id": self.project_id,
            "station_id": self.station_id,
            "role_id": self.role_id,
            "role_code": self.role_code,
            "role_name": self.role_name,
            "data_scope": self.data_scope,
            "permissions": sorted(self.permissions),
            "is_active": self.is_active,
        }


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    db: AsyncSession = Depends(get_db),
) -> CurrentUserContext:
    from app.models.entities import Role, RolePermission, User

    token: Optional[str] = None
    if credentials and credentials.credentials:
        token = credentials.credentials
    elif request.query_params.get("token"):
        token = request.query_params.get("token")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="未提供认证 Token",
        )

    payload = decode_access_token(token)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token 缺少用户标识")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号已禁用或待管理员审核授权")

    role = None
    perms: list[str] = []
    if user.role_id:
        role_res = await db.execute(select(Role).where(Role.id == user.role_id))
        role = role_res.scalar_one_or_none()
        perm_res = await db.execute(
            select(RolePermission.permission_code).where(RolePermission.role_id == user.role_id)
        )
        perms = [row[0] for row in perm_res.all()]

    return CurrentUserContext(user=user, role=role, permissions=perms)


def require_permission(perm_code: str) -> Callable:
    async def _checker(
        current_user: CurrentUserContext = Depends(get_current_user),
    ) -> CurrentUserContext:
        if not current_user.has_permission(perm_code):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足，缺少接口权限: {perm_code}",
            )
        return current_user

    return _checker


def require_min_data_scope(min_scope: str) -> Callable:
    async def _checker(
        current_user: CurrentUserContext = Depends(get_current_user),
    ) -> CurrentUserContext:
        if DATA_SCOPE_RANK.get(current_user.data_scope, 0) < DATA_SCOPE_RANK.get(min_scope, 4):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足，仅更高级别管理员可执行此操作",
            )
        return current_user

    return _checker


async def require_platform_admin(
    current_user: CurrentUserContext = Depends(get_current_user),
) -> CurrentUserContext:
    if current_user.data_scope != DATA_SCOPE_PLATFORM:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅平台管理员可分配角色权限、管理账号或修改系统规则",
        )
    return current_user


async def require_dispatcher(
    current_user: CurrentUserContext = Depends(get_current_user),
) -> CurrentUserContext:
    if current_user.data_scope not in (DATA_SCOPE_PLATFORM, DATA_SCOPE_PROJECT, DATA_SCOPE_STATION):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅站长、项目管理员或平台管理员可执行一键排班与派单操作",
        )
    return current_user
