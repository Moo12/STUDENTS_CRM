import re
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, field_validator

from backend.models.lead import LessonType


def normalize_phone_e164(raw: str) -> str:
    """Normalize any Israeli/international phone to strict E.164.

    Handles all common input patterns:
      05X-XXXXXXX      →  +9725XXXXXXXX
      +972-5X-XXXXXXX  →  +9725XXXXXXXX
      00972XXXXXXXXX   →  +972XXXXXXXXX
      +972(0)5XXXXXXX  →  +9725XXXXXXXX  (the (0) notation)
      972XXXXXXXXX     →  +972XXXXXXXXX
    """
    # Strip everything except digits, spaces, dashes, parens, +
    clean = re.sub(r"[^\d\s\-\(\)\+]", "", raw)
    digits = re.sub(r"[\s\-\(\)\+]", "", clean)
    # Strip international dialing prefix 00
    digits = re.sub(r"^00", "", digits)
    # Handle +972(0)5X... → after stripping punctuation becomes 9720XXXXXXXXX (13 digits)
    # Israeli numbers are 12 digits in E.164 (972 + 9 subscriber digits)
    if re.match(r"^9720\d{9}$", digits):
        digits = "972" + digits[4:]
    # Israeli local format: leading 0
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
