"""
팀 브레인 만들기 백그라운드 작업 (#234): 시작, 단계 조회, 결과 확인. 작업 1개만 메모리에 보관 (동시 만들기 409)
새 쓰기 계정 비번: 확인하거나 1시간 뒤 삭제, 로그·파일에 남기지 않음. 서버 재시작 시 작업 기록 소멸
"""
import logging
import threading
import time
import uuid

from service.gbrain_server_service import GbrainServerError
from service.gbrain_team_errors import find_next_step

logger = logging.getLogger(__name__)

# 화면에 보여 줄 만들기 단계 순서 (gbrain_team_brain_service 의 run.step 값)
CREATE_STEP_ORDER = ('database', 'writer_role', 'grants', 'prepare', 'register', 'admin_token', 'config', 'service', 'nginx')
# 끝난 작업의 쓰기 계정 비번 보관 시간 (1시간)
SECRET_RETENTION_SECONDS = 3600


class GbrainTeamCreateJobs:
    def __init__(self, clock=time.time, start_thread=None):
        self._clock = clock
        self._start_thread = start_thread or self._start_daemon_thread
        self._lock = threading.Lock()
        self._job = None

    def start(self, project, create, on_finished) -> dict:
        """
        create(on_progress) 를 뒤에서 실행 > 시작 직후 작업 상태 반환
        409: 진행 중인 작업, 또는 확인 안 한 비번이 남은 작업 (덮어쓰면 다시 받을 수 없음)
        on_finished(job) : 끝난 뒤 1회 (감사 기록)
        """
        with self._lock:
            self._refuse_if_busy()
            job = {'id': uuid.uuid4().hex, 'project': project, 'state': 'running', 'current_step': 'validate',
                   'steps': {}, 'started_at': self._clock(), 'finished_at': None, 'result': None, 'error': None}
            self._job = job
        self._start_thread(lambda: self._run(job, create, on_finished))
        return self.read()

    def read(self):
        """지금 작업 (없으면 None). 보관 시간이 지난 비번은 지움"""
        with self._lock:
            job = self._job
            if job is None:
                return None
            self._drop_expired_secret(job)
            elapsed_seconds = int((job['finished_at'] or self._clock()) - job['started_at'])
            return {**job, 'steps': dict(job['steps']), 'elapsed_seconds': elapsed_seconds,
                    'step_order': list(CREATE_STEP_ORDER)}

    def acknowledge(self, job_id) -> bool:
        """결과 확인: 끝난 작업을 지움 (비번 포함). 진행 중이거나 다른 작업이면 False"""
        with self._lock:
            if not self._job or self._job['id'] != job_id or self._job['state'] == 'running':
                return False
            self._job = None
            return True

    def _run(self, job, create, on_finished) -> None:
        def on_progress(step, steps):
            with self._lock:
                job['current_step'], job['steps'] = step, dict(steps)

        state, result, error_body = 'succeeded', None, None
        try:
            result = create(on_progress)
        except GbrainServerError as error:
            state = 'failed'
            error_body = {'error': str(error), 'code': error.code, 'next_step': find_next_step(error.code),
                          **(error.details or {})}
        except Exception as error:
            logger.error(f'[gbrain team] create job failed : {type(error).__name__}')
            state = 'failed'
            error_body = {'error': f'예상하지 못한 오류가 났어요 ({type(error).__name__})', 'code': 'team_create_unexpected'}
        with self._lock:
            job.update(state=state, result=result, error=error_body, finished_at=self._clock())
            if result:
                job['steps'] = dict(result['steps'])
        on_finished(job)

    def _refuse_if_busy(self) -> None:
        """새 작업을 받을 수 없으면 409 (lock 안에서 호출)"""
        job = self._job
        if job is None:
            return
        if job['state'] == 'running':
            raise GbrainServerError(f'{job["project"]} 팀 브레인을 만드는 중이에요. 끝난 뒤 다시 눌러 주세요',
                                    'team_create_running', 409)
        self._drop_expired_secret(job)
        if any('writer_secret' in body for body in (job['result'], job['error']) if body):
            raise GbrainServerError(f'{job["project"]} 팀 브레인의 새 비밀번호를 아직 확인하지 않았어요. 먼저 결과를 확인해 주세요',
                                    'team_create_unconfirmed', 409)

    def _drop_expired_secret(self, job) -> None:
        if job['finished_at'] is not None and self._clock() - job['finished_at'] > SECRET_RETENTION_SECONDS:
            for body in (job['result'], job['error']):
                if body:
                    body.pop('writer_secret', None)

    @staticmethod
    def _start_daemon_thread(target) -> None:
        threading.Thread(target=target, daemon=True, name='gbrain-team-create').start()


gbrain_team_create_jobs = GbrainTeamCreateJobs()
