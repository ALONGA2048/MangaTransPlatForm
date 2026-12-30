#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
export AWS_DEFAULT_REGION=us-east-1 AWS_REGION=us-east-1 AWS_PAGER=""
state="$HOME/.cotrans-ec2"
mkdir -p "$state"
chmod 700 "$state"
cd "$state"
fail(){ echo "STOP: $*" >&2; exit 1; }
trap 'echo "STOP: line $LINENO. Read the AWS error above. Check $state/id for an existing instance." >&2' ERR
for bin in aws session-manager-plugin ssh-keygen ssh sha256sum; do
    command -v "$bin" >/dev/null || fail "Missing CloudShell tool: $bin"
done
aws sts get-caller-identity --query Account --output text
if [[ -s id ]]; then
    iid=$(cat id)
    [[ $iid =~ ^i-[a-f0-9]+$ ]] || fail "Bad saved instance ID"
    status=$(aws ec2 describe-instances --instance-ids "$iid" --query 'Reservations[0].Instances[0].State.Name' --output text)
    [[ $status == running || $status == pending ]] || fail "$iid is $status. No duplicate launched."
    echo "Reusing $iid"
    if [[ -e ready ]]; then
        echo "Already deployed. To check the service: bash ~/deploy-cotrans.sh status"
        [[ ${1:-} == status ]] || exit 0
    fi
else
    [[ ${1:-} != status ]] || fail 'No saved instance'
fi
if [[ ${1:-} != status ]]; then
    archive=$(realpath -e "${1:-$HOME/Cotrans-EC2-20261225-052114-940.7z}")
    [[ -f "$archive" ]] || fail 'Upload your .7z to CloudShell first.'
    sha=$(sha256sum "$archive" | cut -d' ' -f1)
    expected=${2:-bd8ccf614d92b43a1106d29e79132ffb2e35f943f11c077fb22473fea8edb72f}
    [[ $sha == "${expected,,}" ]] || fail 'SHA256 mismatch; verify the upload against Windows.'
