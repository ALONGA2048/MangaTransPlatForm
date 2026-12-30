#!/usr/bin/env bash
# Run on an existing EC2 in the two-host deployment. No infrastructure changes.
set -euo pipefail
umask 077
role=${1:?web or worker}
mode=${2:?check, claude, hymt, or rollback}
release=${3:?new staging directory}
[[ $role == worker || $role == web ]]
[[ $mode =~ ^(check|claude|hymt|rollback)$ ]]
cd "$release"
stage=$PWD
base="$HOME/cotrans-split"
if [[ $role == worker ]]; then project=cotrans-worker; dir=cotrans-update; else project=cotrans-workbench; dir=workbench; fi
svc(){ sudo docker ps -q --filter "label=com.docker.compose.project=$project" --filter "label=com.docker.compose.service=$role"; }
capture(){
  local current
  current=$(svc)
  [[ -n $current && $current != *$'\n'* ]]
  sudo docker inspect "$current" | python3 -c '
import sys, json, shlex
c=json.load(sys.stdin)[0]
def put(k,v): print("export "+k+"="+shlex.quote(v))
put("OLD_DIR",c["Config"]["Labels"]["com.docker.compose.project.working_dir"])
put("OLD_IMAGE",c["Image"])
mounts={m["Destination"]:m["Source"] for m in c["Mounts"]}
for k,v in {"/app/library-data":"COTRANS_LIBRARY_DIR","/run/secrets/cotrans-worker-token":"WORKER_TOKEN_FILE","/app/models/translators/nllb":"WORKER_MODELS_DIR","/run/secrets/cotrans.env":"CLAUDE_ENV_FILE"}.items():
    if k in mounts: put(v,mounts[k])
for s in c["Config"]["Env"]:
    k,_,v=s.partition("=")
    if k in ("PUBLIC_ORIGIN","COTRANS_WORKER_URL","ALLOW_SIGNUP","PUBLIC_LIBRARY","ENABLE_HYMT"): put(k,v)
for port,bindings in c["HostConfig"]["PortBindings"].items():
    if port in ("5003/tcp","8080/tcp"):
        put("WORKER_PRIVATE_IP" if port=="5003/tcp" else "WEB_BIND_IP",bindings[0]["HostIp"])
'
}
if [[ ! -s "$stage/previous.env" ]]; then
  [[ $mode != rollback ]]
  capture > "$stage/previous.tmp"
  mv "$stage/previous.tmp" "$stage/previous.env"
fi
source "$stage/previous.env"
[[ -f "$OLD_DIR/compose.yaml" && "$OLD_DIR" != "$stage/$dir" ]]
dc(){ sudo --preserve-env=WORKER_PRIVATE_IP,WORKER_TOKEN_FILE,WORKER_MODELS_DIR,CLAUDE_ENV_FILE,COTRANS_LIBRARY_DIR,WEB_BIND_IP,PUBLIC_ORIGIN,COTRANS_WORKER_URL,PUBLIC_LIBRARY,ALLOW_SIGNUP,ENABLE_HYMT,WORKER_RAM,HYMT_DIR docker compose --env-file /dev/null -p "$project" "$@"; }
if [[ $mode == rollback ]]; then
  cd "$OLD_DIR"
  if [[ $role == web ]]; then sudo docker image tag "$OLD_IMAGE" cotrans-workbench-web:latest; fi
  dc up -d --no-build "$role"
  if [[ $role == worker && ${ENABLE_HYMT:-0} != 1 ]]; then
    cd "$stage/$dir"; dc --profile hymt stop hymt
  fi
  exit
fi
grep -F "  $dir.tar.gz" SHA256SUMS | sha256sum -c -
if [[ ! -d $dir ]]; then tar --keep-old-files -xzf "$dir.tar.gz"; fi
cd "$dir"
export ENABLE_HYMT=0 HYMT_DIR=/opt/cotrans/hymt WORKER_RAM=6g
dc config -q
if [[ $role == worker ]]; then
  dc --profile hymt config -q
  free -h; df -h /opt /var/lib/docker
fi
[[ $mode != check ]] || exit 0
if [[ $mode == hymt ]]; then export ENABLE_HYMT=1; fi
if [[ $role == worker && $mode == hymt ]]; then
  [[ $(uname -m) == x86_64 && $(nproc) -ge 2 ]]
  kb=$(awk '/MemTotal:/{print $2}' /proc/meminfo)
  ((kb >= 7500000)) || { echo "Not enough memory"; exit 1; }
  if ((kb < 11500000)); then export WORKER_RAM=4096m; fi
  echo "03e246991a57d31fe01ac203331e032eabd327ffd0098e570411b811f6119af8  $HYMT_DIR/Hy-MT3-1.8B-Q8_0.gguf" | sudo sha256sum -c -
  dc --profile hymt up -d --wait --wait-timeout 300 hymt
  dc --profile hymt up -d worker
  for i in {1..90}; do
    if dc exec -T worker python -c 'import json,os,urllib.request as u; token=open("/run/secrets/cotrans-worker-token").read().strip(); req=u.Request("http://127.0.0.1:5003/hymt/status",headers={"X-Cotrans-Token":token}); assert json.load(u.urlopen(req,timeout=8))["ready"]' 2>/dev/null; then echo "Worker and model ready";exit 0;fi
    sleep 3
  done
  echo "Worker health failed; roll back before touching web";exit 1
elif [[ $role == worker ]]; then
  dc up -d worker
  dc --profile hymt stop hymt
else
  dc up -d --build web
fi
