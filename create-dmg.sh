# 1. 先刪除舊的 DMG 避免報錯
rm -rf TicketBot-Installer.dmg

# 2. 執行打包
create-dmg \
  --volname "TicketBot Installer" \
  --volicon "icon.icns" \
  --window-pos 200 120 \
  --window-size 600 300 \
  --icon-size 100 \
  --icon "TicketBot.app" 150 130 \
  --hide-extension "TicketBot.app" \
  --app-drop-link 450 130 \
  "TicketBot-Installer.dmg" \
  "dist/TicketBot.app"
