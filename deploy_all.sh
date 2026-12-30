#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

steps=(
  00_install_tools.sh 01_check_environment.sh 02_create_storage.sh 03_create_database.sh
  04_create_auth.sh 06_deploy_lambda.sh 07_create_api.sh
  09_deploy_frontend.sh 10_configure_access.sh
  11_configure_monitoring.sh 13_verify_deployment.sh
)
for script in "${steps[@]}"; do
  printf '\n========== %s ==========\n' "$script"
  bash "$ROOT/$script"
done

# shellcheck disable=SC1091
source "$ROOT/lib/common.sh"
load_state
printf '\n部署完成。\n網站：%s\nAPI：%s\n狀態檔：%s\n' "$WEBSITE_URL" "$API_ENDPOINT" "$STATE_FILE"
printf '展示帳號請另行執行：./12_manage_demo_user.sh\n'

