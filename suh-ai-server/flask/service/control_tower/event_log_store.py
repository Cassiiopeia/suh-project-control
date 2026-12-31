"""이벤트 기록(event_log): 중복 억제 > 내용 저장, 같은 문제 묶음 조회, 해결 표시"""
import re
from datetime import datetime, timedelta, timezone

from service.control_tower.utc_text import from_utc_text as _from_text, to_utc_text as _to_text

# 같은 dedupe_key 재접수를 1건으로 묶는 시간
EVENT_DEDUPE_WINDOW = timedelta(minutes=10)

# 묶음을 만들 때 읽는 최근 행 수
EVENT_GROUP_SCAN_LIMIT = 500

# (회복 제목 문구, 그 회복이 해결하는 문제 제목 문구), 모든 서비스 공통
RECOVERY_TITLE_PAIRS = (("운영 회복", "운영 이상"), ("DB 연결 회복", "DB 연결 실패"), ("연동 복구", "연동 끊김"))
RECOVERED_COUNT_PATTERN = re.compile(r"회복 (\d+)건")

# 자동 해결: 회복을 보내지 않는 서비스의 발생형 알림 (문제가 이어지면 보내는 쪽이 30~60분마다 다시 보냄)
# 상태형(비용 상한·예산)과 사람이 처리할 일(해지 실패·배포 실패)은 넣지 않음, secbrief 는 직접 회복을 보냄
# 조용함이 회복을 뜻하지 않는 것도 제외: elum 상태 점검, passQL AI 실패율 (호출이 뜸하면 다시 보내지 않음)
AUTO_RESOLVE_PROJECT_IDS = ("elum", "passql", "romrom")
AUTO_RESOLVE_TITLE_PHRASES = ("5xx 급증", "로그인 실패 급증", "서버 오류", "AI 제공자 연속 실패")
# 마지막 발생 뒤 조용한 시간 (보내는 쪽 재알림 간격 최대 60분보다 길게)
AUTO_RESOLVE_QUIET_PERIOD = timedelta(minutes=90)


def is_quiet_enough_to_resolve(project_id: str, title: str | None, last_seen_at: datetime, now: datetime) -> bool:
    """발생형 알림이 조용한 시간을 넘겼는지"""
    return (project_id in AUTO_RESOLVE_PROJECT_IDS and title is not None
            and any(phrase in title for phrase in AUTO_RESOLVE_TITLE_PHRASES)
            and now - last_seen_at >= AUTO_RESOLVE_QUIET_PERIOD)


def recovered_problem_phrase(title: str | None) -> str | None:
    """회복 이벤트면 해결 대상 문구, 아니면 None ("운영 이상 N건 · 회복 M건" 은 문제 이벤트)"""
    for recovery_phrase, problem_phrase in RECOVERY_TITLE_PAIRS:
        if title and recovery_phrase in title and problem_phrase not in title:
            return problem_phrase
    return None


def recovery_progress_text(title: str, open_count: int | None) -> str | None:
    """일부 회복 안내: "3건 중 1건 회복, 2건 남음", 남은 건수가 0이거나 없으면 None"""
    if not open_count:
        return None
    matched = RECOVERED_COUNT_PATTERN.search(title)
    if matched is None:
        return f"{open_count}건 남음"
    recovered_count = int(matched.group(1))
    return f"{recovered_count + open_count}건 중 {recovered_count}건 회복, {open_count}건 남음"


def _annotate_partial_recoveries(groups: list[dict]) -> None:
    """서비스별 가장 최근 회복이 일부 회복이면, 앞선 미해결 문제에도 같은 안내를 붙임 (groups 는 최신순)"""
    latest_by_target: dict[tuple, str | None] = {}
    for group in groups:
        problem_phrase = recovered_problem_phrase(group["title"])
        if problem_phrase is not None:
            latest_by_target.setdefault((group["project_id"], problem_phrase), group["progress_text"])
            continue
        if group["is_resolved"] or group["title"] is None:
            continue
        for (project_id, phrase), progress_text in latest_by_target.items():
            if project_id == group["project_id"] and phrase in group["title"]:
                group["progress_text"] = progress_text


