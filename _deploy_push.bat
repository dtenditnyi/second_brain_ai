@echo off
cd /d "%~dp0"
(
git checkout main
git pull --ff-only
git add ai_manager docs
git commit -m "fix: short static cache so Cloudflare does not serve old JS after deploy (B-77)"
git push origin main
git log --oneline -2 origin/main
) > _deploy_push.log 2>&1
echo DONE>> _deploy_push.log
