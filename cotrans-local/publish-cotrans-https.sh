#!/usr/bin/env bash
set -euo pipefail
umask 077
export AWS_PAGER="" AWS_CLI_AUTO_PROMPT=off
region=us-east-1
expected_account=326737734245
worker=i-0ae3096a2af7f2151
mode=${1:---check}
stop() { printf 'STOP: %s\n' "$*" >&2; exit 1; }
step() { printf '[%s] %s\n' "$(date +%T)" "$*" >&2; }
[[ $# -le 1 && ( $mode == --check || $mode == --publish ) ]] || stop 'Usage: bash publish-cotrans-https.sh [--check|--publish]'
for tool in aws jq ssh curl flock session-manager-plugin; do
    command -v "$tool" >/dev/null || stop "Missing command: $tool"
done
api() {
    local action=$1 result
    shift
    if ! result=$(aws --region "$region" --output json "$@"); then
        stop "$action failed. See AWS error above for the denied action or failed prerequisite."
    fi
    printf '%s\n' "$result"
}

step 'Checking Academy account and CloudFront permissions'
account=$(api sts:GetCallerIdentity sts get-caller-identity | jq -er '.Account')
[[ $account == "$expected_account" ]] || stop "Expected account $expected_account, current account $account."
state="$HOME/.cotrans-split/$account-$worker"
[[ -s "$state/ready" && -s "$state/front-id" ]] || stop "Completed split deployment not found in $state."
front=$(<"$state/front-id")
[[ $front =~ ^i-[0-9a-f]{17}$ && $front != "$worker" ]] || stop 'Invalid A instance ID.'
exec 9>"$state/publish-https.lock"
flock -n 9 || stop 'Another HTTPS deployment is running.'
distributions=$(api cloudfront:ListDistributions cloudfront list-distributions)
origins=$(api cloudfront:ListVpcOrigins cloudfront list-vpc-origins)
[[ -s "$state/sshkey" && -s "$state/front-known-hosts" ]] || stop 'SSM SSH key or pinned host key for A is missing.'

step "Checking A $front, B $worker and their security groups"
instances=$(api ec2:DescribeInstances ec2 describe-instances --instance-ids "$front" "$worker")
a=$(jq -ce --arg id "$front" '.Reservations[].Instances[] | select(.InstanceId == $id and .State.Name == "running")' <<<"$instances") || stop 'A must be running.'
b=$(jq -ce --arg id "$worker" '.Reservations[].Instances[] | select(.InstanceId == $id and .State.Name == "running")' <<<"$instances") || stop 'B must be running.'
vpc=$(jq -er '.VpcId' <<<"$a")
private_ip=$(jq -er '.PrivateIpAddress' <<<"$a")
private_dns=$(jq -er '.PrivateDnsName | select(length > 0)' <<<"$a") || stop 'A needs a private EC2 DNS name.'
worker_ip=$(jq -er '.PrivateIpAddress' <<<"$b")
[[ $private_ip =~ ^[0-9.]+$ && $worker_ip =~ ^[0-9.]+$ && $private_dns =~ ^[a-z0-9.-]+$ ]] || stop 'Unexpected EC2 IP or DNS format.'
sg_a=$(jq -er --arg name "cotrans-web-$worker" '.SecurityGroups | select(length == 1 and .[0].GroupName == $name) | .[0].GroupId' <<<"$a") || stop 'Unexpected security groups on A.'
sg_b=$(jq -er --arg vpc "$vpc" --arg name "cotrans-worker-$worker" 'select(.VpcId == $vpc) | .SecurityGroups | select(length == 1 and .[0].GroupName == $name) | .[0].GroupId' <<<"$b") || stop 'Unexpected VPC or security groups on B.'
groups=$(api ec2:DescribeSecurityGroups ec2 describe-security-groups --group-ids "$sg_a" "$sg_b")
ingress_only() {
    jq -e --arg id "$1" --argjson port "$2" --arg source "$3" '
        .SecurityGroups[] | select(.GroupId == $id) | .IpPermissions
        | length == 1 and all(.[]; .IpProtocol == "tcp" and .FromPort == $port and .ToPort == $port
          and (.IpRanges | length) == 0 and (.Ipv6Ranges | length) == 0
          and (.PrefixListIds | length) == 0 and [.UserIdGroupPairs[].GroupId] == [$source])' <<<"$groups" >/dev/null
}
ingress_only "$sg_b" 5003 "$sg_a" || stop 'B must accept TCP 5003 only from A.'
service_sg() {
    api ec2:DescribeSecurityGroups ec2 describe-security-groups --filters "Name=vpc-id,Values=$vpc" 'Name=group-name,Values=CloudFront-VPCOrigins-Service-SG' | jq -r '.SecurityGroups[].GroupId'
}
cf_sg=$(service_sg)
empty_a=false
if jq -e --arg id "$sg_a" '.SecurityGroups[] | select(.GroupId == $id) | .IpPermissions == []' <<<"$groups" >/dev/null; then
    empty_a=true
else
    [[ $cf_sg =~ ^sg-[0-9a-f]+$ ]] && ingress_only "$sg_a" 8080 "$cf_sg" || stop 'A has unexpected inbound rules.'
fi
gateways=$(api ec2:DescribeInternetGateways ec2 describe-internet-gateways --filters "Name=attachment.vpc-id,Values=$vpc")
jq -e '.InternetGateways | length > 0' <<<"$gateways" >/dev/null || stop 'CloudFront VPC origins require an internet gateway attached to this VPC.'
subnet=$(jq -er '.SubnetId' <<<"$a")
subnet_info=$(api ec2:DescribeSubnets ec2 describe-subnets --subnet-ids "$subnet")
jq -e '.Subnets[0].AvailableIpAddressCount > 0' <<<"$subnet_info" >/dev/null || stop "Subnet $subnet has no free IPv4 address for CloudFront."

ssh_a=(ssh -i "$state/sshkey" -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$state/front-known-hosts" -o ConnectTimeout=30 -o ServerAliveInterval=30 -o "ProxyCommand=aws ssm start-session --region $region --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p" "ec2-user@$front")
"${ssh_a[@]}" 'test -f ~/cotrans-split/workbench/compose.yaml && test -s ~/cotrans-split/worker-token' || stop 'SSM SSH or deployment files on A could not be verified. If denied, check ssm:StartSession and the AWS error above.'
if [[ $mode == --check ]]; then
    step 'Read-only checks passed. AWS write permissions will be tested when publishing.'
    exit 0
fi

name="cotrans-https-$front"
arn="arn:aws:ec2:$region:$account:instance/$front"
origin_id=$(jq -r --arg name "$name" --arg arn "$arn" '.VpcOriginList.Items // [] | .[] | select(.Name == $name and .OriginEndpointArn == $arn) | .Id' <<<"$origins")
if [[ -z $origin_id ]]; then
    step 'Creating CloudFront VPC origin for A'
    config=$(jq -nc --arg name "$name" --arg arn "$arn" '{Name:$name,Arn:$arn,HTTPPort:8080,HTTPSPort:443,OriginProtocolPolicy:"http-only",OriginSslProtocols:{Quantity:1,Items:["TLSv1.2"]}}')
    origin_id=$(api cloudfront:CreateVpcOrigin cloudfront create-vpc-origin --vpc-origin-endpoint-config "$config" | jq -er '.VpcOrigin.Id')
fi
[[ $origin_id =~ ^[A-Za-z0-9-]+$ ]] || stop "Unexpected VPC origin ID: $origin_id"
step "Waiting for VPC origin $origin_id"
deadline=$((SECONDS + 1200))
while true; do
    origin=$(api cloudfront:GetVpcOrigin cloudfront get-vpc-origin --id "$origin_id")
    jq -e --arg arn "$arn" '.VpcOrigin.VpcOriginEndpointConfig | .Arn == $arn and .HTTPPort == 8080 and .OriginProtocolPolicy == "http-only"' <<<"$origin" >/dev/null || stop 'VPC origin configuration does not match A.'
    status=$(jq -er '.VpcOrigin.Status' <<<"$origin")
    [[ $status == Deployed ]] && break
    [[ $SECONDS -lt $deadline && ( $status == Deploying || $status == InProgress ) ]] || stop "VPC origin $origin_id status: $status. Inspect CloudFront before restarting."
    sleep 15
done
cf_sg=$(service_sg)
[[ $cf_sg =~ ^sg-[0-9a-f]+$ ]] || stop 'CloudFront-VPCOrigins-Service-SG not found after VPC origin deployment.'
if $empty_a; then
    if result=$(aws --region "$region" ec2 authorize-security-group-ingress --group-id "$sg_a" --protocol tcp --port 8080 --source-group "$cf_sg" --dry-run 2>&1); then
        stop 'Unexpected successful response to EC2 DryRun.'
    elif [[ $result != *'(DryRunOperation)'* ]]; then
        printf '%s\n' "$result" >&2
        stop 'ec2:AuthorizeSecurityGroupIngress failed in DryRun.'
    fi
fi

distribution_id=$(jq -r --arg name "$name" '.DistributionList.Items // [] | .[] | select(.Comment == $name) | .Id' <<<"$distributions")
if [[ -z $distribution_id ]]; then
    step 'Creating public HTTPS distribution'
    config=$(jq -nc --arg name "$name" --arg dns "$private_dns" --arg origin "$origin_id" '{
        CallerReference:$name, Comment:$name, Enabled:true, HttpVersion:"http2", PriceClass:"PriceClass_100",
        Origins:{Quantity:1,Items:[{Id:"workbench-a",DomainName:$dns,VpcOriginConfig:{VpcOriginId:$origin,OriginReadTimeout:60}}]},
        DefaultCacheBehavior:{TargetOriginId:"workbench-a",ViewerProtocolPolicy:"https-only",
            CachePolicyId:"4135ea2d-6df8-44a3-9df3-4b5a84be39ad",OriginRequestPolicyId:"216adef6-5c7f-47e4-b989-5492eafa07d3",
            AllowedMethods:{Quantity:7,Items:["GET","HEAD","OPTIONS","PUT","PATCH","POST","DELETE"],CachedMethods:{Quantity:2,Items:["GET","HEAD"]}}},
        ViewerCertificate:{CloudFrontDefaultCertificate:true}
    }')
    distribution_id=$(api cloudfront:CreateDistribution cloudfront create-distribution --distribution-config "$config" | jq -er '.Distribution.Id')
fi
[[ $distribution_id =~ ^[A-Z0-9]+$ ]] || stop "Unexpected distribution ID: $distribution_id"
distribution=$(api cloudfront:GetDistribution cloudfront get-distribution --id "$distribution_id")
jq -e --arg id "$origin_id" '
    .Distribution.DistributionConfig
    | .Enabled == true and .ViewerCertificate.CloudFrontDefaultCertificate == true
      and [.Origins.Items[].VpcOriginConfig.VpcOriginId] == [$id]
      and .DefaultCacheBehavior.ViewerProtocolPolicy == "https-only"
      and .DefaultCacheBehavior.CachePolicyId == "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
      and .DefaultCacheBehavior.OriginRequestPolicyId == "216adef6-5c7f-47e4-b989-5492eafa07d3"
      and (.CacheBehaviors.Quantity // 0) == 0
' <<<"$distribution" >/dev/null || stop "Distribution $distribution_id does not match the expected origin and HTTPS settings."
domain=$(jq -er '.Distribution.DomainName' <<<"$distribution")
[[ $domain =~ ^[a-z0-9]+\.cloudfront\.net$ ]] || stop "Unexpected CloudFront domain: $domain"

step 'Configuring A for its HTTPS hostname'
"${ssh_a[@]}" "bash -s -- $domain $private_ip $worker_ip" <<'REMOTE' || stop 'A setup or local HTTP checks failed. See SSM, Docker or HTTP error above.'
set -euo pipefail
domain=$1
export WEB_BIND_IP=$2
export COTRANS_WORKER_URL="http://$3:5003"
export PUBLIC_ORIGIN="https://$domain" PUBLIC_LIBRARY=0 ALLOW_SIGNUP=0
export WORKER_TOKEN_FILE="$HOME/cotrans-split/worker-token"
export COTRANS_LIBRARY_DIR="$HOME/cotrans-split/library-data"
cd "$HOME/cotrans-split/workbench"
sudo --preserve-env=WORKER_TOKEN_FILE,COTRANS_LIBRARY_DIR,PUBLIC_ORIGIN,COTRANS_WORKER_URL,WEB_BIND_IP,PUBLIC_LIBRARY,ALLOW_SIGNUP docker compose --env-file /dev/null up -d --no-build
url="http://$WEB_BIND_IP:8080"
curl --retry 12 --retry-connrefused --retry-delay 2 --max-time 5 -fsS -H "Host: $domain" "$url/health" >/dev/null
code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -H "Host: $domain" "$url/api/library/books")
[[ $code == 401 ]] || { printf 'Expected 401 from private library, got %s\n' "$code" >&2; exit 1; }
REMOTE

if $empty_a; then
    step 'Allowing CloudFront service security group to reach only A on TCP 8080'
    api ec2:AuthorizeSecurityGroupIngress ec2 authorize-security-group-ingress --group-id "$sg_a" --protocol tcp --port 8080 --source-group "$cf_sg" >/dev/null
fi
step "Waiting for CloudFront distribution $distribution_id"
deadline=$((SECONDS + 1200))
while true; do
    distribution=$(api cloudfront:GetDistribution cloudfront get-distribution --id "$distribution_id")
    [[ $(jq -er '.Distribution.Status' <<<"$distribution") == Deployed ]] && break
    [[ $SECONDS -lt $deadline ]] || stop "Distribution $distribution_id still deploying. Re-run this script to resume."
    sleep 15
done
url="https://$domain"
step 'Verifying public HTTPS and login protection'
curl --retry 8 --retry-delay 5 --max-time 15 -fsS "$url/" >/dev/null || stop "HTTPS homepage check failed at $url"
curl --max-time 15 -fsS "$url/health" | jq -e '.ready == true' >/dev/null || stop "Invalid health response at $url"
books=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 "$url/api/library/books")
translation=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 -H "Origin: $url" --data '' "$url/translate/with-form/image/stream")
[[ $books == 401 && $translation == 401 ]] || stop "Expected 401 for both protected routes. Library=$books translation=$translation."
printf 'READY %s/\n' "$url"
