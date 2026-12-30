#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
export AWS_DEFAULT_REGION=us-east-1 AWS_REGION=us-east-1 AWS_PAGER=""
fail(){ echo "STOP: $*" >&2; exit 1; }
trap 'echo "STOP: ${step:-preflight}; check error above and state ${state:-not initialized}." >&2' ERR

step='Verify upload and account'
for tool in aws session-manager-plugin ssh ssh-keygen openssl python3 sha256sum flock; do
  command -v "$tool" >/dev/null || fail "Missing CloudShell tool: $tool"
done
bundle=$(cd "${1:-$HOME}" && pwd)
(
  cd "$bundle"
  for f in workbench.tar.gz library-data.tar.gz cotrans-update.tar.gz; do
    sed 's/\r$//' SHA256SUMS | grep -F "  $f" | sha256sum -c -
  done
)
old="$HOME/.cotrans-ec2"
b=${WORKER_INSTANCE_ID:-$(cat "$old/id")}
[[ $b =~ ^i-[a-f0-9]+$ ]] || fail 'Set WORKER_INSTANCE_ID to existing Cotrans EC2.'
[[ -s "$old/sshkey" && -s "$old/known_hosts" ]] || fail 'Missing existing SSM SSH key/known_hosts.'
account=$(aws sts get-caller-identity --query Account --output text)
state="$HOME/.cotrans-split/$account-$b"
mkdir -p "$state"
exec 9>"$state/deploy.lock"
flock -n 9 || fail 'A deployment is already running.'
if [[ -s "$state/ready" ]]; then cat "$state/ready"; exit 0; fi
[[ ! -f "$state/rollback-needed" ]] || fail "Review $state/previous-groups and restore B before retrying."
proxy='ProxyCommand=aws ssm start-session --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p'
to_b=(ssh -i "$old/sshkey" -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes
      -o "UserKnownHostsFile=$old/known_hosts" -o ServerAliveInterval=30 -o "$proxy" "ec2-user@$b")
b_info=$(aws ec2 describe-instances --instance-ids "$b" --query 'Reservations[0].Instances[0].[VpcId,SubnetId,PrivateIpAddress,State.Name,length(NetworkInterfaces)]' --output text)
read -r vpc subnet b_ip status nics <<<"$b_info"
[[ $vpc == vpc-* && $subnet == subnet-* && $status == running && $nics == 1 ]] || fail 'B must be a running instance in this account with one ENI.'
role=$(aws iam get-instance-profile --instance-profile-name LabInstanceProfile --query 'InstanceProfile.Roles[0].RoleName' --output text)
[[ $role == LabRole ]] || fail 'Expected LabRole in LabInstanceProfile.'
b_ssm=$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$b" --query 'InstanceInformationList[0].PingStatus' --output text)
[[ $b_ssm == Online ]] || fail 'B is not online in SSM.'
"${to_b[@]}" 'sudo docker inspect -f "{{.State.Running}}" manga-cotrans-local | grep -qx true'
echo "Account $account, existing B $b, subnet $subnet. A will use t3.medium and 20 GiB encrypted gp3."
read -r -p "Type DEPLOY $account to allow one billable EC2 and two security groups: " answer </dev/tty
[[ $answer == "DEPLOY $account" ]] || fail 'Cancelled.'

