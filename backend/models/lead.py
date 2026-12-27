import uuid
from datetime import datetime
from enum import Enum as PyEnum
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class StudentStatus(str, PyEnum):
    new = "new"
    contacted = "contacted"
    trial_lesson = "trial_lesson"
    after_trial_lesson = "after_trial_lesson"
    active = "active"
    inactive = "inactive"
    rejected = "rejected"


class LessonType(str, PyEnum):
    online = "online"
    in_person = "in_person"
    hybrid = "hybrid"


class PaymentType(str, PyEnum):
    direct = "direct"   # parent pays tutor directly
    agency = "agency"   # third-party company pays tutor


class LessonStatus(str, PyEnum):
    tentative         = "tentative"       # booking requested, awaiting tutor approval
    scheduled         = "scheduled"
    pending_approval  = "pending_approval"
    completed         = "completed"
    canceled          = "canceled"
    no_show           = "no_show"


class CancelInitiator(str, PyEnum):
    student = "student"  # התלמיד
    parent  = "parent"   # ההורה
    tutor   = "tutor"    # המורה


class CancelCharge(str, PyEnum):
    none    = "none"     # לא לחייב
    full    = "full"     # לחייב מלא
    partial = "partial"  # לחייב חלקית


class LessonLocation(str, PyEnum):
    student_place = "student_place"  # אצל התלמיד
    my_place      = "my_place"       # אצלי
    online        = "online"         # אונליין


class MessageDirection(str, PyEnum):
    inbound  = "inbound"
    outbound = "outbound"


class NoteKind(str, PyEnum):
    note = "note"
    task = "task"


class NoteSeverity(str, PyEnum):
    low = "low"
    medium = "medium"
    high = "high"
    urgent = "urgent"


class PaymentStatus(str, PyEnum):
    unpaid = "unpaid"
    paid   = "paid"
    waived = "waived"


class PaymentMethod(str, PyEnum):
    cash          = "cash"
    bit           = "bit"
    paybox        = "paybox"
    bank_transfer = "bank_transfer"
    other         = "other"


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    slug: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    payment_type: Mapped[PaymentType] = mapped_column(
        Enum(PaymentType, name="payment_type"), default=PaymentType.direct, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    students: Mapped[list["Student"]] = relationship("Student", back_populates="source")


class Channel(Base):
    __tablename__ = "channels"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    slug: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    students: Mapped[list["Student"]] = relationship("Student", back_populates="channel")


class Parent(Base):
    __tablename__ = "parents"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String, nullable=False)
    phone_e164: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    students: Mapped[list["Student"]] = relationship(
        "Student", back_populates="parent", cascade="all, delete-orphan"
    )


