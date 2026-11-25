#!/bin/bash
# Встановлення QA-агента на Mac. Запуск:  cd ~/qa-agent && bash install.sh
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
LABEL="com.qa-agent.watcher"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
cd "$ROOT"

echo "== QA-агент: встановлення =="

# 1. Перевірка залежностей
PY="$(command -v python3 || true)"
[ -z "$PY" ] && { echo "❌ Немає python3. Встанови: xcode-select --install"; exit 1; }
NPX="$(command -v npx || true)"
[ -z "$NPX" ] && { echo "❌ Немає Node.js. Встанови: brew install node (або з nodejs.org) і запусти install.sh ще раз"; exit 1; }
CLAUDE="$(command -v claude || true)"
[ -z "$CLAUDE" ] && [ -x "$HOME/.claude/local/claude" ] && CLAUDE="$HOME/.claude/local/claude"
[ -z "$CLAUDE" ] && { echo "❌ Немає Claude Code. Встанови його (docs.claude.com → Claude Code), запусти 'claude' і залогінься своєю підпискою."; exit 1; }
echo "✅ python3: $PY"; echo "✅ npx: $NPX"; echo "✅ claude: $CLAUDE"

# 2. Браузер для тестів
if [ -d "/Applications/Google Chrome.app" ]; then
  BROWSER="chrome"; echo "✅ Тести йтимуть у Google Chrome (окремий профіль, твої вкладки не зачіпаються)"
else
  BROWSER="chromium"; echo "… Chrome не знайдено — встановлюю Chromium для Playwright"
  npx -y playwright@latest install chromium
fi
echo "… Завантажую Playwright MCP (один раз)"
npx -y @playwright/mcp@0.0.85 --help >/dev/null 2>&1 || true

# 3. Конфіг
mkdir -p logs projects
if [ ! -f config.json ]; then
  cp config.example.json config.json
  "$PY" - "$BROWSER" "$CLAUDE" <<'EOF'
import json, sys
p = "config.json"; c = json.load(open(p, encoding="utf-8"))
c["browser"] = sys.argv[1]; c["claude_path"] = sys.argv[2]
json.dump(c, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
EOF
  chmod 600 config.json
  echo "📝 Створено config.json — заповни його (відкриваю в TextEdit)."
  open -e config.json || true
fi

# 4. Команда qa
chmod +x bin/qa tools/*.py
mkdir -p "$HOME/.local/bin"
printf '#!/bin/bash\nexec "%s/bin/qa" "$@"\n' "$ROOT" > "$HOME/.local/bin/qa"
chmod +x "$HOME/.local/bin/qa"
if ! grep -q '.local/bin' "$HOME/.zshrc" 2>/dev/null; then
  echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.zshrc"
fi

# 5. Автозапуск (launchd)
NODE_DIR="$(dirname "$NPX")"; CLAUDE_DIR="$(dirname "$CLAUDE")"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$ROOT/tools/watcher.py</string></array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$CLAUDE_DIR:$NODE_DIR:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    <key>HOME</key><string>$HOME</string>
    <key>PYTHONUNBUFFERED</key><string>1</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>60</integer>
  <key>StandardOutPath</key><string>$ROOT/logs/watcher.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/watcher.log</string>
</dict></plist>
EOF
echo "✅ Автозапуск налаштовано: $PLIST"

# 6. Іконка в верхній панелі (menu bar) — окремий venv з rumps
MB_LABEL="com.qa-agent.menubar"
MB_PLIST="$HOME/Library/LaunchAgents/$MB_LABEL.plist"
if "$PY" -m venv "$ROOT/.venv" && "$ROOT/.venv/bin/pip" install --quiet rumps; then
  cat > "$MB_PLIST" <<EOF2
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$MB_LABEL</string>
  <key>ProgramArguments</key><array><string>$ROOT/.venv/bin/python</string><string>$ROOT/tools/menubar.py</string></array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$ROOT/logs/menubar.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/menubar.log</string>
</dict></plist>
EOF2
  launchctl bootout "gui/$(id -u)/$MB_LABEL" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$MB_PLIST" 2>/dev/null || true
  echo "✅ Іконка QA в верхній панелі: 🟢 працює · 🔄 іде перевірка · ⚪️ зупинено"
else
  echo "⚠️ Не вдалося поставити rumps — іконки в меню не буде (решта працює)"
fi

cat <<EOF

== Залишилось 3 кроки ==
1) Заповни config.json (GitLab-токен, Telegram-бот, проєкти). Дізнатись chat id:
     напиши своєму боту /start, потім:  $ROOT/bin/qa chat-id
2) Перевір налаштування:              $ROOT/bin/qa doctor
3) Запусти спостерігача:              $ROOT/bin/qa start

Після цього відкрий новий Термінал — команда 'qa' буде доступна всюди.
EOF
