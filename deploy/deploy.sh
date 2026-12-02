#!/usr/bin/env bash
# deploy/deploy.sh - deploy the backend on the EC2 server with one command.
#
#   sudo bash /opt/hrms/app/deploy/deploy.sh          (add --yes to skip the SQL question)
#
# What it does, in order:
#   1. pulls the newest code (fast-forward only) as the owner of the app folder
#   2. installs packages when requirements-prod.txt changed
#   3. lists new or changed sql/*.sql files and asks whether they were run in Supabase
#   4. restarts the service, waits for /health, and checks /version shows the commit it just pulled
#   5. on a failure prints the end of the log and the exact command to go back
# It never edits .env, never runs SQL, and never prints a setting value.
# The very first time, pull once by hand (git pull origin main), because this file is part of that pull.
#
# Settings (all optional, the defaults match the server): APP_DIR, VENV_DIR, SERVICE, BRANCH, GIT_REMOTE,
# SERVER_URL, WAIT_SECONDS, LOG_FILE, ENV_FILE.

set -uo pipefail

APP_DIR=${APP_DIR:-/opt/hrms/app}
VENV_DIR=${VENV_DIR:-/opt/hrms/venv}
SERVICE=${SERVICE:-hrms}
BRANCH=${BRANCH:-main}
SERVER_URL=${SERVER_URL:-http://127.0.0.1:8000}
WAIT_SECONDS=${WAIT_SECONDS:-30}
LOG_FILE=${LOG_FILE:-/var/log/hrms-deploy.log}
ENV_FILE=${ENV_FILE:-$APP_DIR/.env}

OWNER=""
FROM_COMMIT=""
TO_COMMIT=""

say() { printf '%s\n' "$*"; }

write_log() {
    # One line per deploy: time, who ran it, from -> to, result. A log that cannot be written never stops a deploy.
    printf '%s  %s  %s -> %s  %s\n' "$(date '+%Y-%m-%d %H:%M:%S %Z')" "${SUDO_USER:-$(id -un)}" \
        "${FROM_COMMIT:0:7}" "${TO_COMMIT:0:7}" "$1" >> "$LOG_FILE" 2>/dev/null || true
}

die() {
    say "ERROR: $*" >&2
    write_log "stopped: $*"
    exit 1
}

as_owner() {
    # Run a command as the owner of the app folder (git refuses to work in a folder owned by someone else).
    if [ "$(id -un)" = "$OWNER" ]; then "$@"; else sudo -u "$OWNER" "$@"; fi
}

git_in_app() { as_owner git --no-pager -C "$APP_DIR" "$@"; }

usage() {
    say "Usage: sudo bash deploy/deploy.sh [--yes]"
    say "  --yes   do not ask about new SQL files (use it after you ran them)"
}

find_remote() {
    # The server's remote is not called Internal-Docs-RAG (that is only the name on the PC), so find it by its address.
    if [ -n "${GIT_REMOTE:-}" ]; then say "$GIT_REMOTE"; return; fi
    local name url
    for name in $(git_in_app remote); do
        url=$(git_in_app remote get-url "$name" 2>/dev/null)
        case "$url" in *Internal-Docs---RAG*) say "$name"; return ;; esac
    done
    git_in_app remote | head -n 1
}

running_commit() {
    # The commit the running server says it started from, or nothing when it does not answer.
    curl -fsS --max-time 3 "$SERVER_URL/version" 2>/dev/null | sed -n 's/.*"commit" *: *"\([^"]*\)".*/\1/p'
}

names_in() {
    # Setting names (never values) from a file read on stdin: lines like NAME=..., comments ignored.
    sed -n 's/^[[:space:]]*\([A-Z][A-Z0-9_]*\)=.*/\1/p' | sort -u
}

report_new_settings() {
    # Setting names that this release added to .env.example and that the server .env does not have yet.
    [ -f "$ENV_FILE" ] || return 0
    local added missing
    added=$(comm -13 <(git_in_app show "$FROM_COMMIT:.env.example" 2>/dev/null | names_in) \
                     <(git_in_app show "$TO_COMMIT:.env.example" 2>/dev/null | names_in))
    [ -n "$added" ] || return 0
    missing=$(comm -23 <(printf '%s\n' "$added") <(names_in < "$ENV_FILE"))
    if [ -n "$missing" ]; then
        say ""
        say "This release added settings that your .env does not have:"
        printf '  %s\n' $missing
        say "Add them (sudo -u $OWNER nano $ENV_FILE) before you restart, or the service may not start."
    fi
}

fail_and_explain() {
    say "" >&2
    say "ERROR: $1" >&2
    say "" >&2
    say "Last lines of the log:" >&2
    journalctl -u "$SERVICE" -n 30 --no-pager >&2 2>/dev/null || true
    say "" >&2
    say "To go back to the version before this deploy:" >&2
    say "  sudo -u $OWNER git -C $APP_DIR reset --hard $FROM_COMMIT" >&2
    say "  sudo systemctl restart $SERVICE" >&2
    write_log "FAILED: $1"
    exit 1
}