fi
if [[ ! -s id ]]; then
    vpc=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)
    [[ $vpc == vpc-* ]] || fail "No default VPC in us-east-1"
    subnet=$(aws ec2 describe-subnets --filters "Name=vpc-id,Values=$vpc" Name=default-for-az,Values=true Name=state,Values=available Name=map-public-ip-on-launch,Values=true --query 'sort_by(Subnets[?AvailableIpAddressCount > `0`], &AvailabilityZone)[0].SubnetId' --output text)
    sg=$(aws ec2 describe-security-groups --filters "Name=vpc-id,Values=$vpc" Name=group-name,Values=default --query 'SecurityGroups[0].GroupId' --output text)
    [[ $subnet == subnet-* && $sg == sg-* ]] || fail "No eligible default subnet or default security group in $vpc"
    echo "us-east-1 $vpc $subnet $sg"
    profile=LabInstanceProfile
    role=$(aws iam get-instance-profile --instance-profile-name "$profile" --query 'InstanceProfile.Roles[0].RoleName' --output text)
    [[ $role == LabRole ]] || fail "Expected LabRole, found $role"
    aws ssm describe-instance-information --max-results 5 --query 'length(InstanceInformationList)' >/dev/null
    ami=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query Parameter.Value --output text)
    root=$(aws ec2 describe-images --image-ids "$ami" --query 'Images[0].RootDeviceName' --output text)
    [[ $ami == ami-* && $root == /dev/* ]] || fail 'Invalid Amazon Linux 2023 AMI'
    if [[ ! -f sshkey ]]; then
        ssh-keygen -q -t ed25519 -N '' -f sshkey
    fi
    pub=$(ssh-keygen -y -f sshkey)
    cat >boot.sh <<BOOT
#!/bin/bash
set -eu
install -d -m 700 -o ec2-user -g ec2-user /home/ec2-user/.ssh
echo 'no-agent-forwarding,no-X11-forwarding,no-port-forwarding $pub' >> /home/ec2-user/.ssh/authorized_keys
chown ec2-user:ec2-user /home/ec2-user/.ssh/authorized_keys
chmod 600 /home/ec2-user/.ssh/authorized_keys
restorecon -RF /home/ec2-user/.ssh
systemctl enable --now amazon-ssm-agent
BOOT
    if [[ ! -s token ]]; then cat /proc/sys/kernel/random/uuid >token; fi
    args=(--image-id "$ami" --instance-type t3.large --count 1
        --iam-instance-profile "Name=$profile" --user-data file://boot.sh
        --metadata-options HttpTokens=required,HttpEndpoint=enabled,HttpPutResponseHopLimit=1
        --network-interfaces "DeviceIndex=0,SubnetId=$subnet,Groups=[$sg],AssociatePublicIpAddress=true,DeleteOnTermination=true"
        --block-device-mappings "DeviceName=$root,Ebs={VolumeSize=40,VolumeType=gp3,Encrypted=true,DeleteOnTermination=true}"
        --client-token "$(cat token)" --query 'Instances[0].InstanceId' --output text)
    if msg=$(aws ec2 run-instances --dry-run "${args[@]}" 2>&1); then
        fail "Unexpected DryRun response"
    elif [[ $msg != *'(DryRunOperation)'* ]]; then
        fail "${msg%%Encoded authorization failure*}"
    fi
    echo "DryRun OK: $ami t3.large LabInstanceProfile 40 GiB encrypted gp3 public IPv4"
    read -r -p 'Type LAUNCH to create one billable EC2: ' answer </dev/tty
    [[ $answer == LAUNCH ]] || fail 'Cancelled before launch'
    iid=$(aws ec2 run-instances "${args[@]}")
    [[ $iid =~ ^i-[a-f0-9]+$ ]] || fail 'Invalid EC2 response'
    echo "$iid" >id
    echo "Created $iid. On failure the instance remains billable. Rerun this script to resume."
    echo "To terminate this deployment: aws ec2 terminate-instances --region us-east-1 --instance-ids $iid"
fi
aws ec2 wait instance-running --instance-ids "$iid"
echo 'Waiting for SSM agent (up to 6 minutes)...'
for i in {1..72}; do
    ping=$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$iid" --query 'InstanceInformationList[0].PingStatus' --output text)
    [[ $ping == Online ]] && break
    sleep 5
done
[[ $ping == Online ]] || fail 'SSM offline. Check LabRole ssm:UpdateInstanceInformation, ssmmessages channel permissions, agent and outbound HTTPS.'
remote=(ssh -i "$state/sshkey" -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new
    -o "UserKnownHostsFile=$state/known_hosts" -o ServerAliveInterval=30
    -o 'ProxyCommand=aws ssm start-session --target %h --document-name AWS-StartSSHSession --parameters portNumber=22'
    "ec2-user@$iid")
if ! "${remote[@]}" 'cloud-init status --wait >/dev/null || cloud-init status; test -f /home/ec2-user/.ssh/authorized_keys'; then
    fail 'Check ssm:StartSession on EC2 and AWS-StartSSHSession, ssmmessages:OpenDataChannel, and cloud-init SSH setup.'
fi
if [[ ${1:-} == status ]]; then
    "${remote[@]}" 'sudo docker ps --filter name=manga-cotrans-local; curl -fsS http://127.0.0.1:5003/claude/status'
    exit
fi
echo 'Transferring encrypted archive via SSM ...'
"${remote[@]}" 'umask 077; cat > "$HOME/cotrans.7z"' <"$archive"
"${remote[@]}" "echo '$sha  cotrans.7z' | sha256sum -c -"
cat >install.sh <<'REMOTE'
#!/bin/bash
set -Eeuo pipefail
umask 077
trap 'echo "STOP: EC2 installation failed at line $LINENO" >&2' ERR
cd /home/ec2-user
sudo dnf install -y docker 7zip tar
sudo systemctl enable --now docker
z=$(command -v 7zz || command -v 7z || command -v 7za)
if ! sudo docker compose version >/dev/null 2>&1; then
    tmp=$(mktemp -d)
    base=https://github.com/docker/compose/releases/download/v5.6.0
    cd "$tmp"
    curl -fsSL --retry 3 "$base/docker-compose-linux-x86_64" -o docker-compose-linux-x86_64
    echo "40343e21ca777173e69cff5dbafeb37c6f81f3b0d57d9e597f036e95eb63e76a  docker-compose-linux-x86_64" | sha256sum -c -

    sudo install -Dm755 docker-compose-linux-x86_64 /usr/local/lib/docker/cli-plugins/docker-compose
    rm docker-compose-linux-x86_64
    cd /home/ec2-user
    rmdir "$tmp"
fi
sudo docker compose version
for url in https://api.anthropic.com/ https://registry-1.docker.io/v2/; do
    code=$(curl -sS -o /dev/null -w '%{http_code}' --connect-timeout 12 "$url")
    echo "$url HTTPS $code"
    [[ $code =~ ^[234] ]] || exit 1
done
dir=$(mktemp -d /home/ec2-user/cotrans.XXXXXXXX)
echo "Deployment directory: $dir"
echo 'Enter the 7-Zip archive password (not your Claude API key):'
"$z" x -o"$dir" cotrans.7z
cd "$dir"
chmod 600 .env
test -s .env && test -s ec2/compose.yaml && test -s ec2/models.tar
mkdir -p ec2/models
tar --no-same-owner -xf ec2/models.tar -C ec2/models
rm ec2/models.tar
dc=(sudo docker compose --env-file /dev/null -f ec2/compose.yaml)
"${dc[@]}" config -q
"${dc[@]}" pull
"${dc[@]}" up -d
for n in {1..90}; do
    if curl -fsS http://127.0.0.1:5003/claude/status 2>/dev/null | grep -q '"configured":true' &&
       sudo docker exec manga-cotrans-local python -c 'import socket; socket.create_connection(("127.0.0.1",5004),2).close()' 2>/dev/null; then
        echo 'READY: Cotrans 5003, worker 5004, Claude key configured (no paid API call).'
        rm /home/ec2-user/cotrans.7z
        exit 0
    fi
    sleep 3
done
echo 'STOP: check docker logs manga-cotrans-local and .env configuration' >&2
exit 1
REMOTE
"${remote[@]}" 'umask 077; cat > install-cotrans.sh' <install.sh
"${remote[@]}" -tt 'bash ./install-cotrans.sh' </dev/tty
touch ready
echo "SUCCESS $iid. Check status: bash ~/deploy-cotrans.sh status"