class EventLogStoreMixin:
    def record_event(self, project_id: str, kind: str, dedupe_key: str | None, created_at: datetime,
                     severity: str | None = None, title: str | None = None, body: str | None = None,
                     link_url: str | None = None, open_count: int | None = None) -> bool:
        """같은 (프로젝트, 키)가 억제 시간 내 있으면 횟수만 늘리고 False, 키 없으면 항상 True"""
        with self._write_transaction() as connection:
            # 회복 접수: 남은 이상이 0건일 때만 같은 서비스·종류의 앞선 문제를 해결 처리 (건수 없으면 유지)
            problem_phrase = recovered_problem_phrase(title)
            if problem_phrase is not None and open_count == 0:
                connection.execute(
                    "UPDATE event_log SET resolved_at = ? WHERE project_id = ? AND kind = ? "
                    "AND resolved_at IS NULL AND instr(title, ?) > 0 AND created_at <= ?",
                    (_to_text(created_at), project_id, kind, problem_phrase, _to_text(created_at)))
            if dedupe_key:
                duplicate = connection.execute(
                    "SELECT id FROM event_log WHERE project_id = ? AND dedupe_key = ? AND created_at > ? LIMIT 1",
                    (project_id, dedupe_key, _to_text(created_at - EVENT_DEDUPE_WINDOW))).fetchone()
                if duplicate is not None:
                    connection.execute(
                        "UPDATE event_log SET repeat_count = repeat_count + 1, last_seen_at = ?, "
                        "resolved_at = NULL, open_count = ? WHERE id = ?",
                        (_to_text(created_at), open_count, duplicate["id"]))
                    return False
            connection.execute(
                "INSERT INTO event_log (project_id, kind, dedupe_key, created_at, severity, title, body, "
                "link_url, last_seen_at, open_count) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (project_id, kind, dedupe_key or None, _to_text(created_at), severity, title, body, link_url,
                 _to_text(created_at), open_count))
            return True

    def recent_events(self, limit: int, now: datetime | None = None) -> list[dict]:
        """최신순 묶음: (프로젝트, 종류, 제목)이 같으면 1줄, 제목 없는 옛 행은 각각 1줄 (dedupe_key 제외)"""
        rows = self._connection().execute(
            "SELECT * FROM event_log ORDER BY created_at DESC, id DESC LIMIT ?",
            (EVENT_GROUP_SCAN_LIMIT,)).fetchall()
        groups: dict[tuple, dict] = {}
        for row in rows:
            key = (row["project_id"], row["kind"], row["title"] if row["title"] is not None else row["id"])
            is_recovery = recovered_problem_phrase(row["title"]) is not None
            group = groups.get(key)
            if group is None:
                # 가장 최근 행이 대표 (내용·원본 위치·심각도)
                groups[key] = {
                    "id": row["id"], "project_id": row["project_id"], "kind": row["kind"],
                    "created_at": _from_text(row["last_seen_at"] or row["created_at"]),
                    "severity": row["severity"], "title": row["title"], "body": row["body"],
                    "link_url": row["link_url"], "repeat_count": row["repeat_count"],
                    "is_recovery": is_recovery,
                    "progress_text": recovery_progress_text(row["title"], row["open_count"]) if is_recovery else None,
                    # 다시 열기(사람이 누름) 시각: 조용해서 자동 해결된 것과 구분 (#362)
                    "reopened_at": _from_text(row["reopened_at"]) if row["reopened_at"] else None,
                    # 회복 이벤트는 미해결로 세지 않음
                    "is_resolved": is_recovery or row["resolved_at"] is not None}
            else:
                group["repeat_count"] += row["repeat_count"]
                group["is_resolved"] = group["is_resolved"] and (is_recovery or row["resolved_at"] is not None)
        ordered_groups = sorted(groups.values(), key=lambda group: group["created_at"], reverse=True)
        # 읽는 시점 판정 (저장값은 그대로, 다시 발생하면 미해결로 돌아옴)
        read_at = now or datetime.now(timezone.utc)
        for group in ordered_groups:
            # 다시 연 뒤로 새 발생(last_seen_at 갱신)이 없으면, 조용한 시간만으로는 다시 자동 해결시키지 않음 (#362)
            is_reopened_without_new_occurrence = (
                group["reopened_at"] is not None and group["reopened_at"] >= group["created_at"])
            group["is_auto_resolved"] = (not group["is_resolved"] and not is_reopened_without_new_occurrence
                                         and is_quiet_enough_to_resolve(
                                             group["project_id"], group["title"], group["created_at"], read_at))
            group["is_resolved"] = group["is_resolved"] or group["is_auto_resolved"]
            group.pop("reopened_at", None)  # 내부 판정용, 응답에는 내보내지 않음
        _annotate_partial_recoveries(ordered_groups)
        return ordered_groups[:limit]

    def set_event_group_resolved(self, event_id: int, resolved_at: datetime | None,
                                 now: datetime | None = None) -> int:
        """대표 행과 같은 묶음 전체의 해결 시각 변경 (None = 다시 열기), 바뀐 행 수
        다시 열기는 reopened_at 도 함께 남겨, 조용해서 자동 해결되는 것과 구분한다 (#362, 새 발생 전까지 자동 해결로 안 돌아감).
        해결로 표시하면 reopened_at 은 지운다"""
        with self._write_transaction() as connection:
            row = connection.execute("SELECT project_id, kind, title FROM event_log WHERE id = ?",
                                     (event_id,)).fetchone()
            if row is None:
                return 0
            resolved_value = _to_text(resolved_at) if resolved_at is not None else None
            reopened_value = _to_text(now or datetime.now(timezone.utc)) if resolved_at is None else None
            if row["title"] is None:
                cursor = connection.execute(
                    "UPDATE event_log SET resolved_at = ?, reopened_at = ? WHERE id = ?",
                    (resolved_value, reopened_value, event_id))
            else:
                cursor = connection.execute(
                    "UPDATE event_log SET resolved_at = ?, reopened_at = ? WHERE project_id = ? AND kind = ? "
                    "AND title = ?",
                    (resolved_value, reopened_value, row["project_id"], row["kind"], row["title"]))
            return cursor.rowcount
