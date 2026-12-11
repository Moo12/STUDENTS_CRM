from typing import Any, List, Optional
from pydantic import BaseModel


class TymeslotCustomFieldAnswer(BaseModel):
    type: Optional[str] = None
    value: Optional[str] = None
    label: Optional[str] = None


class TymeslotAttendee(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    timezone: Optional[str] = None
    custom_field_answers: Optional[List[TymeslotCustomFieldAnswer]] = None

    def resolved_phone(self) -> Optional[str]:
        if self.phone:
            return self.phone
        for ans in (self.custom_field_answers or []):
            if ans.type == "phone" and ans.value:
                return ans.value
        return None


class TymeslotMeetingType(BaseModel):
    id: Optional[Any] = None
    name: Optional[str] = None
    slug: Optional[str] = None


class TymeslotBooking(BaseModel):
    id: Optional[str] = None
    uid: Optional[str] = None
    meeting_type: Optional[TymeslotMeetingType] = None
    attendee: Optional[TymeslotAttendee] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    duration: Optional[int] = None
    location: Optional[Any] = None
    video_call_url: Optional[str] = None
    zoom_join_url: Optional[str] = None
    is_part_of_series: Optional[bool] = None
    series_id: Optional[str] = None
    answers: Optional[Any] = None


class TymeslotWebhookPayload(BaseModel):
    event: str
    booking: Optional[TymeslotBooking] = None
    data: Optional[dict] = None