step='Create dedicated security groups'
get_sg(){
  local id
  id=$(aws ec2 describe-security-groups --filters "Name=vpc-id,Values=$vpc" "Name=group-name,Values=$1" --query 'SecurityGroups[0].GroupId' --output text)
  if [[ $id == None ]]; then
    id=$(aws ec2 create-security-group --group-name "$1" --description "Cotrans private deployment" --vpc-id "$vpc" --query GroupId --output text)
  fi
  [[ $id == sg-* ]] || fail "Invalid security group $1"
  echo "$id"
}
sg_a=$(get_sg "cotrans-web-$b")
sg_b=$(get_sg "cotrans-worker-$b")
rules=$(aws ec2 describe-security-groups --group-ids "$sg_a" "$sg_b" --output json)
ingress=$(python3 -c '
import json,sys
a,b=sys.argv[1:3]
groups={g["GroupId"]:g["IpPermissions"] for g in json.load(sys.stdin)["SecurityGroups"]}
assert not groups[a], "A SG must not have ingress for private verification"
if not groups[b]:
    print("missing")
else:
    r,=groups[b]
    assert r["IpProtocol"]=="tcp" and r["FromPort"]==r["ToPort"]==5003
    assert not any(r.get(k) for k in ("IpRanges","Ipv6Ranges","PrefixListIds"))
    assert [x["GroupId"] for x in r["UserIdGroupPairs"]]==[a]
    print("ready")
' "$sg_a" "$sg_b" <<<"$rules")
if [[ $ingress == missing ]]; then
  aws ec2 authorize-security-group-ingress --group-id "$sg_b" --protocol tcp --port 5003 --source-group "$sg_a"
fi

step='Launch or reuse A'
if [[ ! -s "$state/sshkey" ]]; then ssh-keygen -q -t ed25519 -N '' -f "$state/sshkey"; fi
if [[ -s "$state/front-id" ]]; then
  a=$(cat "$state/front-id")
else
  if [[ ! -s "$state/client-token" ]]; then
    aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
      --query Parameter.Value --output text >"$state/ami"
    cat /proc/sys/kernel/random/uuid >"$state/client-token"
  fi
  ami=$(cat "$state/ami")
  root=$(aws ec2 describe-images --image-ids "$ami" --query 'Images[0].RootDeviceName' --output text)
  [[ $root == /dev/* ]] || fail 'AMI root device unknown.'
  pub=$(ssh-keygen -y -f "$state/sshkey")
  cat >"$state/boot.sh" <<BOOT
#!/bin/bash
set -eu
install -d -m700 -o ec2-user -g ec2-user /home/ec2-user/.ssh
printf '%s\n' 'no-agent-forwarding,no-X11-forwarding,no-port-forwarding $pub' >>/home/ec2-user/.ssh/authorized_keys
chown ec2-user:ec2-user /home/ec2-user/.ssh/authorized_keys
chmod 600 /home/ec2-user/.ssh/authorized_keys
restorecon -RF /home/ec2-user/.ssh
systemctl enable --now amazon-ssm-agent
BOOT
  args=(--image-id "$ami" --instance-type t3.medium --count 1
    --iam-instance-profile Name=LabInstanceProfile --user-data "file://$state/boot.sh"
    --network-interfaces "DeviceIndex=0,SubnetId=$subnet,Groups=[$sg_a],AssociatePublicIpAddress=true,DeleteOnTermination=true"
    --metadata-options HttpTokens=required,HttpEndpoint=enabled
    --block-device-mappings "DeviceName=$root,Ebs={VolumeSize=20,VolumeType=gp3,Encrypted=true,DeleteOnTermination=true}"
    --client-token "$(cat "$state/client-token")" --query 'Instances[0].InstanceId' --output text)
  if msg=$(aws ec2 run-instances --dry-run "${args[@]}" 2>&1); then fail 'Unexpected DryRun result'
  elif [[ $msg != *DryRunOperation* ]]; then fail "${msg%%Encoded authorization failure*}"; fi
  a=$(aws ec2 run-instances "${args[@]}")
  [[ $a =~ ^i-[a-f0-9]+$ ]] || fail 'No instance ID returned.'
  echo "$a" >"$state/front-id"
fi
echo "A=$a, B=$b; new A remains billable if a later step stops."
aws ec2 wait instance-running --instance-ids "$a"
network=$(aws ec2 describe-instances --instance-ids "$a" --query 'Reservations[0].Instances[0].[VpcId,SecurityGroups[0].GroupId,length(SecurityGroups)]' --output text)
read -r a_vpc a_sg a_count <<<"$network"
[[ $a_vpc == "$vpc" && $a_sg == "$sg_a" && $a_count == 1 ]] || fail 'Saved A has unexpected network/security groups.'
for attempt in {1..72}; do
  ping=$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$a" --query 'InstanceInformationList[0].PingStatus' --output text)
  [[ $ping == Online ]] && break
  sleep 5
done
[[ $ping == Online ]] || fail 'A is not Online in SSM. Check LabRole, SSM agent, outbound HTTPS.'
to_a=(ssh -i "$state/sshkey" -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new
      -o "UserKnownHostsFile=$state/front-known-hosts" -o ServerAliveInterval=30 -o "$proxy" "ec2-user@$a")
"${to_a[@]}" 'cloud-init status --wait'

step='Upload through SSM SSH'
if [[ ! -s "$state/worker-token" ]]; then openssl rand -hex 32 >"$state/worker-token"; fi
send(){
  local name=$1 source=$2
  shift 2
  echo "Transferring $name"
  "$@" "umask 077; install -d -m700 ~/cotrans-split; cat >~/cotrans-split/$name" <"$source"
}
for f in workbench.tar.gz library-data.tar.gz SHA256SUMS; do send "$f" "$bundle/$f" "${to_a[@]}"; done
for f in cotrans-update.tar.gz SHA256SUMS; do send "$f" "$bundle/$f" "${to_b[@]}"; done
send worker-token "$state/worker-token" "${to_a[@]}"
send worker-token "$state/worker-token" "${to_b[@]}"

step='Restore A and install Docker'
"${to_a[@]}" 'bash -se' <<'FRONT'
set -euo pipefail
umask 077
cd ~/cotrans-split
sed 's/\r$//' SHA256SUMS | grep -E '  (workbench|library-data)\.tar\.gz$' | sha256sum -c -
sudo dnf install -y docker tar
sudo systemctl enable --now docker
if ! sudo docker compose version >/dev/null 2>&1; then
  curl -fsSL --retry 3 https://github.com/docker/compose/releases/download/v5.6.0/docker-compose-linux-x86_64 -o compose-plugin.tmp
  echo '40343e21ca777173e69cff5dbafeb37c6f81f3b0d57d9e597f036e95eb63e76a  compose-plugin.tmp' | sha256sum -c -
  sudo install -Dm755 compose-plugin.tmp /usr/local/lib/docker/cli-plugins/docker-compose
fi
buildx_version=$(sudo docker buildx version 2>/dev/null | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)
if [[ -z $buildx_version || $(printf '%s\n' v0.17.0 "$buildx_version" | sort -V | head -1) != v0.17.0 ]]; then
  curl -fsSL --retry 3 https://github.com/docker/buildx/releases/download/v0.23.0/buildx-v0.23.0.linux-amd64 -o buildx-plugin.tmp
  echo '55838fdd095084e158e06a63635a07fe8a8bc6cb4db507f203394dc1ffa7fb8b  buildx-plugin.tmp' | sha256sum -c -
  sudo install -Dm755 buildx-plugin.tmp /usr/local/lib/docker/cli-plugins/docker-buildx
fi
sudo docker buildx version
if [[ ! -d workbench ]]; then tar --keep-old-files -xzf workbench.tar.gz; fi
if [[ ! -f library-data/library.sqlite3 ]]; then tar --keep-old-files -xzf library-data.tar.gz; fi
test -s library-data/library.sqlite3
cd workbench
export WORKER_TOKEN_FILE="$HOME/cotrans-split/worker-token"
export COTRANS_LIBRARY_DIR="$HOME/cotrans-split/library-data"
sudo --preserve-env=WORKER_TOKEN_FILE,COTRANS_LIBRARY_DIR docker compose --env-file /dev/null build
FRONT

step='Prepare B without exposing translation port'
"${to_b[@]}" "WORKER_PRIVATE_IP=$b_ip bash -se" <<'WORKER_PREP'
set -euo pipefail
umask 077
cd ~/cotrans-split
sed 's/\r$//' SHA256SUMS | grep -F "  cotrans-update.tar.gz" | sha256sum -c -
if [[ ! -d cotrans-update ]]; then tar --keep-old-files -xzf cotrans-update.tar.gz; fi
cd cotrans-update
export WORKER_PRIVATE_IP
export WORKER_TOKEN_FILE="$HOME/cotrans-split/worker-token"
export WORKER_MODELS_DIR="$(sudo docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/models/translators/nllb"}}{{.Source}}{{end}}{{end}}' manga-cotrans-local)"
export CLAUDE_ENV_FILE="$(sudo docker inspect -f '{{range .Mounts}}{{if eq .Destination "/run/secrets/cotrans.env"}}{{.Source}}{{end}}{{end}}' manga-cotrans-local)"
sudo test -s "$CLAUDE_ENV_FILE"
sudo test -s "$WORKER_MODELS_DIR/detection/comictextdetector.pt.onnx"
sudo test -s "$WORKER_MODELS_DIR/ocr/ocr_ar_48px.ckpt"
sudo test -d "$WORKER_MODELS_DIR/models--kha-white--manga-ocr-base"
sudo --preserve-env=WORKER_PRIVATE_IP,WORKER_TOKEN_FILE,WORKER_MODELS_DIR,CLAUDE_ENV_FILE docker compose --env-file /dev/null config -q
WORKER_PREP
aws ec2 describe-instances --instance-ids "$b" --query 'Reservations[0].Instances[0].SecurityGroups[].GroupId' --output text |
  tr '\t' '\n' >"$state/previous-groups"
if msg=$(aws ec2 modify-instance-attribute --dry-run --instance-id "$b" --groups "$sg_b" 2>&1); then fail 'Unexpected SG DryRun result'
elif [[ $msg != *DryRunOperation* ]]; then fail "${msg%%Encoded authorization failure*}"; fi

step='Switch B to private worker and start A'
echo "Old B security groups are saved at $state/previous-groups."
echo 'The next step stops the old Cotrans container and switches B to dedicated SG (only A can reach TCP 5003).'
read -r -p 'Type SWITCH to proceed: ' answer </dev/tty
[[ $answer == SWITCH ]] || fail 'Cancelled before switching B.'
touch "$state/rollback-needed"
rollback(){
  local rc=$?
  if ((rc!=0)) && [[ -e "$state/rollback-needed" ]]; then
    echo 'Attempting to restore existing worker container and security groups.' >&2
    mapfile -t previous <"$state/previous-groups"
    if "${to_b[@]}" 'mapfile -t ids < <(sudo docker ps -q --filter label=com.docker.compose.project=cotrans-worker); if (("${#ids[@]}")); then sudo docker stop "${ids[@]}" || exit; fi; sudo docker start manga-cotrans-local' &&
       aws ec2 modify-instance-attribute --instance-id "$b" --groups "${previous[@]}"; then
      mv "$state/rollback-needed" "$state/rolled-back"
    else
      echo "Rollback incomplete. Inspect $state/previous-groups." >&2
    fi
  fi
  exit "$rc"
}
trap rollback EXIT
aws ec2 modify-instance-attribute --instance-id "$b" --groups "$sg_b"
"${to_b[@]}" "WORKER_PRIVATE_IP=$b_ip bash -se" <<'WORKER_START'
set -euo pipefail
cd ~/cotrans-split/cotrans-update
export WORKER_PRIVATE_IP
export WORKER_TOKEN_FILE="$HOME/cotrans-split/worker-token"
export WORKER_MODELS_DIR="$(sudo docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/models/translators/nllb"}}{{.Source}}{{end}}{{end}}' manga-cotrans-local)"
export CLAUDE_ENV_FILE="$(sudo docker inspect -f '{{range .Mounts}}{{if eq .Destination "/run/secrets/cotrans.env"}}{{.Source}}{{end}}{{end}}' manga-cotrans-local)"
sudo docker stop manga-cotrans-local
sudo --preserve-env=WORKER_PRIVATE_IP,WORKER_TOKEN_FILE,WORKER_MODELS_DIR,CLAUDE_ENV_FILE docker compose --env-file /dev/null up -d
WORKER_START
"${to_a[@]}" "WORKER_IP=$b_ip bash -se" <<'HEALTH'
set -euo pipefail
cd ~/cotrans-split/workbench
export WORKER_TOKEN_FILE="$HOME/cotrans-split/worker-token"
export COTRANS_LIBRARY_DIR="$HOME/cotrans-split/library-data"
export PUBLIC_ORIGIN='http://127.0.0.1:8080'
export COTRANS_WORKER_URL="http://$WORKER_IP:5003"
sudo --preserve-env=WORKER_TOKEN_FILE,COTRANS_LIBRARY_DIR,PUBLIC_ORIGIN,COTRANS_WORKER_URL docker compose --env-file /dev/null up -d
python3 - "$WORKER_IP" <<'PY'
import json, pathlib, sys, time, urllib.error, urllib.request
url = f'http://{sys.argv[1]}:5003/claude/status'
token = (pathlib.Path.home() / 'cotrans-split/worker-token').read_text().strip()
for _ in range(60):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'X-Cotrans-Token': token}), timeout=3) as r:
            if json.load(r).get('configured') is not True:
                raise SystemExit('STOP: Claude key was not detected on B.')
        urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3).close()
        break
    except (TimeoutError, urllib.error.URLError):
        time.sleep(3)
else:
    raise SystemExit('STOP: inspect worker startup and private TCP 5003.')
try:
    urllib.request.urlopen(url, timeout=5).close()
except urllib.error.HTTPError as e:
    if e.code != 401: raise
else:
    raise SystemExit('STOP: Worker accepted a request without its internal token.')
print('READY: workbench 8080 and private worker. No paid translation request sent.')
PY
HEALTH
mv "$state/rollback-needed" "$state/switched"
printf 'SUCCESS A=%s B=%s; use SSM port forwarding to A port 8080.\n' "$a" "$b" | tee "$state/ready"
