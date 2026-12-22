"""서비스별 최근 30일 AI 비용: ai.cost_today 이력 > 서울 날짜별 최댓값 (값 없는 날은 0)"""
from datetime import datetime, timedelta, timezone

COST_TODAY_KEY = "ai.cost_today"
HISTORY_DAYS = 30
SEOUL = timezone(timedelta(hours=9))


def build_daily_cost_history(store, now: datetime) -> dict[str, list[dict]]:
    """프로젝트 id > [{date, usd}] 30칸 (오래된 날부터), 이력이 없는 프로젝트는 없음"""
    today = now.astimezone(SEOUL).date()
    days = [today - timedelta(days=offset) for offset in range(HISTORY_DAYS - 1, -1, -1)]
    since = datetime.combine(days[0], datetime.min.time(), tzinfo=SEOUL)
    peaks: dict[str, dict] = {}
    for project_id, observed_at, value in store.list_attention_history_values(COST_TODAY_KEY, since):
        day = observed_at.astimezone(SEOUL).date()
        by_day = peaks.setdefault(project_id, {})
        by_day[day] = max(value, by_day.get(day, 0.0))
    return {project_id: [{"date": day.isoformat(), "usd": by_day.get(day, 0.0)} for day in days]
            for project_id, by_day in peaks.items()}
