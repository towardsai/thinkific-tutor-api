from __future__ import annotations

import os

os.environ["THINKIFIC_LESSON_PREFETCH_ENABLED"] = "false"
os.environ["HELPER_UPSTREAM_BASE_URL"] = ""

os.environ["HELPER_ALLOWED_ORIGINS"] = (
    "https://towardsai.com,https://www.towardsai.com,"
    "https://academy.towardsai.net,https://academy.towardsai.com,https://towardsai.net,"
    "https://www.towardsai.net"
)
os.environ["HELPER_ALLOWED_HOSTS"] = (
    "towardsai.com,www.towardsai.com,academy.towardsai.net,academy.towardsai.com,"
    "towardsai.net,www.towardsai.net"
)
os.environ["HELPER_SITE_WIDE_HOSTS"] = "towardsai.com,www.towardsai.com"
