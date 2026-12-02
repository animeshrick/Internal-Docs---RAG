"""
logs.py - where the server writes what it did and what went wrong: plain files in data/logs.

    write_log(log_file_name, message, data=None, log_level=logging.INFO, exc_info=False)

The files (use the constants below, so a typo cannot create a stray file):

    app.log        what people did in the app: logins created, passwords reset, leave decided, uploads, ...
    errors.log     everything that went wrong, with the traceback (pass exc_info=True inside an except block)
    scheduler.log  the WhatsApp report and the checkout reminder
    ingest.log     the offline tools: parsing, embeddings, the index, the evaluation

Rules used across this project:

  * Never put a password, a token, an ID number or a whole request in the message or in data.
  * A file rotates at 5 MB and keeps 5 old copies, so it can never fill the disk. Rotation is safe for one server
    process (the systemd service runs one uvicorn). With several workers, give each its own file.
  * Writing a log can never break the request that wrote it. If the file cannot be written (folder permissions, a
    full disk) one line goes to stderr (journalctl) instead and the code carries on.
  * What a command-line tool prints for the person who ran it (a report, a temporary password) stays on print.
  * LOG_LEVEL in .env is the lowest level that is written (default INFO).
"""
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler

from app.core.paths import DATA_DIR

LOG_DIR = DATA_DIR / "logs"
MAXIMUM_LOG_BYTES = 5 * 1024 * 1024
OLD_LOG_COPIES = 5

APP_LOG = "app.log"
ERROR_LOG = "errors.log"
SCHEDULER_LOG = "scheduler.log"
INGEST_LOG = "ingest.log"

LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
TIME_FORMAT = "%Y-%m-%d %H:%M:%S %z"
_LOGGER_PREFIX = "filelog:"
_creation_lock = threading.Lock()


def get_minimum_level():
    """The level named by LOG_LEVEL (INFO when it is missing or not a level)."""
    level = getattr(logging, (os.getenv("LOG_LEVEL") or "INFO").strip().upper(), logging.INFO)
    return level if isinstance(level, int) else logging.INFO


def get_file_logger(file_name):
    """The logger that writes to LOG_DIR/file_name. Made on first use, one per file, and never given to a parent logger."""
    with _creation_lock:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        path = LOG_DIR / file_name
        file_logger = logging.getLogger(f"{_LOGGER_PREFIX}{path}")
        if not any(isinstance(handler, RotatingFileHandler) for handler in file_logger.handlers):      # a handler somebody else attached (a test tool, say) does not count
            handler = RotatingFileHandler(path, maxBytes=MAXIMUM_LOG_BYTES, backupCount=OLD_LOG_COPIES, encoding="utf-8")
            handler.setFormatter(logging.Formatter(LOG_FORMAT, TIME_FORMAT))
            file_logger.addHandler(handler)
            file_logger.setLevel(get_minimum_level())
            file_logger.propagate = False
        return file_logger


def write_log(log_file_name, message, data=None, log_level=logging.INFO, exc_info=False):
    """Add one line to data/logs/<log_file_name>: time, level, message, and " | data" when there is data.
    exc_info=True (inside an except block) adds the traceback under the line."""
    text = message if data is None else f"{message} | {data}"
    try:
        file_name = os.path.basename(log_file_name or "") or APP_LOG          # a name, never a path
        get_file_logger(file_name).log(log_level, text, exc_info=exc_info)
    except Exception as error:                                                # a log must never break the request that wrote it
        sys.stderr.write(f"write_log could not write {log_file_name}: {error} | {text}\n")


def close_log_files():
    """Close every open log file. The tests use it so that a temporary folder can be removed."""
    for name in list(logging.root.manager.loggerDict):
        if name.startswith(_LOGGER_PREFIX):
            file_logger = logging.getLogger(name)
            for handler in list(file_logger.handlers):
                if isinstance(handler, RotatingFileHandler):          # only the ones made here
                    handler.close()
                    file_logger.removeHandler(handler)
