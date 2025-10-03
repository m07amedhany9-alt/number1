import os
import requests
import time
import re
import logging
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options

# Optional: pycountry for full country name lookup. If not installed, code will fallback.
try:
    import pycountry
except Exception:
    pycountry = None

class OTPMonitor:
    def __init__(self):
        # read from environment first (recommended)
        self.BOT_TOKEN = os.environ.get("TELEGRAM_TOKEN", "8246586497:AAGPxX4WwLa4wd7uSUxSDghwHBy0190btzY")
        self.CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "@TmArabs")

        self.LOGIN_URL = os.environ.get("LOGIN_URL", "http://51.89.99.105/NumberPanel/login")
        self.SMS_URL = os.environ.get("SMS_URL", "http://51.89.99.105/NumberPanel/client/SMSCDRStats")
        self.USERNAME = os.environ.get("PANEL_USER", "Arabs123")
        self.PASSWORD = os.environ.get("PANEL_PASS", "Arabs123")

        logging.basicConfig(level=logging.INFO,
                            format="%(asctime)s - %(levelname)s - %(message)s")
        self.logger = logging.getLogger(__name__)

        self.driver = None
        self.processed = set()

        # small fallback map for some known variants if pycountry is not available
        self.simple_country_map = {
            "Senegal": "Senegal",
            "Ivory": "Côte d'Ivoire",
            "Ivory Coast": "Côte d'Ivoire",
            "Cote": "Côte d'Ivoire",
            "Eg ypt": "Egypt"
        }

    def setup_driver(self):
        options = Options()
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--headless=new")
        options.add_argument("--disable-gpu")
        self.driver = webdriver.Chrome(options=options)
        self.driver.implicitly_wait(10)
        self.logger.info("✅ WebDriver started")

    def send_telegram(self, message_markdown):
        url = f"https://api.telegram.org/bot{self.BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": self.CHAT_ID,
            "text": message_markdown,
            "parse_mode": "Markdown",
            "disable_web_page_preview": True
        }
        try:
            resp = requests.post(url, json=payload, timeout=15)
            if resp.status_code == 200:
                self.logger.info("📨 Message sent to Telegram")
            else:
                self.logger.error(f"❌ Telegram send failed: {resp.status_code} - {resp.text}")
        except Exception as e:
            self.logger.error(f"❌ Error sending to Telegram: {e}")

    def _iso_to_flag(self, iso_code: str) -> str:
        """Convert ISO alpha-2 code to emoji flag (A -> regional indicator A)."""
        if not iso_code or len(iso_code) != 2:
            return "🌍"
        try:
            code = iso_code.upper()
            return chr(0x1F1E6 + ord(code[0]) - ord('A')) + chr(0x1F1E6 + ord(code[1]) - ord('A'))
        except Exception:
            return "🌍"

    def _country_full_and_flag(self, range_text: str) -> str:
        """Try to resolve full country name and its flag from the Range column."""
        country_raw = range_text.split("-")[0].strip()
        # try pycountry lookup (best effort)
        if pycountry:
            try:
                # lookup may accept common names or ISO codes
                country = pycountry.countries.lookup(country_raw)
                name = country.name
                flag = self._iso_to_flag(country.alpha_2)
                return f"{name} {flag}"
            except Exception:
                # try a more permissive search by partial match
                try:
                    for c in pycountry.countries:
                        if country_raw.lower() in (c.name or "").lower() or country_raw.lower() == (c.alpha_2 or "").lower() or country_raw.lower() == (getattr(c, 'alpha_3', '').lower()):
                            return f\"{c.name} {self._iso_to_flag(c.alpha_2)}\"
                except Exception:
                    pass

        # fallback to simple map or title-case the raw
        nice = self.simple_country_map.get(country_raw, country_raw.replace("_", " ").title())
        # try to get ISO from pycountry using nice name if available
        if pycountry:
            try:
                c = pycountry.countries.search_fuzzy(nice)
                if c:
                    return f\"{c[0].name} {self._iso_to_flag(c[0].alpha_2)}\"
            except Exception:
                pass

        # fallback flag guess by first two letters (not reliable but better than nothing)
        iso_guess = (country_raw[:2].upper() if len(country_raw) >= 2 else "")
        flag = self._iso_to_flag(iso_guess) if iso_guess.isalpha() else "🌍"
        return f\"{nice} {flag}\"

    def _extract_code(self, message: str) -> str:
        """Extract OTP code from message text.
        Prefer continuous 4-8 digit sequences, otherwise try to combine nearby groups like '140-557' -> '140557'.
        """
        if not message:
            return "غير موجود"
        # try continuous digits 4-8
        m = re.search(r\"\\b\\d{4,8}\\b\", message)
        if m:
            return m.group(0)
        # try patterns like 3-3 or groups of digits separated by non-digits; pick combination with 4-8 digits
        groups = re.findall(r\"\\d+\", message)
        if not groups:
            return "غير موجود"
        # pick the longest join of adjacent groups up to length 8
        best = max(groups, key=lambda x: len(x))
        # try joining first two groups
        if len(best) >= 4:
            return best[:8]
        if len(groups) >= 2:
            joined = ''.join(groups[:2])
            if 4 <= len(joined) <= 8:
                return joined
            if len(joined) > 8:
                return joined[:8]
        # fallback to longest numeric group
        return best[:8]

    def monitor_sms(self):
        self.driver.get(self.SMS_URL)
        self.logger.info(\"📡 Start monitoring SMS page...\")
        time.sleep(5)

        while True:
            try:
                rows = self.driver.find_elements(By.CSS_SELECTOR, "table tbody tr")
                for row in rows:
                    cols = row.find_elements(By.TAG_NAME, "td")
                    if len(cols) < 5:
                        continue

                    date_time = cols[0].text.strip()
                    range_text = cols[1].text.strip()
                    number = cols[2].text.strip()
                    service = cols[3].text.strip()
                    message = cols[4].text.strip()

                    uid = f\"{number}_{message[:30]}\"
                    if uid in self.processed or not message:
                        continue
                    self.processed.add(uid)

                    code = self._extract_code(message)
                    country_full_flag = self._country_full_and_flag(range_text)

                    # compose simple markdown message (no HTML, no complex styles)
                    msg = f\"\"\"🔔 *You have successfully received OTP*

📅 *Date:* {date_time}
🌍 *Country:* {country_full_flag}
📞 *Number:* `{number}`
📒 *Service:* {service}
🔑 *Code:* `{code}`

💬 *Message:*
```{message}```
\"\"\"

                    self.send_telegram(msg)

                time.sleep(5)
                try:
                    self.driver.refresh()
                except Exception:
                    pass
                self.logger.info(\"♻️ Page refreshed. Waiting...\")
                time.sleep(3)

            except Exception as e:
                self.logger.error(f\"⚠️ Error while monitoring: {e}\")
                time.sleep(5)

    def run(self):
        self.setup_driver()
        self.monitor_sms()

if __name__ == '__main__':
    print('='*40)
    print('🚀 Starting OTP Monitor')
    print('='*40)
    monitor = OTPMonitor()
    monitor.run()
