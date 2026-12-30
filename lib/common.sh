#!/usr/bin/env bash
set -Eeuo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_DIR="${STATE_DIR:-$PROJECT_ROOT/.deploy}"
STATE_FILE="${STATE_FILE:-$STATE_DIR/state.env}"
PROJECT_NAME="${PROJECT_NAME:-manga-translator}"

log()  { printf '\n[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
warn() { printf '\nWARNING: %s\n' "$*" >&2; }
die()  { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "缺少指令：$1。請先執行 00_install_tools.sh。"
}

load_state() {
  if [[ -f "$STATE_FILE" ]]; then
    # state.env is generated only by save_state and contains shell-escaped values.
    # shellcheck disable=SC1090
    source "$STATE_FILE"
  fi
  PROJECT_NAME="${PROJECT_NAME:-manga-translator}"
  AWS_REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-}}"
}

save_state() {
  local key="$1" value="${2-}"
  [[ "$key" =~ ^[A-Z][A-Z0-9_]*$ ]] || die "不合法的狀態鍵：$key"
  mkdir -p "$STATE_DIR"
  touch "$STATE_FILE"
  local tmp
  tmp="$(mktemp "$STATE_DIR/state.XXXXXX")"
  grep -v "^${key}=" "$STATE_FILE" > "$tmp" || true
  printf '%s=%q\n' "$key" "$value" >> "$tmp"
  mv "$tmp" "$STATE_FILE"
  export "$key=$value"
}

aws_cli() {
  aws --no-cli-pager --region "$AWS_REGION" "$@"
}

aws_error_hint() {
  local operation="$1" output="$2"
  if grep -Eqi 'AccessDenied|UnauthorizedOperation|not authorized|iam:PassRole' <<<"$output"; then
    die "$operation 被 AWS Academy 權限拒絕。請確認課程允許此服務及必要動作；若訊息包含 iam:PassRole，請教師開放將既有 LabRole 傳給 Lambda 的權限。原始訊息：$output"
  fi
  die "$operation 失敗：$output"
}

run_aws_checked() {
  local operation="$1"; shift
  local output
  if ! output="$(aws_cli "$@" 2>&1)"; then
    aws_error_hint "$operation" "$output"
  fi
  printf '%s' "$output"
}

validate_project_name() {
  [[ "$PROJECT_NAME" =~ ^[a-zA-Z][a-zA-Z0-9-]{2,30}$ ]] || \
    die "PROJECT_NAME 必須以英文字母開頭，只含英數與連字號，長度 3-31。"
}

ensure_base_context() {
  require_cmd aws
  require_cmd jq
  load_state
  validate_project_name
  [[ -n "${AWS_REGION:-}" ]] || die "尚未設定 AWS_REGION，請先執行 01_check_environment.sh。"
}

tag_args() {
  printf 'Key=Project,Value=%s Key=ManagedBy,Value=deployment-scripts' "$PROJECT_NAME"
}

