import json
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.lead import AppSetting

KBN_VIS_KEY = "kbn_vis"
KBN_VIS_DEFAULT = ["new", "contacted", "trial_lesson", "after_trial_lesson", "active", "inactive", "rejected"]


async def get_kbn_vis(db: AsyncSession) -> list[str]:
    result = await db.execute(select(AppSetting).where(AppSetting.key == KBN_VIS_KEY))
    setting = result.scalar_one_or_none()
    if setting:
        return json.loads(setting.value)
    return KBN_VIS_DEFAULT


async def set_kbn_vis(db: AsyncSession, vis: list[str]) -> None:
    async with db.begin():
        result = await db.execute(select(AppSetting).where(AppSetting.key == KBN_VIS_KEY))
        setting = result.scalar_one_or_none()
        value = json.dumps(vis)
        if setting:
            setting.value = value
        else:
            db.add(AppSetting(key=KBN_VIS_KEY, value=value))
