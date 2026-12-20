"""Never include HTTP query strings (OAuth codes/state) in Uvicorn access logs."""

from copy import deepcopy
import logging

from uvicorn.config import LOGGING_CONFIG


class SafeAccessLog(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) >= 3:
            args = list(record.args)
            if isinstance(args[2], str):
                args[2] = args[2].split("?", 1)[0]
            record.args = tuple(args)
        return True


def safe_log_config():
    config = deepcopy(LOGGING_CONFIG)
    config.setdefault("filters", {})["studio_safe_access"] = {"()": SafeAccessLog}
    config["loggers"]["uvicorn.access"]["filters"] = ["studio_safe_access"]
    return config
