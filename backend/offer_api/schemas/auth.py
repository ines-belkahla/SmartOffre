from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from offer_api.domain.enums import UserRole


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class SignupRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=8, max_length=256)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if len(normalized) < 2:
            raise ValueError("Full name must contain at least 2 characters")
        return normalized


class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    role: UserRole

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class OperationalProfileOption(BaseModel):
    code: str
    name: str
    description: str
    applicable_resource_categories: list[str]


class OperationalSkillOption(BaseModel):
    code: str
    name: str
    suggested_profiles: list[str]


class EngineerSkill(BaseModel):
    code: str
    name: str
    is_custom: bool


class EngineerProfileResponse(BaseModel):
    configured: bool
    profile_code: str | None
    skills: list[EngineerSkill]
    options: list[OperationalProfileOption]
    skill_options: list[OperationalSkillOption]


class EngineerProfileUpdate(BaseModel):
    profile_code: str = Field(min_length=1, max_length=50)
    skills: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("profile_code")
    @classmethod
    def normalize_profile_code(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("skills")
    @classmethod
    def normalize_skills(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values:
            skill = " ".join(value.split())
            if not skill:
                continue
            if len(skill) > 80:
                raise ValueError("Each skill must contain at most 80 characters")
            if skill.casefold() not in {item.casefold() for item in normalized}:
                normalized.append(skill)
        return normalized