class Student(Base):
    __tablename__ = "students"
    __table_args__ = (
        UniqueConstraint("parent_id", "name", "source_id", name="uq_student_parent_name_source"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    parent_id: Mapped[str] = mapped_column(
        String, ForeignKey("parents.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[str] = mapped_column(
        String, ForeignKey("sources.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    grade: Mapped[str] = mapped_column(String, nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    phone_e164: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    address: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    status: Mapped[StudentStatus] = mapped_column(
        Enum(StudentStatus, name="student_status"), default=StudentStatus.new
    )
    channel_id: Mapped[Optional[str]] = mapped_column(
        String, ForeignKey("channels.id", ondelete="SET NULL"), nullable=True
    )
    lesson_rate: Mapped[Optional[float]] = mapped_column(Numeric(10, 2), nullable=True)
    lesson_type: Mapped[LessonType] = mapped_column(
        Enum(LessonType, name="lesson_type"), default=LessonType.in_person, nullable=False
    )
    default_payment_method: Mapped[Optional[PaymentMethod]] = mapped_column(
        Enum(PaymentMethod, name="payment_method_student"), nullable=True
    )
    custom_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    parent: Mapped["Parent"] = relationship("Parent", back_populates="students")
    source: Mapped["Source"] = relationship("Source", back_populates="students")
    channel: Mapped[Optional["Channel"]] = relationship("Channel", back_populates="students")
    timeline: Mapped[list["Note"]] = relationship(
        "Note", back_populates="student", cascade="all, delete-orphan"
    )
    lessons: Mapped[list["Lesson"]] = relationship(
        "Lesson", back_populates="student", cascade="all, delete-orphan"
    )
    recurring_schedules: Mapped[list["RecurringSchedule"]] = relationship(
        "RecurringSchedule", back_populates="student", cascade="all, delete-orphan"
    )
    whatsapp_messages: Mapped[list["WhatsAppMessage"]] = relationship(
        "WhatsAppMessage", back_populates="student", cascade="all, delete-orphan"
    )


class Note(Base):
    __tablename__ = "notes"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    student_id: Mapped[str] = mapped_column(
        String, ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    body: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[NoteKind] = mapped_column(
        Enum(NoteKind, name="note_kind"), default=NoteKind.note, nullable=False
    )
    severity: Mapped[Optional[NoteSeverity]] = mapped_column(
        Enum(NoteSeverity, name="note_severity"), nullable=True
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    student: Mapped["Student"] = relationship("Student", back_populates="timeline")


class RecurringSchedule(Base):
    __tablename__ = "recurring_schedules"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    student_id: Mapped[str] = mapped_column(
        String, ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)  # 0=Sun..6=Sat (Israeli convention)
    lesson_time: Mapped[str] = mapped_column(String, nullable=False)  # "HH:MM"
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    lesson_rate: Mapped[Optional[float]] = mapped_column(Numeric(10, 2), nullable=True)
    starts_on: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False)
    ends_on: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    student: Mapped["Student"] = relationship("Student", back_populates="recurring_schedules")
    lessons: Mapped[list["Lesson"]] = relationship("Lesson", back_populates="schedule")


class Lesson(Base):
    __tablename__ = "lessons"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    student_id: Mapped[str] = mapped_column(
        String, ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    schedule_id: Mapped[Optional[str]] = mapped_column(
        String, ForeignKey("recurring_schedules.id", ondelete="SET NULL"), nullable=True
    )
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(default=60, nullable=False)
    status: Mapped[LessonStatus] = mapped_column(
        Enum(LessonStatus, name="lesson_status"), default=LessonStatus.scheduled, nullable=False
    )
    lesson_rate: Mapped[Optional[float]] = mapped_column(Numeric(10, 2), nullable=True)
    location: Mapped[Optional[LessonLocation]] = mapped_column(
        Enum(LessonLocation, name="lesson_location"), nullable=True
    )
    notes: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    cancel_initiator: Mapped[Optional[CancelInitiator]] = mapped_column(
        Enum(CancelInitiator, name="cancel_initiator"), nullable=True
    )
    cancel_charge: Mapped[Optional[CancelCharge]] = mapped_column(
        Enum(CancelCharge, name="cancel_charge"), nullable=True
    )
    cancel_reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    notify_whatsapp: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, server_default="1")
    tymeslot_booking_id: Mapped[Optional[str]] = mapped_column(String, unique=True, nullable=True)
    zoom_link: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    payment_status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, name="payment_status"),
        default=PaymentStatus.unpaid, nullable=False, server_default="unpaid",
    )
    payment_method: Mapped[Optional[PaymentMethod]] = mapped_column(
        Enum(PaymentMethod, name="payment_method"), nullable=True
    )
    reminder_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    extra: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    student: Mapped["Student"] = relationship("Student", back_populates="lessons")
    schedule: Mapped[Optional["RecurringSchedule"]] = relationship("RecurringSchedule", back_populates="lessons")


class WhatsAppMessage(Base):
    __tablename__ = "whatsapp_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    student_id: Mapped[str] = mapped_column(
        String, ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[str] = mapped_column(
        String, ForeignKey("parents.id", ondelete="CASCADE"), nullable=False
    )
    direction: Mapped[MessageDirection] = mapped_column(
        Enum(MessageDirection, name="message_direction"), nullable=False
    )
    body: Mapped[str] = mapped_column(String, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    contact_phone: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    whatsapp_message_id: Mapped[Optional[str]] = mapped_column(String, unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    student: Mapped["Student"] = relationship("Student", back_populates="whatsapp_messages")
    parent: Mapped["Parent"] = relationship("Parent")


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class NotificationSettings(Base):
    __tablename__ = "notification_settings"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    reminder_minutes_before: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    booking_confirmation_template: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    reminder_template: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    post_trial_template: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
