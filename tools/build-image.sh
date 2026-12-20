#!/usr/bin/env bash
# 构建并发布 omnioffice(kwink/kwinkoffice) 官方镜像到 Docker Hub —— 默认双架构。
#
# WHY THIS EXISTS
#   fnOS 用 `docker compose up -d` 安装 .fpk。v1.0.28 起 compose 指向 Docker Hub 上的
#   预构建镜像，NAS 只拉不建（冷构建 ~9m15s，会撞 fnOS ~12.5min 升级预算：
#   安装卡在 80% 后报 "failed to upgrade ... error=10266"）。
#
# USAGE（默认 = 双架构构建 + 推送 <版本> 与 latest）
#   bash tools/build-image.sh                  # amd64 + arm64：构建并推送
#   bash tools/build-image.sh --dry-run        # 只打印将要执行的命令，不构建不推送
#   bash tools/build-image.sh --no-push        # 只构建（本地校验，不碰远端）
#   bash tools/build-image.sh --single-arch    # 单架构快速出口（默认 amd64）
#   bash tools/build-image.sh --single-arch arm64
#   bash tools/build-image.sh --tag 1.0.55     # 覆盖版本（默认读 omnioffice/manifest）
#   bash tools/build-image.sh --allow-overwrite # 允许覆盖已存在的远端 tag（默认禁止）
#   bash tools/build-image.sh --keep-intermediate # 保留本机 :<版本>-<arch> 中间镜像（默认验证通过后删）
#
# ORDER OF OPERATIONS（先打包）
#   1) powershell -ExecutionPolicy Bypass -File tools\package-fpk.ps1
#      -> 递增 omnioffice/manifest 版本并同步 compose 的 image tag
#   2) bash tools/build-image.sh
#      -> 构建/推送同版本镜像，并把 latest 指到同一个多架构 index
#   3) 安装 fpk -> NAS 拉取该版本镜像
#   tag 始终取自 manifest，镜像与 fpk 不可能漂移。
#
# ARCH NOTE（铁律 0-K）
#   默认同时构建 linux/amd64 与 linux/arm64。arm64 靠 QEMU 模拟构建（LibreOffice 在
#   构建期用 apt 装入，跨架构要跑模拟，慢但可用；2026-12-20 本机实测两架构均成功）。
#   旧的「NAS 构建 + OCI tar 回传」链路已移除：本机 buildx 双架构构建已实测可行。
#
# 为什么是「分架构 --load + CLI push + imagetools create」，而不是 buildx --push
#   实测：builder 里的 buildkit 进程连 auth.docker.io 走 IPv6，报
#   "dial tcp 4.78.139.54:443: connectex: ... actively refused it"；
#   而 CLI 侧走代理能通。所以构建与推送分开，最后由 CLI 合成 manifest list。
#
# BUILDER NOTE（2026-12-21 定稿，项目群统一）
#   · builder 固定 = fn-push（即 BUILDX_BUILDER 的默认值）。本机只保留这一个
#     docker-container builder，它同时构建 linux/amd64 + linux/arm64（QEMU）；
#     **不要再按项目或架构新建 builder**。
#   · fn-push 的 buildkitd.toml 内含 [dns] nameservers 与 [registry.'docker.io'] mirrors；
#     该配置在 `buildx create` 时**固化**，改配置只能 `buildx rm fn-push` 后按新配置重建。
#   · 构建必须带 --network host（不加会因 buildkit 容器网络质量差导致 apt 失败 exit 100）。
#   · 合成 index 且回读验证通过后，删除本机 :<版本>-amd64 / :<版本>-arm64 中间镜像
#     （这两个曾把 Docker 数据盘顶到 89.83GB，压缩后降到 17.30GB）；远端分架构 tag 保留。
#     --keep-intermediate 可跳过清理。
#
# PREREQS
#   · 本机已 docker login（凭据在 Docker 凭据助手，脚本不接触任何口令）
#   · 能访问 registry-1.docker.io 的代理：PUSH_PROXY 或 HTTP_PROXY/HTTPS_PROXY
#     （直连被 SNI 阻断；Clash Verge 默认 7897）
#   · arm64 需要 QEMU：Docker Desktop 自带；Linux 主机可执行
#     docker run --privileged --rm tonistiigi/binfmt --install arm64
#   · 可选环境变量：OO_IMAGE / OO_CONTEXT / OO_DOCKERFILE / BUILD_NETWORK /
#     BUILDX_BUILDER / BASE_IMAGE

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