main() {
    local assume_yes=0 argument
    for argument in "$@"; do
        case "$argument" in
            --yes) assume_yes=1 ;;
            -h|--help) usage; exit 0 ;;
            *) usage >&2; exit 2 ;;
        esac
    done

    [ "$(id -u)" -eq 0 ] || { say "ERROR: run it with sudo: sudo bash $0" >&2; exit 1; }
    [ -d "$APP_DIR/.git" ] || { say "ERROR: $APP_DIR is not a git folder" >&2; exit 1; }
    OWNER=$(stat -c %U "$APP_DIR")

    local remote
    remote=$(find_remote)
    [ -n "$remote" ] || die "the app folder has no git remote"

    FROM_COMMIT=$(git_in_app rev-parse HEAD) || die "cannot read the current commit"
    TO_COMMIT=$FROM_COMMIT

    if [ -n "$(git_in_app status --porcelain --untracked-files=no)" ]; then
        die "files in $APP_DIR were changed by hand. The server copy is only a deploy copy: sudo -u $OWNER git -C $APP_DIR reset --hard HEAD, then run this again"
    fi

    say "Fetching $remote/$BRANCH ..."
    git_in_app fetch "$remote" "$BRANCH" || die "git fetch failed (is the repository reachable?)"
    local newest running
    newest=$(git_in_app rev-parse FETCH_HEAD)
    running=$(running_commit)

    if [ "$newest" = "$FROM_COMMIT" ] && [ "$running" = "$(git_in_app rev-parse --short HEAD)" ]; then
        say "Already up to date at ${FROM_COMMIT:0:7}, and the server is running it. Nothing to deploy."
        exit 0
    fi

    if [ "$newest" != "$FROM_COMMIT" ]; then
        git_in_app merge --ff-only FETCH_HEAD >/dev/null 2>&1 \
            || die "the server copy cannot be fast-forwarded to $remote/$BRANCH (it has commits of its own)"
        TO_COMMIT=$(git_in_app rev-parse HEAD)
        say "Pulled ${FROM_COMMIT:0:7} -> ${TO_COMMIT:0:7}:"
        git_in_app log --oneline --max-count=15 "$FROM_COMMIT..$TO_COMMIT" | sed 's/^/  /'
    else
        say "The code on disk is already ${FROM_COMMIT:0:7} but the server is running ${running:-nothing it can read}. Restarting."
    fi

    local changed
    changed=$(git_in_app diff --name-only "$FROM_COMMIT" "$TO_COMMIT")

    if grep -qx 'deploy/deploy.sh' <<< "$changed"; then
        say "Note: this deploy script itself changed in this release. This run used the old copy; the next run uses the new one."
    fi

    if grep -qx 'requirements-prod.txt' <<< "$changed"; then
        say ""
        say "requirements-prod.txt changed. Installing packages ..."
        (cd "$APP_DIR" && as_owner "$VENV_DIR/bin/pip" install -r requirements-prod.txt) \
            || die "pip install failed. The new code is on disk but the server still runs the old code"
    fi

    report_new_settings

    local new_sql
    new_sql=$(git_in_app diff --name-only --diff-filter=AM "$FROM_COMMIT" "$TO_COMMIT" -- 'sql/*.sql')
    if [ -n "$new_sql" ] && [ "$assume_yes" -eq 0 ]; then
        say ""
        say "New or changed SQL files in this release (run them in the Supabase SQL editor, in number order):"
        printf '  %s\n' $new_sql
        local answer=""
        read -r -p "Have you run them? Restart now? [y/N] " answer || true
        case "$answer" in
            y|Y|yes|YES) ;;
            *)
                say ""
                say "Stopped before the restart. The new code is on disk, the server still runs the old code."
                say "Run the SQL, then run this script again: it will see the code is current and restart."
                write_log "stopped at the SQL question"
                exit 3
                ;;
        esac
    fi

    say ""
    say "Restarting $SERVICE ..."
    systemctl daemon-reload
    systemctl restart "$SERVICE" || fail_and_explain "systemctl restart $SERVICE failed"

    local waited=0
    until curl -fsS --max-time 2 "$SERVER_URL/health" >/dev/null 2>&1; do
        waited=$((waited + 1))
        [ "$waited" -lt "$WAIT_SECONDS" ] || fail_and_explain "the server did not answer /health within $WAIT_SECONDS seconds"
        sleep 1
    done

    local expected live
    expected=$(git_in_app rev-parse --short HEAD)
    live=$(running_commit)
    if [ -z "$live" ]; then
        fail_and_explain "/health is ok but /version gave no answer (is this build older than the version endpoint?)"
    elif [ "$live" = "unknown" ]; then
        say "Warning: the server is up but cannot read its own git commit (the service user may not own the folder)."
    elif [ "$live" != "$expected" ]; then
        fail_and_explain "the server is up but runs $live, not the commit just pulled ($expected)"
    fi

    say ""
    say "Deployed ${FROM_COMMIT:0:7} -> ${TO_COMMIT:0:7}. The server is live and /version shows ${live:-$expected}."
    write_log "ok"
}

main "$@"
exit $?
