#!/usr/bin/env bash
# 将早晚双时段改造提交并推送到 GitHub（云端需提供 GITHUB_TOKEN）
set -euo pipefail
cd "$(dirname "$0")/.."

# 加载 GitHub 凭据（优先环境变量，其次仓库外私有配置）
if [ -f scripts/load_github_env.sh ]; then
  . scripts/load_github_env.sh || true
fi

# 未配置提交身份时沿用仓库最近一次提交作者，避免新沙箱 commit 失败
if [ -z "$(git config user.name)" ]; then
  git config user.name "$(git log -1 --format=%an)"
fi
if [ -z "$(git config user.email)" ]; then
  git config user.email "$(git log -1 --format=%ae)"
fi

git add -A

if git diff --cached --quiet; then
  echo "无待提交改动"
else
  git commit -m "feat(cloud): 07:00 morning + 20:00 evening 24h dedup editions; unified title YYYY年M月D日新闻早报/晚报"
fi

if [ -n "${GITHUB_TOKEN:-}" ]; then
  REMOTE="https://x-access-token:${GITHUB_TOKEN}@github.com/shanghuayi/daily-hotspot.git"
  git pull --rebase "$REMOTE" main
  git push "$REMOTE" main
  echo "已推送到 GitHub main"
else
  echo "GITHUB_TOKEN 未设置：已完成本地提交，请在有写权限的环境执行 git push origin main"
fi
