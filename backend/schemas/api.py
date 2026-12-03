from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class StudentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    grade: str
    subject: Optional[str] = None
    phone_e164: Optional[str] = None
    status: str
    lesson_type: str
    lesson_rate: Optional[float] = None


class ParentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    phone_e164: str
    email: Optional[str] = None


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    slug: str
    name: str


class StudentSearchResult(BaseModel):
    student: StudentOut
    parent: ParentOut
    source: Optional[SourceOut] = None


class WhatsAppIngest(BaseModel):
    student_id: str
    direction: str  # "inbound" | "outbound"
    body: str
    sent_at: datetime
    contact_phone: Optional[str] = None
    whatsapp_message_id: Optional[str] = None


class WhatsAppLogResponse(BaseModel):
    status: str
    message_id: str
