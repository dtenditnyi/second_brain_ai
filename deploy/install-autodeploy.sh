#!/usr/bin/env bash
# Turn on auto-deploy on the server (docs/DEPLOY.md §16). Run once, from the repo, as the
# user that runs deploy/update.sh:   bash deploy/install-autodeploy.sh
# Installs secondbrain-autodeploy.service + .timer (every 2 minutes) and makes one test run.
# Safe to run again. Turn off: sudo systemctl disable --now secondbrain-autodeploy.timer
set -Eeuo pipefail

# shellcheck source=deploy/common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
cd "$REPO_DIR"

step "1/3 checks"
[ "$(git rev-parse --abbrev-ref HEAD)" = "main" ] || fail "the checkout is not on main"
git fetch --quiet origin main || fail "git fetch does not work for $USER — fix the access to GitHub first"
docker info >/dev/null 2>&1 || fail "$USER cannot run docker without sudo (add to the docker group, log in again)"
[ -f "$REPO_DIR/.deployed_commit" ] || git rev-parse HEAD > "$REPO_DIR/.deployed_commit"
ok "git fetch and docker work for $USER; running commit $(git rev-parse --short "$(cat "$REPO_DIR/.deployed_commit")")"

step "2/3 systemd units"
for unit in secondbrain-autodeploy.service secondbrain-autodeploy.timer; do
    sed "s#__REPO_DIR__#${REPO_DIR}#g; s#__USER__#${USER}#g" "$DEPLOY_DIR/systemd/$unit" \
        | sudo tee "/etc/systemd/system/$unit" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now secondbrain-autodeploy.timer >/dev/null
ok "secondbrain-autodeploy.timer is active"

step "3/3 test run"
sudo systemctl start secondbrain-autodeploy.service
ok "the service ran: $(systemctl show -p Result --value secondbrain-autodeploy.service)"
systemctl list-timers secondbrain-autodeploy.timer --no-pager | head -n 3
echo
echo "History:  tail logs/deploy/autodeploy.log     (empty until the first new commit)"
echo "Pause:    touch .autodeploy_off                Resume: rm .autodeploy_off"
