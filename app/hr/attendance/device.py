"""
hr/attendance/device.py - what kind of device a check-in or check-out came from.

read_device_info(headers) looks at the request headers and returns ONE dictionary (it is saved as JSON in the
attendance columns check_in_device and check_out_device). No web code and no database here, so it is easy to test.

What is read:
    User-Agent         the browser's own description of itself (always sent; the person can fake it)
    Sec-CH-UA          the browser brand and major version (Chrome, Edge ... send it by default)
    Sec-CH-UA-Mobile   "?1" on a phone, "?0" otherwise
    Sec-CH-UA-Platform the system name, for example "Android" or "Windows"

What comes out (version 1):
    {"v": 1, "type": "android", "os": "Android", "browser": "Chrome", "browser_version": "131", "is_mobile": True,
     "hints": {"mobile": "?1", "platform": "\"Android\""}, "user_agent": "Mozilla/5.0 (Linux; Android 10; K) ..."}

    type   "android", "ios", "web" (Windows, macOS, Linux, ChromeOS and anything else) or "unknown" (no User-Agent at all)
    os, browser, browser_version, is_mobile   None when it could not be told. browser_version is the major number only.
    hints  only the client hints that were really sent; the key is left out when there are none
    user_agent  the raw header (cut at 400 characters), so a row can be read again later with a better parser

How to change it later: add a key here and raise DEVICE_INFO_VERSION. The database column is jsonb, so no SQL change is
needed, and old rows keep working because everything that reads them must use .get(). Never rely on a key being there.

Limits to know: Chrome hides the exact Android version and the phone model ("Android 10; K"), Chrome's "Desktop site" option
and an iPad that sends a Mac-style header both look like "web", and anybody can send a made-up User-Agent. It is a
good signal, not a proof.
"""
import re

DEVICE_INFO_VERSION = 1
MAXIMUM_USER_AGENT_LENGTH = 400
MAXIMUM_HINT_LENGTH = 200

DEVICE_ANDROID = "android"
DEVICE_IOS = "ios"
DEVICE_WEB = "web"
DEVICE_UNKNOWN = "unknown"

# Order matters: Edge, Opera and Samsung Internet all also say "Chrome", and Chrome also says "Safari".
BROWSER_PATTERNS = (
    ("Edge", re.compile(r"\b(?:Edg|EdgA|EdgiOS)/(\d+)")),
    ("Opera", re.compile(r"\b(?:OPR|OPiOS)/(\d+)")),
    ("Samsung Internet", re.compile(r"\bSamsungBrowser/(\d+)")),
    ("Firefox", re.compile(r"\b(?:Firefox|FxiOS)/(\d+)")),
    ("Chrome", re.compile(r"\b(?:Chrome|CriOS)/(\d+)")),
    ("Safari", re.compile(r"\bVersion/(\d+)[^ ]* (?:Mobile/\S+ )?Safari/")),
)

# (text to look for in the User-Agent, name). The first one found wins, so Android comes before Linux.
OPERATING_SYSTEMS = (
    ("Android", "Android"),
    ("iPhone", "iOS"),
    ("iPad", "iOS"),
    ("iPod", "iOS"),
    ("Windows", "Windows"),
    ("CrOS", "ChromeOS"),
    ("Macintosh", "macOS"),
    ("Mac OS X", "macOS"),
    ("Linux", "Linux"),
    ("X11", "Linux"),
)

CLIENT_HINT_HEADERS = (("mobile", "sec-ch-ua-mobile"), ("platform", "sec-ch-ua-platform"), ("ua", "sec-ch-ua"))


def find_operating_system(user_agent, platform_hint):
    for text, name in OPERATING_SYSTEMS:
        if text in user_agent:
            return name
    # No clue in the User-Agent: the platform hint is quoted, for example "Android".
    hint = platform_hint.strip().strip('"').lower()
    return {"android": "Android", "ios": "iOS", "windows": "Windows", "macos": "macOS", "linux": "Linux", "chrome os": "ChromeOS"}.get(hint)


def find_browser(user_agent):
    for name, pattern in BROWSER_PATTERNS:
        match = pattern.search(user_agent)
        if match:
            return name, match.group(1)
    return None, None


def find_is_mobile(user_agent, mobile_hint):
    if mobile_hint.strip() in ("?1", "?0"):
        return mobile_hint.strip() == "?1"
    if user_agent:
        return "Mobi" in user_agent            # "Mobile" on phones; most Android tablets and every desktop do not have it
    return None


def read_device_info(headers):
    """headers: anything with .get(name) that ignores the letter case (request.headers of FastAPI does). Never raises."""
    user_agent = (headers.get("user-agent") or "")[:MAXIMUM_USER_AGENT_LENGTH]
    hints = {}
    for key, header_name in CLIENT_HINT_HEADERS:
        value = (headers.get(header_name) or "").strip()
        if value:
            hints[key] = value[:MAXIMUM_HINT_LENGTH]

    operating_system = find_operating_system(user_agent, hints.get("platform", ""))
    browser, browser_version = find_browser(user_agent)
    if not user_agent and not hints:
        device_type = DEVICE_UNKNOWN
    elif operating_system == "Android":
        device_type = DEVICE_ANDROID
    elif operating_system == "iOS":
        device_type = DEVICE_IOS
    else:
        device_type = DEVICE_WEB

    info = {"v": DEVICE_INFO_VERSION, "type": device_type, "os": operating_system, "browser": browser, "browser_version": browser_version,
            "is_mobile": find_is_mobile(user_agent, hints.get("mobile", "")), "user_agent": user_agent}
    if hints:
        info["hints"] = hints
    return info