IMAGE="${OO_IMAGE:-kwink/kwinkoffice}"
CONTEXT="${OO_CONTEXT:-omnioffice/app}"
DOCKERFILE="${OO_DOCKERFILE:-docker/Dockerfile.api}"
BASE="${BASE_IMAGE:-python:3.12-slim}"
BUILD_NETWORK="${BUILD_NETWORK:-host}"
BUILDX_BUILDER="${BUILDX_BUILDER:-fn-push}"
PUSH_PROXY="${PUSH_PROXY:-${HTTPS_PROXY:-${HTTP_PROXY:-}}}"

ARCHES="amd64 arm64"
SINGLE=""
TAG="${OO_TAG:-}"
DO_PUSH=1
DRY_RUN=0
ALLOW_OVERWRITE=0
KEEP_INTERMEDIATE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --push) DO_PUSH=1 ;;
    --no-push) DO_PUSH=0 ;;
    --single-arch)
      SINGLE="amd64"
      case "${2:-}" in amd64|arm64) SINGLE="$2"; shift ;; esac ;;
    --arch) ARCHES="${2:-}"; shift ;;
    --tag) TAG="${2:-}"; shift ;;
    --image) IMAGE="${2:-}"; shift ;;
    --allow-overwrite) ALLOW_OVERWRITE=1 ;;
    --keep-intermediate) KEEP_INTERMEDIATE=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help) awk 'NR>1 && /^set -euo pipefail/ {exit} NR>1' "$0"; exit 0 ;;
    *) echo "unknown arg: $1" >&2; exit 1 ;;
  esac
  shift
done

if [ -n "$SINGLE" ]; then ARCHES="$SINGLE"; fi

# ---- 小工具 ----
STEP=0
step() { STEP=$((STEP + 1)); printf '\n[%d] %s\n' "$STEP" "$*"; }
say() { printf '    %s\n' "$*"; }
die() { printf '\n✗ %s\n' "$*" >&2; exit 1; }

# run <描述> <命令...>：打印实际执行的命令；失败立即非零退出（绝不继续合成）
run() {
  local desc="$1"; shift
  printf '    $ %s\n' "$*"
  if [ "$DRY_RUN" = "1" ]; then say "(dry-run：跳过执行)"; return 0; fi
  local rc=0
  "$@" || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '    ✗ %s —— 退出码 %d\n' "$desc" "$rc" >&2
    exit "$rc"
  fi
  printf '    ✓ %s\n' "$desc"
}

index_digest() {
  docker buildx imagetools inspect "$1" 2>/dev/null | sed -n 's/^Digest:[[:space:]]*//p' | head -n1
}

arch_digest() {
  docker buildx imagetools inspect "$1" 2>/dev/null | awk -v want="linux/$2" '
    /^  Name:/ { name=$2 }
    /^  Platform:/ { if ($2 == want) { sub(/.*@/, "", name); print name; exit } }'
}

# ---- 版本 tag：唯一来源 = omnioffice/manifest ----
if [ -z "$TAG" ]; then
  TAG="$(sed -n 's/^version=//p' omnioffice/manifest | tr -d '[:space:]')"
