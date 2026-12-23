#!/usr/bin/env bash
# 원격 명령 또는 파일 업로드 1건: SSH 접속 실패 시에만 간격을 늘려 재시도, 원격 명령 실패는 바로 종료 (#229, #225)
# 사용: ssh_with_retry.sh "<원격 명령>"  |  ssh_with_retry.sh --upload <로컬 파일> <원격 경로>
# 필요 env 6개: SERVER_HOST, SERVER_USER, SERVER_SSH_PORT, SSH_RETRY_ATTEMPT_LIMIT, SSH_RETRY_DELAY_MILLISECONDS,
#              SSH_AUTH_METHOD(password 기본 | key, #238)
# 인증 env: password > SSHPASS(비밀번호) / key > SSH_PRIVATE_KEY(비밀 키 내용, 비밀번호 미사용)
set -u

auth_method="${SSH_AUTH_METHOD:-password}"

# 접속 방식별 앞부분: key > 600 임시 파일 + 공개 키 인증만 / password > sshpass
password_wrapper=()
ssh_auth_arguments=()
if [ "$auth_method" = "key" ]; then
  private_key_file="$(mktemp)"
  # 임시 키 파일 삭제 (성공·실패 공통)
  trap 'rm -f "$private_key_file"' EXIT
  chmod 600 "$private_key_file"
  printf '%s\n' "$SSH_PRIVATE_KEY" > "$private_key_file"
  ssh_auth_arguments=(-i "$private_key_file" -o IdentitiesOnly=yes -o PreferredAuthentications=publickey
    -o PasswordAuthentication=no -o BatchMode=yes)
else
  password_wrapper=(sshpass -e)
fi
echo "[ssh retry] auth method : ${auth_method}"

# 러너는 매번 새 VM > 호스트 키 저장 없이 접속
ssh_common_arguments=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
  -o ConnectTimeout=20 -o ServerAliveInterval=30)

if [ "$1" = "--upload" ]; then
  # 다시 보내면 같은 경로를 처음부터 덮어씀 > 반쪽 파일이 남지 않음
  transfer_command=(scp -P "$SERVER_SSH_PORT" "$2" "$SERVER_USER@$SERVER_HOST:$3")
else
  transfer_command=(ssh -p "$SERVER_SSH_PORT" "$SERVER_USER@$SERVER_HOST" "$1")
fi

# ssh 자체 오류 종료 코드, scp 는 접속이 끊겨도 1 이 올 수 있어 오류 문구도 확인
readonly SSH_CONNECTION_FAILURE_EXIT_CODE=255
readonly CONNECTION_ERROR_PATTERN='kex_exchange_identification|Exceeded MaxStartups|Connection (reset|closed|refused|timed out)|lost connection'
base_delay_seconds=$((SSH_RETRY_DELAY_MILLISECONDS / 1000))
error_log_file="$(mktemp)"

for attempt_number in $(seq 1 "$SSH_RETRY_ATTEMPT_LIMIT"); do
  ${password_wrapper[@]+"${password_wrapper[@]}"} "${transfer_command[0]}" ${ssh_auth_arguments[@]+"${ssh_auth_arguments[@]}"} "${ssh_common_arguments[@]}" \
    "${transfer_command[@]:1}" 2> "$error_log_file"
  exit_code=$?
  cat "$error_log_file" >&2

  is_connection_failure=false
  if [ "$exit_code" -eq "$SSH_CONNECTION_FAILURE_EXIT_CODE" ]; then
    is_connection_failure=true
  elif [ "$exit_code" -ne 0 ] && [ "${transfer_command[0]}" = "scp" ] && grep -qE "$CONNECTION_ERROR_PATTERN" "$error_log_file"; then
    is_connection_failure=true
  fi

  # 접속 성공 (원격 작업 성공·실패 공통) > 그 결과로 종료
  if [ "$is_connection_failure" = false ]; then
    exit "$exit_code"
  fi

  echo "[ssh retry] connection failed : attempt ${attempt_number}/${SSH_RETRY_ATTEMPT_LIMIT}"
  if [ "$attempt_number" -lt "$SSH_RETRY_ATTEMPT_LIMIT" ]; then
    # 간격 증가 (15초, 30초, 45초 …) + 무작위 0~9초
    sleep $((base_delay_seconds * attempt_number + RANDOM % 10))
  fi
done

echo "::error title=SSH connection failed::${SSH_RETRY_ATTEMPT_LIMIT} attempts failed"
exit "$SSH_CONNECTION_FAILURE_EXIT_CODE"
