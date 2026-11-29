#!/usr/bin/env bash
# Rejects IP addresses, URLs other than <placeholders>/localhost/allowed public hosts, and every name listed in the
# user's forbidden.txt (next to backends.toml). Usage: check_no_endpoints.sh [files...]
# Without arguments it checks all tracked and untracked, non-ignored files of the repository.
set -uo pipefail

if [ $# -gt 0 ]; then
    files=("$@")
else
    cd "$(git rev-parse --show-toplevel)" || exit 2
    mapfile -t files < <(git ls-files -co --exclude-standard)
fi
[ ${#files[@]} -eq 0 ] && exit 0

octet='(25[0-5]|2[0-4][0-9]|1?[0-9]?[0-9])'
hex='[0-9A-Fa-f]{1,4}'
# compressed IPv6 needs >= 3 groups or a hex letter, so slices like x[1::2] pass
ip_re="\\b($octet\\.){3}$octet\\b|\\b($hex:){7}$hex\\b|\\b($hex:){2,6}:$hex\\b|\\b[0-9]*[A-Fa-f][0-9A-Fa-f]{0,3}::$hex\\b"
ip_ok='(127\.0\.0\.1|0\.0\.0\.0)$'
url_re='[A-Za-z][A-Za-z0-9+.-]*://[^][:space:]<>"`(){}'"'"'[]+'
# "..." is a placeholder host (git+https://.../repo)
url_ok='://(localhost|127\.0\.0\.1|0\.0\.0\.0|\.\.\.|([A-Za-z0-9-]+\.)*github\.com|perihub\.github\.io)([:/?#]|[.,;]?$)'

# lockfiles: version numbers look like IPs, package index URLs are public; forbidden names are still checked
code=()
for f in "${files[@]}"; do [[ $f == *.lock ]] || code+=("$f"); done
hits=$(
    [ ${#code[@]} -gt 0 ] || exit 0
    grep -HnoIE "$ip_re" -- "${code[@]}" 2>/dev/null | grep -vE "$ip_ok"
    grep -HnoIE "$url_re" -- "${code[@]}" 2>/dev/null | grep -vE "$url_ok"
)

cfg=${PERILAB_RUNNER_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/perilab-runner/backends.toml}
forbidden="$(dirname "$cfg")/forbidden.txt"
if [ -f "$forbidden" ]; then
    names=$(grep -vE '^[[:space:]]*(#|$)' "$forbidden" | sed 's/[[:space:]]*$//')
    if [ -n "$names" ]; then
        hits+=$'\n'$(grep -HnoiIF -f <(printf '%s\n' "$names") -- "${files[@]}" 2>/dev/null | sed 's/$/  (forbidden.txt)/')
    fi
fi

hits=$(printf '%s\n' "$hits" | sed '/^$/d')
if [ -n "$hits" ]; then
    echo "check_no_endpoints: endpoints or private names found (use <placeholders>):" >&2
    printf '%s\n' "$hits" >&2
    exit 1
fi