fi
if ! [[ "$TAG" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  die "tag '$TAG' 不是 x.y.z（来源：omnioffice/manifest）"
fi

# compose 必须指向同一版本，否则 NAS 拉到的镜像比 fpk 旧
COMPOSE="$ROOT/omnioffice/app/docker/docker-compose.yaml"
COMPOSE_TAG="$(sed -n 's/.*image: kwink\/kwinkoffice:\${APP_VERSION:-\([0-9.]*\)}.*/\1/p' "$COMPOSE" | head -n1)"
if [ "$COMPOSE_TAG" != "$TAG" ]; then
  printf 'ERROR: compose 里的镜像 tag（%s）≠ manifest 版本（%s）\n' "$COMPOSE_TAG" "$TAG" >&2
  printf '       先跑 tools\\package-fpk.ps1（它同时改 manifest 与 compose），再来构建。\n' >&2
  exit 1
fi

echo "==> image : $IMAGE:$TAG  (+ latest)"
echo "==> arches: $ARCHES"

# ---- 1. 预检 ----
step "预检（docker / 架构支持 / 构建产物）"
if [ "$DRY_RUN" = "1" ]; then say "dry-run：跳过 docker 与 arm64 模拟能力检查"; fi
command -v docker >/dev/null 2>&1 || die "找不到 docker 命令"
if [ "$DRY_RUN" != "1" ]; then
  docker info >/dev/null 2>&1 || die "Docker 守护进程不可用，请先启动 Docker Desktop"
  PLATFORMS="$(docker buildx inspect ${BUILDX_BUILDER:+$BUILDX_BUILDER} 2>/dev/null | sed -n 's/^Platforms:[[:space:]]*//p' | head -n1)"
  say "builder 支持：$PLATFORMS"
  for a in $ARCHES; do
    case "$PLATFORMS" in
      *"linux/$a"*) ;;
      *) die "当前 builder 不支持 linux/$a。装 QEMU（docker run --privileged --rm tonistiigi/binfmt --install $a）或改用 --single-arch" ;;
    esac
  done
fi
[ -f "$CONTEXT/server/public/index.html" ] || die "缺少 $CONTEXT/server/public/index.html —— 先构建前端"

if [ -n "$PUSH_PROXY" ]; then export HTTP_PROXY="$PUSH_PROXY" HTTPS_PROXY="$PUSH_PROXY"; fi

# ---- 2. 已发布版本禁止覆盖 ----
if [ "$DO_PUSH" = "1" ]; then
  step "检查远端 tag 是否已被占用（已发布版本禁止覆盖）"
  if [ "$DRY_RUN" = "1" ]; then
    say "将执行：docker manifest inspect $IMAGE:$TAG"
  elif docker manifest inspect "$IMAGE:$TAG" >/dev/null 2>&1; then
    if [ "$ALLOW_OVERWRITE" = "1" ]; then
      say "⚠️ $IMAGE:$TAG 已存在，--allow-overwrite 生效 —— 将覆盖"
    else
      die "$IMAGE:$TAG 已存在于远端。已发布版本禁止覆盖：请递增 manifest 版本，或显式加 --allow-overwrite"
    fi
  else
    say "$IMAGE:$TAG 尚未占用"
  fi
fi

# ---- 3. 分架构构建（--load：镜像留在本机，推送交给 CLI） ----
for a in $ARCHES; do
  step "[$a] 构建 $IMAGE:$TAG-$a"
  B=(buildx build)
  [ -n "$BUILDX_BUILDER" ] && B+=(--builder "$BUILDX_BUILDER")
  B+=(--platform "linux/$a" --network "$BUILD_NETWORK" -f "$DOCKERFILE"
      --build-arg "BASE_IMAGE=$BASE" -t "$IMAGE:$TAG-$a" --load "$CONTEXT")
  run "[$a] 构建" docker "${B[@]}"
done

if [ "$DO_PUSH" != "1" ]; then
  step "完成（--no-push：只构建，未推送）"
  for a in $ARCHES; do say "本地镜像：$IMAGE:$TAG-$a"; done
  exit 0
fi

