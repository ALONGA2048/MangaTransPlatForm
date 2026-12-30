#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
export AWS_PAGER="" AWS_CLI_AUTO_PROMPT=off
region=us-east-1
worker=i-0ae3096a2af7f2151
step='Checking account and current deployment'
trap 'printf "STOP: %s (line %s). See the error above.\n" "$step" "$LINENO" >&2' ERR
account=$(aws sts get-caller-identity --query Account --output text)
[[ $account == 326737734245 ]] || { echo 'STOP: wrong AWS account.' >&2; exit 1; }
state="$HOME/.cotrans-split/$account-$worker"
front=$(<"$state/front-id")
[[ $front =~ ^i-[0-9a-f]{17}$ && $front != "$worker" ]] || { echo 'STOP: invalid A instance ID.' >&2; exit 1; }
exec 9>"$state/publish-https.lock"
flock -n 9 || { echo 'STOP: another A deployment is running.' >&2; exit 1; }
ip=$(aws ec2 describe-instances --region "$region" --instance-ids "$front" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
worker_ip=$(aws ec2 describe-instances --region "$region" --instance-ids "$worker" --query 'Reservations[0].Instances[0].PrivateIpAddress' --output text)
[[ $ip =~ ^[0-9.]+$ && $worker_ip =~ ^[0-9.]+$ ]] || { echo 'STOP: missing EC2 address.' >&2; exit 1; }
bundle=$(cd "$(dirname "$0")" && pwd)
ssh_a=(ssh -i "$state/sshkey" -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$state/front-known-hosts" -o ConnectTimeout=30 -o ServerAliveInterval=30 -o "ProxyCommand=aws ssm start-session --region $region --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p" "ec2-user@$front")

step='Transferring the three homepage assets to A'
upload=$("${ssh_a[@]}" 'mktemp -d "$HOME/cotrans-split/home-language.XXXXXXXX"')
[[ $upload =~ ^/home/ec2-user/cotrans-split/home-language\.[A-Za-z0-9]+$ ]] || { echo 'STOP: unexpected upload path.' >&2; exit 1; }
tar -C "$bundle" -cf - app.js home.html home-language.js assets.sha256 previous.sha256 |
    "${ssh_a[@]}" "tar -C $upload -xf -"

step='Installing and rebuilding the homepage on A'
"${ssh_a[@]}" "bash -s -- $upload $ip $worker_ip" <<'REMOTE'
set -euo pipefail
upload=$1
ip=$2
worker_ip=$3
(cd "$upload" && sha256sum -c assets.sha256)
cd "$HOME/cotrans-split/workbench"
for asset in app.js home.html; do
    actual=$(sha256sum "server/desk/$asset" | cut -d' ' -f1)
    if ! awk -v hash="$actual" -v asset="$asset" '$1 == hash && $2 == asset { found=1 } END { exit !found }' "$upload/previous.sha256" "$upload/assets.sha256"; then
        echo "STOP: server/desk/$asset differs from the verified deployment. Existing file kept." >&2
        exit 1
    fi
done
container=$(sudo docker ps --filter label=com.docker.compose.project=cotrans-workbench --filter label=com.docker.compose.service=web --format '{{.ID}}')
[[ $container =~ ^[a-f0-9]+$ ]] || { echo 'STOP: expected one running web container.' >&2; exit 1; }
PUBLIC_LIBRARY=$(sudo docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$container" | sed -n 's/^PUBLIC_LIBRARY=//p')
[[ $PUBLIC_LIBRARY == 0 || $PUBLIC_LIBRARY == 1 ]] || { echo 'STOP: cannot read current library visibility.' >&2; exit 1; }
for asset in app.js home.html home-language.js; do
    install -m 644 "$upload/$asset" "server/desk/$asset"
done
export PUBLIC_LIBRARY ALLOW_SIGNUP=0 WEB_BIND_IP=127.0.0.1 PUBLIC_ORIGIN="https://$ip"
export COTRANS_WORKER_URL="http://$worker_ip:5003"
export WORKER_TOKEN_FILE="$HOME/cotrans-split/worker-token"
export COTRANS_LIBRARY_DIR="$HOME/cotrans-split/library-data"
sudo --preserve-env=PUBLIC_LIBRARY,ALLOW_SIGNUP,WEB_BIND_IP,PUBLIC_ORIGIN,COTRANS_WORKER_URL,WORKER_TOKEN_FILE,COTRANS_LIBRARY_DIR docker compose --env-file /dev/null up -d --build
REMOTE

step='Verifying the public homepage and guest ZIP protection'
url="https://$ip"
homepage=$(curl -fsS --retry 15 --retry-all-errors --retry-delay 3 --max-time 10 "$url/")
[[ $homepage == *'/desk/home-language.js?v=1'* && $homepage == *'/desk/app.js?v=11'* ]]
for asset in app.js home-language.js; do
    actual=$(curl -fsS --max-time 10 "$url/desk/$asset" | sha256sum | cut -d' ' -f1)
    awk -v hash="$actual" -v asset="$asset" '$1 == hash && $2 == asset { found=1 } END { exit !found }' "$bundle/assets.sha256"
done
zip=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$url/api/library/books/guest-check/download")
[[ $zip == 401 ]]
printf 'READY %s/\n' "$url"
