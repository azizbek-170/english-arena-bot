import os
import sys
from pathlib import Path

# bot.config BOT_TOKEN/ADMIN_ID bo'lmasa import paytida xato beradi
os.environ.setdefault("BOT_TOKEN", "123456:TEST")
os.environ.setdefault("ADMIN_ID", "1000")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ADMIN_ID = int(os.environ["ADMIN_ID"])
