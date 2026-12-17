from importlib.metadata import PackageNotFoundError, version as _version

try:
    __version__ = _version("use-logger")
except PackageNotFoundError:
    __version__ = "0.0.0"

from . import formatters as useLoggerFormatters
from . import handlers as useLoggerHandlers
from .intercept import intercept_logger as useLoggerIntercept
from .intercept import intercept_uvicorn_logger as useLoggerInterceptUvicorn
from .logger import init_logger as useLogger
