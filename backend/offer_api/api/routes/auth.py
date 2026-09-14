from fastapi import APIRouter, HTTPException, status
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from offer_api.api.dependencies import CurrentUser, DatabaseSession
from offer_api.core.security import create_access_token, hash_password, verify_password
from ai.effort_reference import load_profiles
from ai.skill_reference import load_skills
from offer_api.db.models import AuditEvent, Skill, User, UserProfile, UserSkill
from offer_api.domain.enums import UserRole
from offer_api.schemas.auth import (
    EngineerProfileResponse,
    EngineerSkill,
    EngineerProfileUpdate,
    LoginRequest,
    OperationalProfileOption,
    OperationalSkillOption,
    SignupRequest,
    TokenResponse,
    UserResponse,
)

router = APIRouter(prefix="/auth")


def email_already_registered() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="An account with this email already exists",
    )


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, database: DatabaseSession) -> TokenResponse:
    email = str(payload.email).lower()
    if database.scalar(select(User.id).where(func.lower(User.email) == email)) is not None:
        raise email_already_registered()

    user = User(
        email=email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=UserRole.ENGINEER,
        is_active=True,
    )
    database.add(user)
    try:
        database.flush()
    except IntegrityError:
        database.rollback()
        raise email_already_registered() from None

    database.add(
        AuditEvent(
            actor_id=user.id,
            event_type="user.registered",
            details={"role": UserRole.ENGINEER.value},
        )
    )
    database.commit()

    return TokenResponse(
        access_token=create_access_token(user.id),
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, database: DatabaseSession) -> TokenResponse:
    user = database.scalar(
        select(User).where(func.lower(User.email) == payload.email.lower())
    )
    if user is None or not user.is_active or not verify_password(
        payload.password, user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    return TokenResponse(
        access_token=create_access_token(user.id),
        user=UserResponse.model_validate(user),
    )


@router.get("/me", response_model=UserResponse)
def current_user(user: CurrentUser) -> User:
    return user


def _engineer_only(user: User) -> None:
    if user.role != UserRole.ENGINEER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operational profiles are available only to engineers",
        )


def _profile_response(database: DatabaseSession, user: User) -> EngineerProfileResponse:
    profile = database.scalar(
        select(UserProfile).where(UserProfile.user_id == user.id).order_by(UserProfile.id)
    )
    user_skills = database.scalars(
        select(Skill)
        .join(UserSkill, UserSkill.skill_id == Skill.id)
        .where(UserSkill.user_id == user.id)
        .order_by(Skill.name)
    ).all()
    skill_catalogue = [item for item in load_skills() if item.active]
    controlled_codes = {item.code for item in skill_catalogue}
    options = [
        OperationalProfileOption(
            code=item.code,
            name=item.name,
            description=item.description,
            applicable_resource_categories=list(item.applicable_resource_categories),
        )
        for item in load_profiles()
        if item.active
    ]
    return EngineerProfileResponse(
        configured=profile is not None,
        profile_code=profile.profile_code if profile else None,
        skills=[
            EngineerSkill(
                code=item.code,
                name=item.name,
                is_custom=item.code not in controlled_codes,
            )
            for item in user_skills
        ],
        options=options,
        skill_options=[
            OperationalSkillOption(
                code=item.code,
                name=item.name,
                suggested_profiles=list(item.suggested_profiles),
            )
            for item in skill_catalogue
        ],
    )


@router.get("/operational-profile", response_model=EngineerProfileResponse)
def get_operational_profile(database: DatabaseSession, user: CurrentUser) -> EngineerProfileResponse:
    _engineer_only(user)
    return _profile_response(database, user)


@router.put("/operational-profile", response_model=EngineerProfileResponse)
def update_operational_profile(
    payload: EngineerProfileUpdate,
    database: DatabaseSession,
    user: CurrentUser,
) -> EngineerProfileResponse:
    _engineer_only(user)
    active_codes = {item.code for item in load_profiles() if item.active}
    if payload.profile_code not in active_codes:
        raise HTTPException(status_code=422, detail="Unknown or inactive operational profile")

    database.execute(delete(UserProfile).where(UserProfile.user_id == user.id))
    database.execute(delete(UserSkill).where(UserSkill.user_id == user.id))
    database.add(
        UserProfile(
            user_id=user.id,
            profile_code=payload.profile_code,
            weekly_capacity_days=Decimal("5"),
        )
    )
    skill_catalogue = [item for item in load_skills() if item.active]
    skills_by_code = {item.code: item for item in skill_catalogue}
    skills_by_name = {item.name.casefold(): item for item in skill_catalogue}
    persisted_codes: list[str] = []
    for submitted_skill in payload.skills:
        controlled = skills_by_code.get(submitted_skill.upper()) or skills_by_name.get(
            submitted_skill.casefold()
        )
        skill_code = controlled.code if controlled else submitted_skill.upper()
        skill_name = controlled.name if controlled else submitted_skill
        if skill_code in persisted_codes:
            continue
        skill = database.scalar(select(Skill).where(func.lower(Skill.code) == skill_code.lower()))
        if skill is None:
            skill = Skill(code=skill_code, name=skill_name)
            database.add(skill)
            database.flush()
        database.add(UserSkill(user_id=user.id, skill_id=skill.id, proficiency=3))
        persisted_codes.append(skill_code)
    database.add(
        AuditEvent(
            actor_id=user.id,
            event_type="user.operational_profile_updated",
            details={"profile_code": payload.profile_code, "skill_codes": persisted_codes},
        )
    )
    database.commit()
    return _profile_response(database, user)
