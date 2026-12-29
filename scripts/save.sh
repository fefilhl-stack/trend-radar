#!/usr/bin/env bash
# Складывает состояние, сайт и логи в ветку data одной ревизией
set -e
rm -rf /tmp/out && mkdir -p /tmp/out && cp -r state site /tmp/out/ && cp ./*.log /tmp/out/ 2>/dev/null || true
cd /tmp/out && git init -q -b data && git config user.name trend-radar && git config user.email actions@users.noreply.github.com
git add -A && git commit -qm "Данные $(date -u +'%F %H:%M') UTC"
git push -qf "https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" data
