#!/bin/sh
# Starts as root only to choose the user, then drops to it: the app itself never runs as root.
# On Linux, the bind-mounted data/ belongs to whoever cloned the repo, so run as that user: the
# container can write runs/ and data/, and what it writes stays theirs. A runs/ folder that Docker
# created for the mount is empty and root's; it is handed to the same user. Docker Desktop (Windows,
# macOS) shows mounts as root; then the image's own user, 10001, is used.
set -eu
if [ "$(id -u)" != 0 ]; then exec "$@"; fi  # started with --user: already not root
uid=$(stat -c %u /app/data 2>/dev/null || echo 0)
gid=$(stat -c %g /app/data 2>/dev/null || echo 0)
if [ "$uid" = 0 ] || [ "$gid" = 0 ]; then uid=10001; gid=10001; fi
for dir in /app/runs /app/data; do
  mkdir -p "$dir"
  if [ "$(stat -c %u "$dir")" = 0 ] && [ -z "$(ls -A "$dir")" ]; then
    chown "$uid:$gid" "$dir" 2>/dev/null || true
  fi
done
export HOME=/tmp
exec setpriv --reuid="$uid" --regid="$gid" --clear-groups -- "$@"
