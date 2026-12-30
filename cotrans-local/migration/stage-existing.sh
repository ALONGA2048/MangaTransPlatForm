#!/usr/bin/env bash
# CloudShell: transfer code only via existing SSM/SSH trust records.
set -euo pipefail
umask 077
export AWS_DEFAULT_REGION=us-east-1 AWS_REGION=us-east-1 AWS_PAGER=""
cd "${1:?path to uploaded code release}"
old="$HOME/.cotrans-ec2"
b=${WORKER_INSTANCE_ID:-$(cat "$old/id")}
account=$(aws sts get-caller-identity --query Account --output text)
state="$HOME/.cotrans-split/$account-$b"
a=$(cat "$state/front-id")
[[ $a =~ ^i-[0-9a-f]+$ && $b =~ ^i-[0-9a-f]+$ && $a != "$b" ]]
aws ec2 describe-instances --instance-ids "$a" "$b" --query 'Reservations[].Instances[].[InstanceId,InstanceType,Architecture,State.Name]' --output table
proxy='ProxyCommand=aws ssm start-session --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p'
stage="mt-$(date -u +%Y%m%d-%H%M%S)"
send(){
  local role=$1 target=$2 key=$3 hosts=$4 dir=$5
  local -a remote=(ssh -i "$key" -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$hosts" -o "$proxy" "ec2-user@$target")
  grep -F "  $dir.tar.gz" SHA256SUMS | sha256sum -c -
  tar -cf - "$dir.tar.gz" SHA256SUMS update-existing.sh | "${remote[@]}" "set -e; umask 077; cd ~/cotrans-split; mkdir $stage; cd $stage; tar -xf -; bash update-existing.sh $role check \"\$PWD\""
}
echo "Stage on both hosts: ~/cotrans-split/$stage"
send worker "$b" "$old/sshkey" "$old/known_hosts" cotrans-update
send web "$a" "$state/sshkey" "$state/front-known-hosts" workbench
