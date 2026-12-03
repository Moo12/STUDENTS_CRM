import re
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, field_validator

from backend.models.lead import LessonType


def normalize_phone_e164(raw: str) -> str:
    """Normalize any Israeli/international phone to strict E.164."""
    # Strip Unicode directional/formatting marks before processing
    clean = re.sub(r"[^\d\s\-\(\)\+]", "", raw)
    digits = re.sub(r"[\s\-\(\)\+]", "", clean)
    digits = re.sub(r"^00", "", digits)
    if digits.startswith("0"):
        digits = "972" + digits[1:]
    return "+" + digits


class ParentIn(BaseModel):
    name: str
    phone: str
    email: Optional[str] = None

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, v: str) -> str:
        return normalize_phone_e164(v)


class StudentIn(BaseModel):
    name: str
    grade: str
    subject: Optional[str] = None
    phone_e164: Optional[str] = None
    address: Optional[str] = None
    notes: Optional[str] = None
    lesson_rate: Optional[Decimal] = None
    lesson_type: LessonType = LessonType.in_person
    custom_metadata: dict = {}


class LeadPayload(BaseModel):
    external_lead_id: Optional[str] = None
    parent: ParentIn
    student: StudentIn


class IngestEnvelope(BaseModel):
    source: str
    event: str
    payload: LeadPayload


class LeadResponse(BaseModel):
    status: str
    student_id: str
    parent_id: str
