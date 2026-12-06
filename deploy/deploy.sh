#!/bin/bash
# Deploy Hatfield Camping: pull the latest code from GitHub, install dependencies, restart the app.
#
#   bash deploy/deploy.sh             deploys the latest code on GitHub
#   bash deploy/deploy.sh abc1234     deploys a specific commit or tag (use this to roll back)
#
# Your .env and .venv are never touched. Any edits made directly on the server to files that
# are in the repo WILL be overwritten, so make changes in the repo and push them first.
set -euo pipefail

APP_DIR="${APP_DIR:-/home/developer/hatfieldcamping}"
SERVICE="${SERVICE:-hatfieldcamping}"
UV="${UV:-/home/developer/.local/bin/uv}"
PORT="${PORT:-8002}"

main() {
  cd "$APP_DIR"
  [ -f .env ] || { echo "No .env in $APP_DIR. Not deploying."; exit 1; }

  PREV=$(git rev-parse --short HEAD)
  git fetch --tags --prune origin

  if [ -n "${1:-}" ]; then
    TARGET="$1"
  else
    BRANCH=$(git remote show origin | sed -n 's/.*HEAD branch: //p')
    TARGET="origin/$BRANCH"
  fi

  echo "Deploying $TARGET (currently on $PREV)..."
  git reset --hard "$TARGET"
  "$UV" sync
  sudo systemctl restart "$SERVICE"
  sleep 5

  CODE=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || true)
  if [ "$CODE" = "200" ]; then
    echo "Deployed $(git rev-parse --short HEAD). The site is answering."
    echo "To roll back:  bash deploy/deploy.sh $PREV"
  else
    echo "Deployed $(git rev-parse --short HEAD), but the app is NOT answering (got '$CODE'). Last log lines:"
    journalctl -u "$SERVICE" -n 25 --no-pager || true
    echo "To roll back:  bash deploy/deploy.sh $PREV"
    exit 1
  fi
}

# Everything runs inside main() so git can safely replace this file mid-deploy.
main "$@"
exit $?