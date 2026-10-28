"""Isolate persistent stores before importing application managers in tests."""
from contextlib import ExitStack, contextmanager
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from yobboy_file_server import paths


@contextmanager
def isolated_runtime():
    with TemporaryDirectory(prefix="yobboy-tests-") as directory, ExitStack() as stack:
        root = Path(directory)
        config = root / "config.ini"
        config.write_text(
            f"[settings]\ndata_dir = {root / 'data'}\nlog_dir = {root / 'logs'}\n",
            encoding="utf-8",
        )
        stack.enter_context(patch.object(paths, "config_path", lambda: str(config)))

        # These two stores resolve their own writable roots instead of DATA_DIR.
        # Patch filesystem boundaries before routes import global managers.
        from yobboy_file_server import local_ai_paths, share_links

        for module in (local_ai_paths, share_links):
            stack.enter_context(patch.object(module, "project_base_dir", lambda: str(root)))
        try:
            yield root
        finally:
            # Windows keeps open log files locked until their handlers close.
            loggers = [logging.getLogger(), *logging.Logger.manager.loggerDict.values()]
            for logger in loggers:
                if isinstance(logger, logging.Logger):
                    for handler in list(logger.handlers):
                        if isinstance(handler, logging.FileHandler) and Path(handler.baseFilename).is_relative_to(root):
                            logger.removeHandler(handler)
                            handler.close()
