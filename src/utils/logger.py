import asyncio
import copy
import logging
import traceback
from contextvars import ContextVar
from logging.handlers import TimedRotatingFileHandler, QueueHandler
from queue import Queue

from quest.utils import quest_logger

from ..utils.config_types import AdminSettings

thread_id_context = ContextVar("thread_id", default='-')


class ThreadIdFieldFilter(logging.Filter):
    def filter(self, record):
        record.thread_id = thread_id_context.get()
        return True


formatter = logging.Formatter(
    fmt='%(asctime)s %(levelname).4s <#%(thread_id)s> %(name)s - %(task)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

# Set up loggers
duck_logger = logging.getLogger("duck")
duck_logger.setLevel(logging.DEBUG)
duck_logger.addFilter(ThreadIdFieldFilter())
quest_logger.setLevel(logging.INFO)
quest_logger.addFilter(ThreadIdFieldFilter())


def add_console_handler():
    """Add a console handler to the duck logger."""
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    duck_logger.addHandler(console_handler)
    quest_logger.addHandler(console_handler)


def add_file_handler(file_path: str):
    """Add a file handler to the duck logger."""
    file_handler = TimedRotatingFileHandler(
        filename=file_path,
        when='midnight',
        interval=1,
        backupCount=2,
        encoding='utf-8'
    )
    file_handler.setFormatter(formatter)
    duck_logger.addHandler(file_handler)
    quest_logger.addHandler(file_handler)


class DiscordQueueHandler(QueueHandler):
    def prepare(self, record):
        # The standard handler discards exception details after formatting.
        return copy.copy(record)


def filter_logs(send_message, config: AdminSettings):
    """Filter logs to send them to Discord."""
    log_queue = Queue()
    level_name = config.get('log_level', 'WARN').upper()
    log_level = getattr(logging, level_name)

    q_handler = DiscordQueueHandler(log_queue)
    q_handler.setLevel(log_level)

    duck_logger.addHandler(q_handler)
    quest_logger.addHandler(q_handler)

    asyncio.create_task(log_queue_watcher(send_message, config['admin_channel_id'], log_queue))


def format_error_message(record: logging.LogRecord) -> str:
    parts = [f"**{record.levelname}:** {record.getMessage()[:500]}"]
    if record.exc_info:
        cause = traceback.TracebackException(*record.exc_info)
        while cause.__cause__ or (cause.__context__ and not cause.__suppress_context__):
            cause = cause.__cause__ or cause.__context__
        parts.append("**Cause:** " + "".join(cause.format_exception_only()).strip()[:700])
    thread_id = getattr(record, "thread_id", "-")
    if str(thread_id).isdigit():
        parts.append(f"**Thread ID:** `{thread_id}`")
    parts.append(f"**Source:** `{record.filename}:{record.lineno}`")
    return "\n".join(parts)


async def log_queue_watcher(send_message, channel_id, log_queue: Queue):
    loop = asyncio.get_running_loop()

    def _blocking_get():
        return log_queue.get()

    while True:
        record = await loop.run_in_executor(None, _blocking_get)
        try:
            await send_message(channel_id, format_error_message(record))
            if record.exc_info or record.stack_info or len(record.getMessage()) > 500:
                await send_message(channel_id, file=("traceback.txt", formatter.format(record).encode("utf-8")))
        except Exception as e:
            duck_logger.debug(f"Failed to send log message to Discord: {e}")
