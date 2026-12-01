#!/bin/sh
set -eu

start_display() {
  Xvfb :99 -screen 0 1280x800x24 -nolisten tcp >/dev/null 2>&1 &
  export DISPLAY=:99
  export CHROME_ARGS="$CHROME_ARGS --window-position=0,0 --window-size=1280,800"
  sleep 1
}

case "${1:-serve}" in
  serve)
    # Default: Chrome with a window on a virtual display. CloudFront answered
    # 403 "Request blocked" to headless Chrome from the container.
    export HEADLESS="${HEADLESS:-0}" LOGIN_TIMEOUT="${LOGIN_TIMEOUT:-15}"
    [ "$HEADLESS" = "0" ] && start_display
    exec python -m chat_deepseek_api.server serve
    ;;
  login)
    : "${VNC_PASSWORD:?missing VNC_PASSWORD in .env.docker}"
    # File in tmpfs so the password does not show up in `ps`.
    printf '%s\n' "$VNC_PASSWORD" > /tmp/vncpass
    start_display
    x11vnc -display :99 -localhost -forever -shared -quiet -passwdfile /tmp/vncpass >/dev/null 2>&1 &
    websockify --web /usr/share/novnc 6080 localhost:5900 >/dev/null 2>&1 &
    echo "noVNC at http://localhost:6080/vnc.html"
    exec python -m chat_deepseek_api.server login
    ;;
  test)
    exec python /tests/test_server.py
    ;;
  *)
    echo "usage: serve | login | test" >&2
    exit 2
    ;;
esac
