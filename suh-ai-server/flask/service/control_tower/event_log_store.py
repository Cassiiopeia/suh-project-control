"""이벤트 기록(event_log): 중복 억제 > 내용 저장, 같은 문제 묶음 조회, 해결 표시"""
from datetime import datetime, timedelta

from service.control_tower.utc_text import from_utc_text as _from_text, to_utc_text as _to_text

# 같은 dedupe_key 재접수를 1건으로 묶는 시간
EVENT_DEDUPE_WINDOW = timedelta(minutes=10)

# 묶음을 만들 때 읽는 최근 행 수
EVENT_GROUP_SCAN_LIMIT = 500


class EventLogStoreMixin:
    def record_event(self, project_id: str, kind: str, dedupe_key: str | None, created_at: datetime,
                     severity: str | None = None, title: str | None = None, body: str | None = None,
                     link_url: str | None = None) -> bool:
        """같은 (프로젝트, 키)가 억제 시간 내 있으면 횟수만 늘리고 False, 키 없으면 항상 True"""
        with self._write_transaction() as connection:
            if dedupe_key:
                duplicate = connection.execute(
                    "SELECT id FROM event_log WHERE project_id = ? AND dedupe_key = ? AND created_at > ? LIMIT 1",
                    (project_id, dedupe_key, _to_text(created_at - EVENT_DEDUPE_WINDOW))).fetchone()
                if duplicate is not None:
                    connection.execute(
                        "UPDATE event_log SET repeat_count = repeat_count + 1, last_seen_at = ?, "
                        "resolved_at = NULL WHERE id = ?", (_to_text(created_at), duplicate["id"]))
                    return False
            connection.execute(
                "INSERT INTO event_log (project_id, kind, dedupe_key, created_at, severity, title, body, "
                "link_url, last_seen_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (project_id, kind, dedupe_key or None, _to_text(created_at), severity, title, body, link_url,
                 _to_text(created_at)))
            return True

    def recent_events(self, limit: int) -> list[dict]:
        """최신순 묶음: (프로젝트, 종류, 제목)이 같으면 1줄, 제목 없는 옛 행은 각각 1줄 (dedupe_key 제외)"""
        rows = self._connection().execute(
            "SELECT * FROM event_log ORDER BY created_at DESC, id DESC LIMIT ?",
            (EVENT_GROUP_SCAN_LIMIT,)).fetchall()
        groups: dict[tuple, dict] = {}
        for row in rows:
            key = (row["project_id"], row["kind"], row["title"] if row["title"] is not None else row["id"])
            group = groups.get(key)
            if group is None:
                # 가장 최근 행이 대표 (내용·원본 위치·심각도)
                groups[key] = {
                    "id": row["id"], "project_id": row["project_id"], "kind": row["kind"],
                    "created_at": _from_text(row["last_seen_at"] or row["created_at"]),
                    "severity": row["severity"], "title": row["title"], "body": row["body"],
                    "link_url": row["link_url"], "repeat_count": row["repeat_count"],
                    "is_resolved": row["resolved_at"] is not None}
            else:
                group["repeat_count"] += row["repeat_count"]
                group["is_resolved"] = group["is_resolved"] and row["resolved_at"] is not None
        return sorted(groups.values(), key=lambda group: group["created_at"], reverse=True)[:limit]

    def set_event_group_resolved(self, event_id: int, resolved_at: datetime | None) -> int:
        """대표 행과 같은 묶음 전체의 해결 시각 변경 (None = 다시 열기), 바뀐 행 수"""
        with self._write_transaction() as connection:
            row = connection.execute("SELECT project_id, kind, title FROM event_log WHERE id = ?",
                                     (event_id,)).fetchone()
            if row is None:
                return 0
            value = _to_text(resolved_at) if resolved_at is not None else None
            if row["title"] is None:
                cursor = connection.execute("UPDATE event_log SET resolved_at = ? WHERE id = ?", (value, event_id))
            else:
                cursor = connection.execute(
                    "UPDATE event_log SET resolved_at = ? WHERE project_id = ? AND kind = ? AND title = ?",
                    (value, row["project_id"], row["kind"], row["title"]))
            return cursor.rowcount
