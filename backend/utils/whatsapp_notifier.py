import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

import httpx

from backend.config import settings

logger = logging.getLogger(__name__)

_TEMPLATES_PATH = Path("config/whatsapp_templates.json")

_LOCATION_LABELS = {
    "student_place": "אצל התלמיד",
    "my_place": "אצלי",
    "online": "אונליין",
}


def _load_templates() -> dict:
    try:
        return json.loads(_TEMPLATES_PATH.read_text(encoding="utf-8"))
    except Exception:
        logger.warning("Could not load whatsapp_templates.json from %s", _TEMPLATES_PATH)
        return {}


def _render(template: str, **kwargs) -> str:
    for k, v in kwargs.items():
        template = template.replace(f"{{{k}}}", str(v or ""))
    return template


def render_reminder(
    parent_name: str,
    student_name: str,
    scheduled_at: datetime,
    location: Optional[str],
) -> str:
    templates = _load_templates()
    tpl = templates.get("lesson_reminder", "תזכורת: שיעור של {student_name} מחר ב-{time}")
    return _render(
        tpl,
        parent_name=parent_name,
        student_name=student_name,
        time=scheduled_at.strftime("%H:%M"),
        location=_LOCATION_LABELS.get(location or "", "לא צוין"),
    )


async def send_lesson_confirmation(
    parent_phone: str,
    parent_name: str,
    student_name: str,
    scheduled_at: datetime,
    location: Optional[str],
) -> None:
    if not settings.n8n_webhook_url_send_whatsapp:
        logger.debug("n8n_webhook_url_send_whatsapp not configured; skipping confirmation")
        return

    templates = _load_templates()
    tpl = templates.get("lesson_confirmation", "")
    if not tpl:
        logger.warning("lesson_confirmation template missing in whatsapp_templates.json")
        return

    text = _render(
        tpl,
        parent_name=parent_name,
        student_name=student_name,
        date=scheduled_at.strftime("%d/%m/%Y"),
        time=scheduled_at.strftime("%H:%M"),
        location=_LOCATION_LABELS.get(location or "", "לא צוין"),
    )

    payload = {"phone": parent_phone, "message": text}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(settings.n8n_webhook_url_send_whatsapp, json=payload)
            resp.raise_for_status()
    except Exception:
        logger.warning("Failed to trigger n8n lesson confirmation webhook", exc_info=True)
