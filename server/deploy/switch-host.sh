#!/bin/bash
set -euo pipefail

site=/etc/nginx/snippets/home-dubbing.conf
backup=/opt/home-dubbing/home-dubbing.nginx.before-ai
base=https://ai.iloveputinnnn.ru
origin_curl=(curl -sS --max-time 7 --resolve ai.iloveputinnnn.ru:443:127.0.0.1)
health=$(curl -fsS --max-time 5 http://127.0.0.1:18765/health)
root_before=$("${origin_curl[@]}" -o /dev/null -w '%{http_code}' "$base/")
test ! -e "$backup"
test "$(grep -Fc '$host != iloveputinnnn.ru' "$site")" = 2
test "$(grep -Fc '$host != ai.iloveputinnnn.ru' /opt/home-dubbing/deploy/nginx.conf)" = 2

cp -a "$site" "$backup"
candidate=$(mktemp /etc/nginx/snippets/.home-dubbing.XXXXXXXX)
trap cleanup EXIT
changed=0
reloaded=0
cleanup() {
    status=$?
    if [ "$status" != 0 ] && [ "$changed" = 1 ]; then
        cp -a "$backup" "$candidate"
        mv -f "$candidate" "$site"
        if [ "$reloaded" = 1 ]; then /usr/sbin/nginx -t && systemctl reload nginx; fi
    fi
    rm -f "$candidate"
}
install -m 644 /opt/home-dubbing/deploy/nginx.conf "$candidate"
mv -f "$candidate" "$site"
changed=1
/usr/sbin/nginx -t
reloaded=1
systemctl reload nginx
for attempt in 1 2 3 4 5; do
    if [ "$("${origin_curl[@]}" "$base/home-dubbing/health")" = "$health" ]; then break; fi
    sleep 1
done
test "$("${origin_curl[@]}" "$base/home-dubbing/health")" = "$health"
test "$("${origin_curl[@]}" -o /dev/null -w '%{http_code}' "$base/")" = "$root_before"
printf 'HTTPS origin verified for %s.\n' "$base"
