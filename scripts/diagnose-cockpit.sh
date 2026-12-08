#!/usr/bin/env bash
# audible - diagnose a cockpit that renders but will not respond (diagnose-cockpit.cmd, for Linux)
#
# Start the cockpit first (`uv run audible serve`), then run this. It launches its OWN
# throwaway browser, drives the page over the DevTools protocol, and writes everything to
# cockpit-report.txt. It MARKS AND UNDOES a player on whatever serves the port.
#
# It launches an ISOLATED browser on purpose. Never enable remote debugging on the browser
# you actually use - that port exposes every open tab.
set -u

AUDIBLE_PORT=8080
CDP_PORT=9444
here="$(cd "$(dirname "$0")" && pwd)"
report="$here/../cockpit-report.txt"
url="http://127.0.0.1:$AUDIBLE_PORT/"

browser="$(uv run python "$here/qa_browser.py")" || exit 1
flags="$(uv run python "$here/qa_browser.py" --flags)" || exit 1

echo
echo "  audible - cockpit diagnostic"
echo "  cockpit : $url"
echo "  browser : $browser"
echo

if ! curl -s -o /dev/null "${url}healthz"; then
  echo "  [X] Nothing is serving on port $AUDIBLE_PORT."
  echo "      Start the cockpit first, then run this again."
  exit 1
fi

echo "  Launching an isolated browser..."
profile="$(mktemp -d)" || exit 1
# $flags is deliberately unquoted: one flag per word, and none contain spaces.
"$browser" --headless=new --disable-gpu --no-first-run --disable-extensions $flags \
  --remote-debugging-port="$CDP_PORT" --user-data-dir="$profile" "$url" >/dev/null 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null' EXIT

sleep 8

echo "  Driving the page..."
echo
uv run python "$here/diagnose_cockpit.py" --port "$AUDIBLE_PORT" --cdp "$CDP_PORT" \
  >"$report" 2>&1
result=$?

cat "$report"

echo
echo "  Report written to: $report"
echo
if [ "$result" -eq 0 ]; then
  echo "  The page IS interactive here. If it still will not respond for you,"
  echo "  the difference is your browser or the container - send this report."
else
  echo "  The page is NOT interactive. The errors above are the cause; send"
  echo "  this report."
fi
exit "$result"
