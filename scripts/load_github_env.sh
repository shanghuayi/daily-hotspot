#!/usr/bin/env bash
# 安全加载 GitHub 凭据：优先读取任务环境变量，其次读取仓库外私有配置 ~/.config/hotspot-news.env
# 严禁把 GITHUB_TOKEN 明文写入本仓库（shanghuayi/daily-hotspot 为 Public 仓库）
set -u

if [ -z "${GITHUB_TOKEN:-}" ] && [ -f "${HOME}/.config/hotspot-news.env" ]; then
  # shellcheck disable=SC1091
  . "${HOME}/.config/hotspot-news.env"
fi

export GITHUB_REPO="${GITHUB_REPO:-shanghuayi/daily-hotspot}"
export GITHUB_BRANCH="${GITHUB_BRANCH:-main}"

if [ -z "${GITHUB_TOKEN:-}" ]; then
  echo "ERROR: GITHUB_TOKEN 未配置。请在云端任务的私有配置中注入，或写入 ~/.config/hotspot-news.env（chmod 600），切勿写入仓库文件。" >&2
  return 1 2>/dev/null || exit 1
fi

echo "GITHUB_ENV_READY repo=${GITHUB_REPO} branch=${GITHUB_BRANCH} token=***"
