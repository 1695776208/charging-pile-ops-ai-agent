from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.observability import record_operation_log
from app.core.security import (
    CurrentUserContext,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.models.entities import Project, Role, Station, User
from app.schemas.domain import PasswordLoginRequest, UserProfileUpdate, WechatLoginRequest

router = APIRouter(tags=["认证与个人资料"])


async def _serialize_user_profile(db: AsyncSession, user: User) -> dict:
    role = (await db.execute(select(Role).where(Role.id == user.role_id))).scalar_one_or_none() if user.role_id else None
    project = (await db.execute(select(Project).where(Project.id == user.project_id))).scalar_one_or_none() if user.project_id else None
    station = (await db.execute(select(Station).where(Station.id == user.station_id))).scalar_one_or_none() if user.station_id else None
    return {
        "id": user.id,
        "username": user.username,
        "real_name": user.real_name,
        "phone": user.phone,
        "email": user.email,
        "avatar_url": user.avatar_url,
        "project_id": user.project_id,
        "project_name": project.project_name if project else "",
        "station_id": user.station_id,
        "station_name": station.station_name if station else "",
        "role_id": user.role_id,
        "role_code": role.role_code if role else "",
        "role_name": role.role_name if role else "",
        "data_scope": role.data_scope if role else "personal",
        "is_active": user.is_active,
        "approval_status": user.approval_status,
        "shift_status": user.shift_status,
        "skills": user.skills or [],
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


@router.post("/auth/login")
async def password_login(
    req: PasswordLoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(User).where(or_(User.username == req.username, User.phone == req.username))
    )
    user = res.scalar_one_or_none()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号已禁用或等待管理员授权确认")

    user.last_login_at = datetime.utcnow()
    await record_operation_log(
        db,
        log_type="login",
        module="auth",
        action="账号密码登录",
        operator_id=user.id,
        operator_name=user.real_name or user.username,
        ip_address=request.client.host if request.client else "127.0.0.1",
    )
    await db.commit()

    token = create_access_token({"sub": user.id, "username": user.username})
    profile = await _serialize_user_profile(db, user)
    return {"access_token": token, "token_type": "bearer", "user": profile}


@router.post("/auth/wechat-login")
async def wechat_login(
    req: WechatLoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Section 3.3 & 5.1: 微信授权手机号登录，管理员确认身份并授予权限。"""
    openid = f"wx_openid_{req.code}"
    user = None

    if req.phone:
        res = await db.execute(select(User).where(User.phone == req.phone))
        user = res.scalar_one_or_none()
    if user is None:
        res = await db.execute(select(User).where(User.wechat_openid == openid))
        user = res.scalar_one_or_none()

    # Demo convenience: default staff code maps to staff01
    if user is None and req.code in ("demo_staff", "staff01"):
        res = await db.execute(select(User).where(User.username == "staff01"))
        user = res.scalar_one_or_none()

    if user is None:
        role_res = await db.execute(select(Role).where(Role.role_code == "ROLE_FIELD_STAFF"))
        default_role = role_res.scalar_one_or_none()
        phone_val = req.phone or f"138{abs(hash(req.code)) % 100000000:08d}"
        user = User(
            username=f"wx_{phone_val[-6:]}",
            real_name=req.nickname or f"微信用户_{phone_val[-4:]}",
            phone=phone_val,
            password_hash=hash_password("Wechat@123"),
            wechat_openid=openid,
            avatar_url=req.avatar_url,
            role_id=default_role.id if default_role else None,
            is_active=False,
            approval_status="pending",
        )
        db.add(user)
        await record_operation_log(
            db,
            log_type="login",
            module="auth",
            action="微信授权注册待管理员审核",
            operator_name=user.real_name,
            detail={"phone": phone_val, "code": req.code},
            ip_address=request.client.host if request.client else "127.0.0.1",
        )
        await db.commit()
        return {
            "status": "pending_approval",
            "message": "微信手机号授权成功，已提交管理员确认身份并授予权限",
            "user_id": user.id,
            "phone": user.phone,
        }

    if not user.is_active or user.approval_status == "pending":
        return {
            "status": "pending_approval",
            "message": "账号正在等待管理员审核授权，请联系项目或平台管理员",
            "user_id": user.id,
            "phone": user.phone,
        }

    if not user.wechat_openid:
        user.wechat_openid = openid
    user.last_login_at = datetime.utcnow()
    await record_operation_log(
        db,
        log_type="login",
        module="auth",
        action="微信授权手机号登录",
        operator_id=user.id,
        operator_name=user.real_name,
        ip_address=request.client.host if request.client else "127.0.0.1",
    )
    await db.commit()

    token = create_access_token({"sub": user.id, "username": user.username})
    profile = await _serialize_user_profile(db, user)
    return {"status": "approved", "access_token": token, "token_type": "bearer", "user": profile}


@router.get("/user/profile")
async def get_profile(
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await _serialize_user_profile(db, current_user.user_model)
    profile["permissions"] = sorted(current_user.permissions)
    return profile


@router.put("/user/profile")
async def update_profile(
    req: UserProfileUpdate,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user = current_user.user_model
    if req.real_name is not None:
        user.real_name = req.real_name
    if req.phone is not None:
        user.phone = req.phone
    if req.email is not None:
        user.email = req.email
    if req.avatar_url is not None:
        user.avatar_url = req.avatar_url
    if req.shift_status is not None:
        user.shift_status = req.shift_status
    if req.skills is not None:
        user.skills = req.skills
    db.add(user)
    await db.commit()
    return await _serialize_user_profile(db, user)
