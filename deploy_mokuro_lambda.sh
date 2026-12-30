#!/usr/bin/env bash
set -Eeuo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/common.sh"
ensure_base_context
for tool in docker python3; do require_cmd "$tool"; done
for key in ACCOUNT_ID IMAGE_BUCKET TABLE_NAME EXECUTION_ROLE_ARN; do
  [[ -n "${!key:-}" ]] || die "缺少 $key，請先完成 01 至 04。"
done
[[ $# == 1 && -f "$1" ]] || die "用法：bash deploy_mokuro_lambda.sh /實際路徑/Test_01.jpg"
sample="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
[[ "$(basename "$sample")" == Test_01.jpg ]] || die "請提供實際的 Test_01.jpg。"
(( $(wc -c < "$sample") <= 4000000 )) || die "Lambda 單頁測試需要 4 MB 以下的原圖。"
docker info --format '{{.OSType}}' | grep -qx linux || die "請啟動 Docker 的 Linux 容器引擎。"

scratch="$(mktemp -d)"
trap 'rm -f -- "$scratch/local.json" "$scratch/input.json" "$scratch/live.json"; rmdir -- "$scratch"' EXIT
local_image="${PROJECT_NAME}-mokuro:local"
mount_source="$sample"
docker_context="$PROJECT_ROOT/mokuro_lambda"
if command -v cygpath >/dev/null; then
  mount_source="$(cygpath -am "$sample")"
  docker_context="$(cygpath -am "$docker_context")"
  export MSYS_NO_PATHCONV=1
fi

log "建置 Mokuro Linux/amd64 容器"
docker buildx build --platform linux/amd64 --provenance=false --load -t "$local_image" "$docker_context"
log "在無網路的容器內測試 Test_01.jpg"
docker run --rm --network none --memory 4g --cpus 2 --user 10001:10001 \
  --mount "type=bind,source=$mount_source,target=/sample.jpg,readonly" \
  --entrypoint /var/lang/bin/python "$local_image" -m worker /sample.jpg >"$scratch/local.json"
jq -e '.ok and (.panelCount > 0)' "$scratch/local.json" >/dev/null || die "本機單頁測試未辨識出日文。"
jq '{panelCount, seconds}' "$scratch/local.json"

repository="${PROJECT_NAME,,}-mokuro"
worker_name="${PROJECT_NAME}-mokuro"
log "驗證 AWS 帳號與 ECR 存取"
current_account="$(run_aws_checked 'STS GetCallerIdentity' sts get-caller-identity --query Account --output text)"
[[ "$current_account" == "$ACCOUNT_ID" ]] || die "目前 AWS 帳號與既有部署狀態不符。"
if ! repo="$(aws_cli ecr describe-repositories --repository-names "$repository" --output json 2>&1)"; then
  if [[ "$repo" != *RepositoryNotFoundException* ]]; then
    aws_error_hint 'ecr:DescribeRepositories' "$repo"
  fi
  repo="$(run_aws_checked 'ecr:CreateRepository' ecr create-repository --repository-name "$repository" --output json)"
fi
repo_uri="$(jq -er '(.repositories[0] // .repository).repositoryUri' <<<"$repo")"
registry="${repo_uri%%/*}"
image_id="$(docker image inspect "$local_image" --format '{{.Id}}')"
tag="${image_id#sha256:}"
run_aws_checked 'ecr:GetAuthorizationToken' ecr get-login-password | \
  docker login --username AWS --password-stdin "$registry" >/dev/null
log "上傳通過單頁測試的容器"
docker tag "$local_image" "$repo_uri:$tag"
if ! pushed="$(docker push "$repo_uri:$tag" 2>&1)"; then
  aws_error_hint 'ECR 推送（ecr:BatchCheckLayerAvailability、ecr:InitiateLayerUpload、ecr:UploadLayerPart、ecr:CompleteLayerUpload、ecr:PutImage）' "$pushed"
fi
digest="$(run_aws_checked 'ecr:DescribeImages' ecr describe-images --repository-name "$repository" \
  --image-ids "imageTag=$tag" --query 'imageDetails[0].imageDigest' --output text)"
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || die "找不到已上傳映像的 ECR 摘要。"
image_uri="$repo_uri@$digest"
environment="$(jq -cn --arg bucket "$IMAGE_BUCKET" --arg table "$TABLE_NAME" '{Variables:{IMAGE_BUCKET:$bucket,TABLE_NAME:$table}}')"

log "部署獨立的 Mokuro Lambda"
if settings="$(aws_cli lambda get-function-configuration --function-name "$worker_name" --output json 2>&1)"; then
  [[ "$(jq -r '.PackageType' <<<"$settings")" == Image ]] || die "同名 Lambda 不是容器型。"
  run_aws_checked 'lambda:UpdateFunctionCode' lambda update-function-code --function-name "$worker_name" --image-uri "$image_uri" >/dev/null
  run_aws_checked '等待 Mokuro 程式碼更新（lambda:GetFunction）' lambda wait function-updated-v2 --function-name "$worker_name" >/dev/null
  run_aws_checked 'lambda:UpdateFunctionConfiguration / iam:PassRole' lambda update-function-configuration \
    --function-name "$worker_name" --role "$EXECUTION_ROLE_ARN" --memory-size 4096 --timeout 300 --environment "$environment" >/dev/null
  run_aws_checked '等待 Mokuro 設定更新（lambda:GetFunction）' lambda wait function-updated-v2 --function-name "$worker_name" >/dev/null
else
  if [[ "$settings" != *ResourceNotFoundException* ]]; then
    aws_error_hint 'lambda:GetFunctionConfiguration' "$settings"
  fi
  run_aws_checked 'lambda:CreateFunction / iam:PassRole / ECR 映像存取' lambda create-function \
    --function-name "$worker_name" --package-type Image --code "ImageUri=$image_uri" \
    --architectures x86_64 --role "$EXECUTION_ROLE_ARN" --memory-size 4096 --timeout 300 --environment "$environment" >/dev/null
  run_aws_checked '等待 Mokuro 啟用（lambda:GetFunction）' lambda wait function-active-v2 --function-name "$worker_name" >/dev/null
fi
published="$(run_aws_checked 'lambda:PublishVersion' lambda publish-version --function-name "$worker_name" --output json)"
worker_arn="$(jq -er '.FunctionArn | select(test(":[0-9]+$"))' <<<"$published")"

invoke_test() {
  local output
  output="$(run_aws_checked 'lambda:InvokeFunction（Mokuro 測試）' lambda invoke \
    --function-name "$worker_arn" --cli-read-timeout 330 --cli-binary-format raw-in-base64-out \
    --payload "fileb://$scratch/input.json" --output json "$scratch/live.json")"
  if ! jq -e '.StatusCode == 200 and (.FunctionError | not)' <<<"$output" >/dev/null \
     || ! jq -e '.ok == true' "$scratch/live.json" >/dev/null; then
    die "Mokuro 測試失敗：$(jq -r '.message // .errorMessage // "請查看 OCR Lambda 日誌"' "$scratch/live.json")"
  fi
}

log "驗證 Mokuro Lambda 對既有 DynamoDB 的讀取權限"
printf '%s' '{"operation":"ready"}' >"$scratch/input.json"
invoke_test
log "在 AWS Lambda 測試同一張 Test_01.jpg"
python3 -c 'import base64,json,pathlib,sys; print(json.dumps({"operation":"sample","image":base64.b64encode(pathlib.Path(sys.argv[1]).read_bytes()).decode()}))' "$sample" >"$scratch/input.json"
invoke_test
jq -e '.panelCount > 0' "$scratch/live.json" >/dev/null || die "AWS 單頁測試未找到文字框。"
jq '{panelCount, seconds}' "$scratch/live.json"
save_state MOKURO_WORKER_ARN "$worker_arn"
log "單頁測試通過。正在把已驗證的 Mokuro 版本接入工作台"
for step in 06_deploy_lambda.sh 09_deploy_frontend.sh 13_verify_deployment.sh; do
  printf '\n========== %s ==========\n' "$step"
  bash "$PROJECT_ROOT/$step"
done
