#!/usr/bin/env bash
# Auto-deploy (docs/DEPLOY.md §16): secondbrain-autodeploy.timer runs this every 2 minutes.
# It only looks at GitHub (git fetch). When origin/main has a commit that is not running yet,
# it starts deploy/update.sh (backup → build → restart → /healthz/, rollback on failure).
# No new commit → nothing happens and nothing is logged.
#   pause:   touch .autodeploy_off      resume: rm .autodeploy_off
#   history: logs/deploy/autodeploy.log (one line per event; full output in logs/deploy/update-*.log)
# A commit whose update failed is remembered in .autodeploy_failed and is not tried again:
# the server waits for the next commit (or run deploy/update.sh by hand).
set -Eeuo pipefail

# shellcheck source=deploy/common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
cd "$REPO_DIR"

branch="${AUTODEPLOY_BRANCH:-main}"
state_file="$REPO_DIR/.deployed_commit"       # written by update.sh: the commit that really runs
failed_file="$REPO_DIR/.autodeploy_failed"
history="$LOG_ROOT/autodeploy.log"
mkdir -p "$LOG_ROOT"

say() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" | tee -a "$history"; }
short() { git rev-parse --short "$1"; }

# Optional Telegram message: AUTODEPLOY_TG_TOKEN and AUTODEPLOY_TG_CHAT in .env (never printed;
# the token goes to curl through stdin, not through the command line).
notify() {
    local token chat
    token="$(env_value AUTODEPLOY_TG_TOKEN)"; chat="$(env_value AUTODEPLOY_TG_CHAT)"
    [ -n "$token" ] && [ -n "$chat" ] || return 0
    printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$token" \
        | curl -fsS -m 10 -o /dev/null -K - --data-urlencode "chat_id=$chat" --data-urlencode "text=$1" || true
}

[ -e "$REPO_DIR/.autodeploy_off" ] && exit 0

# One auto-deploy at a time, and never next to an update started by hand.
exec 9>"$REPO_DIR/.autodeploy.lock"
flock -n 9 || exit 0
if pgrep -f "deploy/update\.sh( |\$)" >/dev/null 2>&1; then exit 0; fi

[ "$(git rev-parse --abbrev-ref HEAD)" = "$branch" ] || exit 0      # someone is working in the checkout
git fetch --quiet origin "$branch" 2>/dev/null || exit 0            # no network / GitHub down: next time

target="$(git rev-parse "origin/$branch")"
running="$(cat "$state_file" 2>/dev/null || git rev-parse HEAD)"
[ "$target" = "$running" ] && exit 0
[ "$target" = "$(cat "$failed_file" 2>/dev/null || true)" ] && exit 0

if ! git merge-base --is-ancestor "$running" "$target"; then
    echo "$target" > "$failed_file"
    say "SKIP $(short "$target"): origin/$branch is not a fast-forward of the running $(short "$running") — update by hand"
    notify "⚠️ Second Brain: автодеплой пропущен — origin/$branch переписан (не fast-forward). Нужен ручной deploy/update.sh"
    exit 0
fi

subject="$(git log -1 --format=%s "$target")"
say "START $(short "$running") → $(short "$target"): $subject"
if bash "$DEPLOY_DIR/update.sh"; then
    rm -f "$failed_file"
    say "OK now running $(short HEAD)"
    notify "✅ Second Brain обновлён: $(short HEAD) $subject"
else
    git rev-parse "origin/$branch" > "$failed_file"
    say "FAILED $(short "$target") — rolled back to $(short HEAD); newest logs/deploy/update-*.log has the reason; this commit will not be retried"
    notify "❌ Second Brain: обновление до $(short "$target") не прошло, откат на $(short HEAD). Причина — в logs/deploy/update-*.log"
fi