if [ -z "$PUSH_PROXY" ] && [ "$DRY_RUN" != "1" ]; then
  die "没有可用代理：registry-1.docker.io 直连被 SNI 阻断。设置 PUSH_PROXY（如 http://127.0.0.1:7897）或 HTTP_PROXY/HTTPS_PROXY"
fi

# ---- 4. 逐个推分架构 tag（哪个架构失败就停，绝不合成本地假象） ----
for a in $ARCHES; do
  step "[$a] 推送 $IMAGE:$TAG-$a"
  printf '    $ docker push %s\n' "$IMAGE:$TAG-$a"
  if [ "$DRY_RUN" = "1" ]; then say "(dry-run：跳过执行)"; continue; fi
  rc=0
  out="$(docker push "$IMAGE:$TAG-$a" 2>&1)" || rc=$?
  printf '%s\n' "$out"
  [ "$rc" -eq 0 ] || die "架构 $a 推送失败（退出码 $rc）—— 不进合并步骤，latest 不会被指向残缺镜像"
  say "[$a] 已推送"
done

# ---- 5. 合成版本 tag 与 latest（同一 index，digest 必然一致） ----
step "合成多架构 manifest：$IMAGE:$TAG 与 $IMAGE:latest"
REFS=()
for a in $ARCHES; do REFS+=("$IMAGE:$TAG-$a"); done
B=(buildx imagetools create -t "$IMAGE:$TAG" -t "$IMAGE:latest" "${REFS[@]}")
run "合成 manifest（$ARCHES）" docker "${B[@]}"

# ---- 6. 回读验证（不看命令有没有报错，看远端真实架构列表与 digest） ----
step "回读验证（docker manifest inspect / imagetools inspect）"
if [ "$DRY_RUN" = "1" ]; then
  say "将执行：docker manifest inspect $IMAGE:$TAG"
else
  PLATS="$(docker manifest inspect "$IMAGE:$TAG" 2>/dev/null \
    | grep -o '"architecture": *"[a-z0-9]*"' | sed 's/.*"\([a-z0-9]*\)"$/\1/' | sort -u | tr '\n' ' ')"
  say "远端架构：$PLATS"
  for a in $ARCHES; do
    case " $PLATS " in *" $a "*) ;; *) die "回读缺少 linux/$a（远端实际：$PLATS）" ;; esac
  done
  DV="$(index_digest "$IMAGE:$TAG")"
  DL="$(index_digest "$IMAGE:latest")"
  say "index digest  $TAG : $DV"
  say "index digest latest: $DL"
  [ -n "$DV" ] && [ "$DV" = "$DL" ] || die "版本 tag 与 latest 的 digest 不一致（$DV / $DL）"
  for a in $ARCHES; do say "  linux/$a digest: $(arch_digest "$IMAGE:$TAG" "$a")"; done
fi

# ---- 7. 清理本地中间镜像（必须在合成 index 与回读验证之后；远端分架构 tag 不动） ----
if [ "$KEEP_INTERMEDIATE" = "1" ]; then
  step "保留本地中间镜像（--keep-intermediate）"
  for a in $ARCHES; do say "保留：$IMAGE:$TAG-$a"; done
else
  step "清理本地中间镜像（只删本机 $IMAGE:$TAG-<arch>）"
  for a in $ARCHES; do
    REF="$IMAGE:$TAG-$a"
    if [ "$DRY_RUN" = "1" ]; then
      say "存在才删：docker rmi $REF"
    elif docker image inspect "$REF" >/dev/null 2>&1; then
      if docker rmi "$REF" >/dev/null 2>&1; then say "已删除本地：$REF"; else say "⚠️ 删除失败（不中断，稍后手工 docker rmi）：$REF"; fi
    else
      say "跳过（本机无此镜像）：$REF"
    fi
  done
fi

# ---- 8. 完成 ----
step "完成"
say "已发布：$IMAGE:$TAG 与 $IMAGE:latest（$ARCHES）"
say "拉取：docker pull $IMAGE:$TAG"
say "复核：docker manifest inspect $IMAGE:$TAG"
