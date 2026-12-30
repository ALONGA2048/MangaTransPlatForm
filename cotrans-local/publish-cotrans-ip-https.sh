#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
export AWS_PAGER="" AWS_CLI_AUTO_PROMPT=off
region=us-east-1
account=326737734245
worker=i-0ae3096a2af7f2151
state="$HOME/.cotrans-split/$account-$worker"
step='Checking deployment state'
trap 'printf "STOP: %s (line %s). See the error above.\n" "$step" "$LINENO" >&2' ERR
say() { printf '[%s] %s\n' "$(date +%T)" "$*"; }
stop() { printf 'STOP: %s\n' "$*" >&2; exit 1; }
for tool in aws jq ssh curl flock openssl session-manager-plugin; do
    command -v "$tool" >/dev/null || stop "Missing command: $tool"
done
aws_call() {
    local action=$1
    shift
    aws --region "$region" --output json "$@" || { printf 'STOP: %s failed. See AWS error above.\n' "$action" >&2; return 1; }
}
identity=$(aws_call sts:GetCallerIdentity sts get-caller-identity | jq -er '.Account')
[[ $identity == "$account" ]] || stop "Expected Academy account $account. Current account: $identity."
[[ -s "$state/ready" && -s "$state/front-id" && -s "$state/sshkey" && -s "$state/front-known-hosts" ]] || stop "Existing A deployment or SSM SSH state missing: $state"
front=$(<"$state/front-id")
[[ $front =~ ^i-[a-f0-9]{17}$ && $front != "$worker" ]] || stop 'Invalid frontend instance ID.'
exec 9>"$state/publish-https.lock"
flock -n 9 || stop 'Another HTTPS deployment is running.'

step='Checking the running EC2 instances and security groups'
say "$step"
instances=$(aws_call ec2:DescribeInstances ec2 describe-instances --instance-ids "$front" "$worker")
a=$(jq -ce --arg id "$front" '.Reservations[].Instances[] | select(.InstanceId == $id and .State.Name == "running")' <<<"$instances") || stop 'A must be running.'
b=$(jq -ce --arg id "$worker" '.Reservations[].Instances[] | select(.InstanceId == $id and .State.Name == "running")' <<<"$instances") || stop 'B must be running.'
ip=$(jq -r '.PublicIpAddress // empty' <<<"$a")
worker_ip=$(jq -er '.PrivateIpAddress' <<<"$b")
vpc=$(jq -er '.VpcId' <<<"$a")
[[ $ip =~ ^[0-9.]+$ && $worker_ip =~ ^[0-9.]+$ ]] || stop 'A needs a public IPv4 and B needs a private IPv4.'
sg_a=$(jq -er --arg name "cotrans-web-$worker" '.SecurityGroups | select(length == 1 and .[0].GroupName == $name) | .[0].GroupId' <<<"$a") || stop 'A does not use its dedicated web security group.'
sg_b=$(jq -er --arg vpc "$vpc" --arg name "cotrans-worker-$worker" 'select(.VpcId == $vpc) | .SecurityGroups | select(length == 1 and .[0].GroupName == $name) | .[0].GroupId' <<<"$b") || stop 'Unexpected VPC or security group on B.'
[[ $sg_a =~ ^sg-[a-f0-9]+$ && $sg_b =~ ^sg-[a-f0-9]+$ && $sg_a != "$sg_b" ]] || stop 'Unexpected security group IDs.'
groups=$(aws_call ec2:DescribeSecurityGroups ec2 describe-security-groups --group-ids "$sg_a" "$sg_b")
jq -e --arg id "$sg_b" --arg source "$sg_a" '
    .SecurityGroups[] | select(.GroupId == $id) | .IpPermissions
    | length == 1 and all(.[]; .IpProtocol == "tcp" and .FromPort == 5003 and .ToPort == 5003
      and [.UserIdGroupPairs[]?.GroupId] == [$source]
      and ([.IpRanges[]?, .Ipv6Ranges[]?, .PrefixListIds[]?] | length) == 0)
' <<<"$groups" >/dev/null || stop 'B must accept TCP 5003 only from A.'
jq -e --arg id "$sg_a" '
    .SecurityGroups[] | select(.GroupId == $id) | .IpPermissions
    | all(.[]; .IpProtocol == "tcp" and .FromPort == .ToPort and (.FromPort == 80 or .FromPort == 443)
      and [.IpRanges[]?.CidrIp] == ["0.0.0.0/0"]
      and ([.UserIdGroupPairs[]?, .Ipv6Ranges[]?, .PrefixListIds[]?] | length) == 0)
