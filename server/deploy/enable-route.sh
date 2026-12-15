#!/bin/bash
set -euo pipefail

site=/etc/nginx/sites-available/ai
app=/opt/home-dubbing
backup=$app/nginx-ai.before-home-dubbing
snippet=/etc/nginx/snippets/home-dubbing.conf
origin=https://iloveputinnnn.ru
origin_curl=(curl -k -sS --max-time 7 --resolve iloveputinnnn.ru:443:127.0.0.1)
health=$(curl -fsS --max-time 5 http://127.0.0.1:18765/health)
test -n "$health"
test ! -e "$backup"
test ! -e "$snippet"
root_before=$("${origin_curl[@]}" -o /dev/null -w '%{http_code}' "$origin/")
site_before=$(sha256sum "$site")
cp -a "$site" "$backup"
candidate=$(mktemp /etc/nginx/sites-available/.home-dubbing.XXXXXXXX)
reloaded=0
site_changed=0
snippet_added=0
rollback() {
    if [ "$site_changed" = 1 ]; then
        cp -a "$backup" "$candidate"
        mv -f "$candidate" "$site"
    fi
    if [ "$snippet_added" = 1 ]; then rm -f "$snippet"; fi
    if [ "$reloaded" = 1 ]; then
        /usr/sbin/nginx -t && systemctl reload nginx
    fi
}
trap cleanup EXIT
cleanup() {
    status=$?
    if [ "$status" != 0 ]; then
        rollback
    fi
    rm -f "$candidate"
}
python3 - "$site" "$candidate" <<'PY'
from pathlib import Path
import shutil
import sys

site, candidate = map(Path, sys.argv[1:])
site_text = site.read_text()
anchor = "    listen 443 ssl; # managed by Certbot"
if site_text.count(anchor) != 1 or "/home-dubbing" in site_text:
    raise SystemExit("nginx site differs from the checked configuration")
candidate.write_text(site_text.replace(anchor, "    include /etc/nginx/snippets/home-dubbing.conf;\n\n" + anchor))
shutil.copystat(site, candidate)
PY
test "$site_before" = "$(sha256sum "$site")"
install -m 644 "$app/deploy/nginx.conf" "$snippet"
snippet_added=1
mv -f "$candidate" "$site"
site_changed=1
/usr/sbin/nginx -t
reloaded=1
systemctl reload nginx
for attempt in 1 2 3 4 5; do
    if [ "$("${origin_curl[@]}" "$origin/home-dubbing/health")" = "$health" ]; then break; fi
    sleep 1
done
test "$("${origin_curl[@]}" "$origin/home-dubbing/health")" = "$health"
test "$("${origin_curl[@]}" -o /dev/null -w '%{http_code}' "$origin/")" = "$root_before"
printf 'Nginx route verified and existing root still returns %s.\n' "$root_before"
