rm -rf build dist *.spec
pyinstaller --noconfirm --onedir --windowed --name "TicketBot" \
  --icon="icon.icns" \
  --add-binary "webdriver/chromedriver:webdriver" \
  --add-binary "webdriver/geckodriver:webdriver" \
  --add-data "ticket_bot_config.json:." \
  --add-data "/Users/pj/Project/ticket-bot/venv/lib/python3.13/site-packages/ddddocr:ddddocr" \
  --hidden-import "PySide6" \
  ticket_bot_gui.py