' <<<"$groups" >/dev/null || stop 'Unexpected inbound rules on A.'

sg_rule() {
    local port=$1 mode=$2 output
    local args=(ec2 authorize-security-group-ingress --group-id "$sg_a" --protocol tcp --port "$port" --cidr 0.0.0.0/0)
    if [[ $mode == check ]]; then args+=(--dry-run); fi
    if output=$(aws --region "$region" "${args[@]}" 2>&1); then
        [[ $mode == apply ]] || stop "Unexpected successful response to TCP $port DryRun."
    elif [[ $mode == check && $output == *'(DryRunOperation)'* ]]; then
        return 0
    elif [[ $mode == apply && $output == *'(InvalidPermission.Duplicate)'* ]]; then
        return 0
    else
        printf '%s\n' "$output" >&2
        stop "ec2:AuthorizeSecurityGroupIngress failed for TCP $port."
    fi
}
sg_rule 80 check
sg_rule 443 check
ssh_a=(ssh -i "$state/sshkey" -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$state/front-known-hosts" -o ConnectTimeout=30 -o ServerAliveInterval=30 -o "ProxyCommand=aws ssm start-session --region $region --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p" "ec2-user@$front")
probe=$(openssl rand -hex 16)
step='Preparing the ACME webroot on A'
say "$step"
"${ssh_a[@]}" "bash -s -- $ip $probe" <<'PREPARE' || stop 'A setup failed. See the package, nginx or SSM error above (ssm:StartSession if AWS denied the session).'
set -euo pipefail
ip=$1 probe=$2
test -f "$HOME/cotrans-split/workbench/compose.yaml"
test -s "$HOME/cotrans-split/worker-token"
sudo dnf -y install nginx python3.12 python3.12-pip
if ! sudo test -x /opt/cotrans-certbot/bin/certbot; then
    sudo python3.12 -m venv /opt/cotrans-certbot
    sudo /opt/cotrans-certbot/bin/pip install --disable-pip-version-check 'certbot==5.4.0'
fi
sudo install -d -m 755 /var/www/cotrans-acme/.well-known/acme-challenge
printf '%s\n' "$probe" | sudo tee "/var/www/cotrans-acme/.well-known/acme-challenge/$probe" >/dev/null
sudo chmod 644 "/var/www/cotrans-acme/.well-known/acme-challenge/$probe"
sudo tee /etc/nginx/conf.d/cotrans-acme.conf >/dev/null <<NGINX
server {
    listen 80;
    server_name $ip;
    location ^~ /.well-known/acme-challenge/ {
        root /var/www/cotrans-acme;
        default_type text/plain;
    }
    location / {
        return 404;
    }
}
NGINX
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx
PREPARE
step='Opening A TCP 80 for ACME validation'
say "$step"
sg_rule 80 apply
probe_result=$(curl -fsS --connect-timeout 5 --max-time 10 --retry 6 --retry-all-errors --retry-delay 3 "http://$ip/.well-known/acme-challenge/$probe") || stop 'Could not reach A on public TCP 80. Check route table, network ACL and nginx.'
[[ $probe_result == "$probe" ]] || stop 'Public HTTP on A did not return the expected ACME probe.'

step='Issuing the IP certificate and enabling the HTTPS reverse proxy on A'
say "$step"
library_mode=$("${ssh_a[@]}" 'if test -f ~/cotrans-split/workbench/.public-library; then echo 1; else echo 0; fi')
case "$library_mode" in
    0) expected_books=401 ;;
    1) expected_books=200 ;;
    *) stop 'Could not determine library settings on A.' ;;
esac
"${ssh_a[@]}" "bash -s -- $ip $worker_ip $probe $library_mode $expected_books" <<'SECURE' || stop 'HTTPS setup on A failed. See SSH, Certbot, Docker or nginx output above.'
set -euo pipefail
ip=$1 worker_ip=$2 probe=$3
cert_name="cotrans-$ip"
sudo rm -f "/var/www/cotrans-acme/.well-known/acme-challenge/$probe"
sudo /opt/cotrans-certbot/bin/certbot certonly --non-interactive --agree-tos --register-unsafely-without-email \
    --preferred-profile shortlived --webroot --webroot-path /var/www/cotrans-acme \
    --ip-address "$ip" --cert-name "$cert_name" --keep-until-expiring

export WEB_BIND_IP=127.0.0.1 PUBLIC_ORIGIN="https://$ip"
export COTRANS_WORKER_URL="http://$worker_ip:5003" PUBLIC_LIBRARY=$4 ALLOW_SIGNUP=0
export WORKER_TOKEN_FILE="$HOME/cotrans-split/worker-token"
export COTRANS_LIBRARY_DIR="$HOME/cotrans-split/library-data"
cd "$HOME/cotrans-split/workbench"
sudo --preserve-env=WEB_BIND_IP,PUBLIC_ORIGIN,COTRANS_WORKER_URL,PUBLIC_LIBRARY,ALLOW_SIGNUP,WORKER_TOKEN_FILE,COTRANS_LIBRARY_DIR docker compose --env-file /dev/null up -d --no-build
if ! curl -fsS --retry 20 --retry-all-errors --retry-delay 3 --retry-max-time 75 --max-time 5 -H "Host: $ip" http://127.0.0.1:8080/health >/dev/null; then
    printf 'Workbench on A did not become ready on 127.0.0.1:8080. Container state:\n' >&2
    sudo docker ps -a --filter 'label=com.docker.compose.project=cotrans-workbench' --format '{{.Names}} {{.Status}} {{.Ports}}' >&2
    exit 1
fi
books=$(curl -sS --max-time 10 -o /dev/null -w '%{http_code}' -H "Host: $ip" http://127.0.0.1:8080/api/library/books)
[[ $books == "$5" ]] || { printf 'Expected %s from A for unauthenticated library access, got %s\n' "$5" "$books" >&2; exit 1; }

sudo tee /etc/nginx/conf.d/cotrans-ip-https.conf >/dev/null <<NGINX
limit_req_zone \$binary_remote_addr zone=cotrans_login:10m rate=5r/m;
server {
    listen 443 ssl;
    server_name $ip;
    ssl_certificate /etc/letsencrypt/live/$cert_name/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/$cert_name/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;

    client_max_body_size 16m;
    proxy_http_version 1.1;
    proxy_set_header Host \$http_host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For \$remote_addr;
    proxy_cookie_flags cotrans_library secure httponly samesite=strict;
    proxy_buffering off;
    proxy_read_timeout 900s;

    location = /api/library/login {
        limit_req zone=cotrans_login burst=5 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:8080;
    }
    location / {
        proxy_pass http://127.0.0.1:8080;
    }
}
NGINX
sudo nginx -t
sudo systemctl reload nginx
sudo tee /etc/systemd/system/cotrans-certbot-renew.service >/dev/null <<SYSTEMD
[Unit]
Description=Renew the Cotrans IP certificate

[Service]
Type=oneshot
ExecStart=/opt/cotrans-certbot/bin/certbot renew --quiet --cert-name $cert_name --deploy-hook "/usr/bin/systemctl reload nginx"
SYSTEMD
sudo tee /etc/systemd/system/cotrans-certbot-renew.timer >/dev/null <<'SYSTEMD'
[Unit]
Description=Check the Cotrans IP certificate twice daily

[Timer]
OnCalendar=*-*-* 03,15:00:00
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
SYSTEMD
sudo systemctl daemon-reload
sudo systemctl enable --now cotrans-certbot-renew.timer
SECURE

step='Opening A TCP 443 and verifying HTTPS from CloudShell'
say "$step"
sg_rule 443 apply
url="https://$ip"
curl -fsS --connect-timeout 5 --max-time 10 --retry 6 --retry-all-errors --retry-delay 3 "$url/" >/dev/null
curl -fsS --max-time 10 "$url/health" | jq -e '.ready == true' >/dev/null
books=$(curl -sS --max-time 10 -o /dev/null -w '%{http_code}' "$url/api/library/books")
translation=$(curl -sS --max-time 10 -o /dev/null -w '%{http_code}' --data '' -H "Origin: $url" "$url/translate/with-form/image/stream")
download=$(curl -sS --max-time 15 -o /dev/null -w '%{http_code}' "$url/api/library/books/guest-check/download")
[[ $books == "$expected_books" && $translation == 401 && $download == 401 ]] || stop "Unexpected guest response. Library=$books translation=$translation ZIP=$download."
printf 'READY %s/\n' "$url"
