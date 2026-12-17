---
name: use-logger
description: "当需要把 Python 标准 logging（uvicorn/FastAPI、Scrapy、Django 或自有模块）统一转发到 loguru、用 useLogger 配置全局 handler、输出 Logstash/Filebeat JSON、记录异常，或需要恢复全局日志状态时使用；覆盖 useLogger、useLoggerIntercept、useLoggerInterceptUvicorn、JsonFormatter、logstash_handler 的真实 API 与常见坑。"
---

<!-- 可复用模板：保留下面 10 个二级标题，替换包名、版本、API 事实与示例即可。 -->

# use-logger

基准版本：**use-logger 0.2.1**（`pyproject.toml` 版本；当前 main `c05f507`，2026-12-17）。当前 main 的 Python 下限是 **3.11**。
本文件以仓库 `src/`、`pyproject.toml`、README 和 `tests/` 为准。README 末尾的 Uvicorn 示例目前是不完整的 `fr` 占位，本文件使用实际验证过的写法；README 的 `usepy.plugin` 入口需要额外安装 `usepy`。

## When to use / When not to use

**适合使用：**

- 项目已有标准库 `logging`（uvicorn/FastAPI、Scrapy、Django 或自有 `logging.getLogger`），想把它们统一转发到 loguru 的 sink、format 和 filter。
- 想用一次 `useLogger()` 替换 loguru 的 handler，或用 handler dict 配置文件轮转、JSON 输出、级别和时区。
- 需要把日志以 JSON lines 发给 Logstash/Filebeat，并附带 `app_name`、`project` 等字段。
- 需要把 loguru 的 `{time}` 输出转换到指定时区（例如容器里统一用 UTC）。

**不适合使用：**

- 期望 `useLogger()` 默认就拦截标准库日志：不会。它只配置 loguru；要拦截必须传 `packages` 或调用 `useLoggerIntercept`。
- 需要自动拦截调用之后才创建的 logger，或 root logger：`names=None` 只处理调用瞬间 `logging.root.manager.loggerDict` 里已有的命名 logger，root 不在其中。
- 需要自动卸载、恢复或按 logger 回滚：库没有这些 API；`intercept_logger` 会直接覆盖 handler，原 handler 不会保存。
- 需要 request-id、结构化上下文中间件、日志采样或脱敏：库没有这些能力；用 loguru 的 `bind`、`patch` 或自己写中间件。
- 需要自定义 logging level（例如 `NOTICE=25`）：`InterceptHandler` 对 loguru 未注册的 level 会抛 `ValueError`。
- 需要异步队列、跨进程可靠投递：loguru 的 `enqueue=True` 可以用，但本库没有额外封装或保证。

## Install & prerequisites

```bash
# shell：发布版
python -m pip install "use-logger==0.2.1"

# shell：当前 main / 本地开发
python -m pip install -e .
```

预期：`python -c "import use_logger; print(use_logger.__version__); print(use_logger.useLogger)"` 输出 `0.2.1` 并打印函数。

| 项目 | 值 | 说明 |
| --- | --- | --- |
| PyPI 包名 / 导入名 | `use-logger` / `use_logger` | 包名带连字符，导入名带下划线 |
| Python（PyPI 0.2.1 / 当前 main） | `>=3.11,<4.0` | `pyproject.toml` 的 `python = "^3.11"`；CI 只跑 3.11 |
| License（PyPI 0.2.1） | `MIT` | `pyproject.toml` 的 `license = "MIT"`，wheel METADATA 同值 |
| 运行时依赖 | `loguru>=0,<1` | 唯一 runtime dependency（Poetry `^0`） |
| 可选 `usepy` 入口 | `usepy>=0.2.8` | 只有 `from usepy.plugin import useLogger` 需要；不是 use-logger 的运行时依赖 |
| extras | 无 | FastAPI/uvicorn 示例要自行安装 |

前置条件：

- 当前 main 用 Python 3.11+；仓库 CI 与 classifiers 覆盖 3.11，classifiers 还列了 3.12。
- 不需要 Redis、数据库或网络服务；日志默认写 stderr。
- `useLogger()` 会修改进程级 loguru 配置。应用应在启动入口调用一次，不要把配置写进库的 import 阶段。
- 如果使用 `from usepy.plugin import useLogger`，要另外安装 `usepy`；普通 wheel 安装下该入口可用，editable 安装时 `usepy` 的 `use_*` 扫描可能找不到包。

## Quick start

```python
# file: quickstart.py
import logging

from loguru import logger

from use_logger import useLogger

useLogger(packages=["myapp"])

logger.info("loguru ready")
logging.getLogger("myapp").warning("stdlib warning")

try:
    1 / 0
except ZeroDivisionError:
    logging.getLogger("myapp").exception("stdlib exception")
```

预期输出（stderr，时间随运行变化）：

```text
2026-... | INFO | loguru ready
2026-... | WARNING | stdlib warning
2026-... | ERROR | stdlib exception
Traceback (most recent call last):
...
ZeroDivisionError: division by zero
```

要点：

- `useLogger(packages=["myapp"])` 会先把 `myapp` logger 的 handler 换成 `InterceptHandler`（level 为 `0` 时改成 `5`），再用一个 stderr handler 配置 loguru；默认 handler 是 DEBUG 级别。
- `useLogger()` **不带** `packages` 时只改 loguru 的输出，标准库日志不会被拦截。
- `packages` 不会自动发现子 logger。`myapp.worker` 自己没有 handler 时会向父 logger `myapp` 传播，所以能被拦截；如果子 logger 已有自己的 handler，它的 handler 不会被替换，消息还可能继续传播到父 logger（原 handler 和 loguru 各写一次）；如果子 logger 设置 `propagate=False`，它不会到达父 logger。
- `myapp` 的日志级别如果是 `NOTSET`（0），会被改成 5（TRACE）；如果已经是 INFO/WARNING 等非零级别，则保持原级别，低级别日志仍会被过滤。

## Logging integration / handler choices

`useLogger` 是 `use_logger.logger.init_logger` 的公开别名：

```python
useLogger(
    handlers=None,
    packages=None,
    tz=None,
    **kwargs,
)
```

- `handlers`：传给 `logger.configure(handlers=...)` 的 handler dict 列表。每个 dict 就是 `logger.add()` 的参数；`None` 使用 `[default_handler()]`，`[]` 会移除全部 loguru handler（等于关闭输出）。传非 list 抛 `TypeError`。
- `packages`：list 或 tuple，传给 `intercept_logger(..., include_child=True)`。`None` 不拦截；非 list/tuple 抛 `TypeError`；空列表 `[]` 会抛 `ValueError`（实现与 docstring 不一致）。
- `tz`：`datetime.tzinfo` 实例，会注册 patcher 把 `record["time"]` 转成目标时区。只影响 loguru 的 `{time}`；`JsonFormatter.timestamp` 是 epoch 毫秒，不受影响。
- `**kwargs`：转发给 `logger.configure`，可以传 `levels`、`activation` 等；`extra` 被单独取出并校验为 dict。`level` 不是 `configure` 的参数，`useLogger(level="INFO")` 会抛 `TypeError`；级别要写在 handler dict 里。
- `useLogger()` 返回 `None`。它每次都会移除已有 loguru handler，并把全局 `extra` 清成 `{}`（除非你传 `extra`）。它只在传了 `tz` 时替换 patcher；`tz=None` 会保留之前设置的 patcher。

自定义 stderr 格式：

```python
# file: custom_handler.py
from loguru import logger

from use_logger import useLogger, useLoggerHandlers

useLogger(
    handlers=[
        useLoggerHandlers.default_handler(
            level="INFO",
            format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {message} | {extra[project]}",
        )
    ],
    extra={"project": "demo"},
)

logger.debug("hidden")
logger.info("hello custom")
```

预期：只输出 `... | INFO | hello custom | demo`，DEBUG 被 handler 级别过滤。

文件轮转、保留和 loguru 的 JSON 序列化（`serialize=True`）都通过 handler dict 透传：

```python
useLogger(
    handlers=[
        {
            "sink": "app.log",
            "rotation": "10 MB",
            "retention": 7,
            "level": "INFO",
            "enqueue": True,
        }
    ]
)
```

裸 dict 没有 `format` 时使用 loguru 自己的默认格式；只有 `useLoggerHandlers.default_handler()` 带 use-logger 的默认彩色格式。需要多个 sink 时把多个 dict 放进同一个列表，列表会整体替换，不是追加。

## Application logging context

FastAPI + uvicorn 的推荐写法是在 `app.py` 模块导入阶段配置，但要在 uvicorn 完成自己的 `dictConfig` 之后。下面这种启动方式（`uvicorn app:app`）会先创建 `Config`、配置 uvicorn 日志，再导入 `app.py`，因此模块级配置能覆盖完整启动过程：

```python
# file: app.py
import logging

from fastapi import FastAPI
from loguru import logger

from use_logger import useLogger, useLoggerIntercept

useLogger()
useLoggerIntercept(["app", "uvicorn", "uvicorn.access"], include_child=True)
logging.getLogger("uvicorn.access").propagate = False

app = FastAPI()


@app.get("/")
def read_root():
    logging.getLogger("app.worker").info("stdlib app log")
    logger.info("loguru app log")
    return {"ok": True}
```

```bash
# shell
uvicorn app:app --host 127.0.0.1 --port 8000
curl -s http://127.0.0.1:8000/
```

预期：uvicorn 的启动、访问日志和应用自己的两行日志都使用 loguru 默认格式，每个事件只出现一次。这里的 `app.worker` 没有自己的 handler，会向 `app` 传播；`uvicorn.error`/`uvicorn.asgi` 没有单独 handler，会向 `uvicorn` 传播；`uvicorn.access` 设置 `propagate=False` 后只由自己的 handler 输出一次。

行为边界：

- 库自带的 `useLoggerInterceptUvicorn()` 会一次拦截 `uvicorn`、`uvicorn.asgi`、`uvicorn.access`、`uvicorn.error` 四个名字。父 logger 和子 logger 默认都 `propagate=True` 时，同一条启动/错误日志会被处理两次。要用它，额外设置 `logging.getLogger("uvicorn.error").propagate = False` 和 `logging.getLogger("uvicorn.asgi").propagate = False`，或者像上面一样只显式拦截 `uvicorn` 与 `uvicorn.access`。
- 在 FastAPI `lifespan` 里配置只会覆盖 `yield` 之后的日志；“Started server process”“Waiting for application startup”等更早的日志仍是 uvicorn 自己的格式。需要完整覆盖时在模块导入阶段配置。
- `uvicorn.run(app_object)` 会在模块导入之后构造 `Config` 并调用 `configure_logging()`，把 `uvicorn` 的 handler 重新设回默认值并清空 `uvicorn.error`/`uvicorn.asgi` 的 handler，模块级的拦截会丢失。改用 `uvicorn.run("app:app")`（先配置、再导入 app），或自己先构造 `uvicorn.Config` 再拦截，或传 `log_config=None`。
- `logstash_handler()` 的默认 filter 会丢弃名字里含 `uvicorn` 的记录。如果换成 JSON handler 后想保留 uvicorn 日志，要显式传 `filter=None` 或自定义 filter。
- `TestClient` 不是 uvicorn 服务器，不会产生 uvicorn 的启动/访问日志；它只适合验证应用自己的 logging 拦截。
- gunicorn + `uvicorn.workers.UvicornWorker` 的时序取决于 worker 配置；同样要在 uvicorn/gunicorn 完成 logging 配置之后再调用拦截。

## Loguru / interception / format choices

| 目标 | 选择 | 关键行为 |
| --- | --- | --- |
| 默认 stderr 输出 | `useLogger()` | 移除全部旧 loguru handler，添加一个 DEBUG 级 stderr handler，使用 use-logger 的彩色格式 |
| 多 sink、文件轮转、JSON lines | `useLogger(handlers=[{...}])` | handler dict 直接传给 `logger.add`；列表整体替换 |
| Logstash/Filebeat JSON | `useLogger(handlers=[logstash_handler(...)])` | `LogstashHandler` + `JsonFormatter`；默认 INFO；默认丢弃名字含 `uvicorn` 的记录 |
| 自己格式化标准库 `LogRecord` | `JsonFormatter(...)` | 直接和标准库 handler 搭配；loguru 自己另有 `serialize=True` |
| 拦截指定标准库 logger | `useLogger(packages=[...])` 或 `useLoggerIntercept(names)` | 替换 handler；`level==0` 时改成 5；不改 `propagate` |
| 拦截调用时已存在的全部命名 logger | `packages=("",)` 或 `useLoggerIntercept(("",))` | 只覆盖快照里的名字；不含 root，不含之后新建的 logger |
| 拦截 uvicorn | `useLoggerInterceptUvicorn()` | 固定四个名字；注意父子传播导致的重复 |

`default_handler` 与 `logstash_handler` 的构造器：

| helper | 返回 | 默认级别 | sink / 格式 |
| --- | --- | --- | --- |
| `default_handler(level="DEBUG", format=DEFAULT_HANDLER_FORMAT, **kwargs)` | `dict` | `DEBUG` | `sys.stderr`；彩色 `{time}` / `{level}` / `{message}` |
| `logstash_handler(level="INFO", format="{message}", filter=..., extra=None, **kwargs)` | `dict` | `INFO` | `LogstashHandler(JsonFormatter(**extra))`；默认过滤 `uvicorn` |

`JsonFormatter` 的输出不是固定的几个字段，而是把 `LogRecord.__dict__` 里不在忽略列表的字段全部展开：

```python
# file: json_format.py
from loguru import logger

from use_logger import useLogger, useLoggerHandlers

useLogger(
    handlers=[
        useLoggerHandlers.logstash_handler(
            level="DEBUG",
            extra={"app_name": "spider"},
        )
    ],
    extra={"project": "demo"},
)

logger.info("user={user}", user="alice")
logger.debug("debug line")
```

预期每行是一个 JSON 对象，例如：

```json
{"app_name": "spider", "levelname": "INFO", "extra": {"project": "demo", "user": "alice"}, "timestamp": 1797000941385, "message": "user=alice"}
```

关键点：

- `timestamp` 是 epoch **毫秒**（`int(record.created * 1000)`），不是秒；`with_timestamp=False` 可以不输出。
- `extra` 是 loguru record 的全局/bind 字段，会作为 JSON 里的嵌套对象出现；`JsonFormatter` 的 `**kwargs`（例如 `app_name`）是顶层字段。
- `extra_ignore_keys` 默认是模块级共享列表；不要直接 `.remove()`，否则会影响同进程后续实例。要裁剪或保留字段时传自己的列表。
- `extra_ignore_keys=None` 会在 format 时抛 `TypeError`；`record` 里如果有不可 JSON 序列化的对象，`json.dumps` 会抛 `TypeError`。
- `formatException` 的实现会把格式化后的 traceback 再做一次 `repr`。标准库 `LogRecord` 走 `exc_info` 时，`message` 是 traceback 的 repr 字符串，`stack_trace` 是原始 message（换行被去掉），字段名有误导性；通过 `logstash_handler` 走 loguru 的 logging bridge 时，loguru 已经把 traceback 拼进 message，`stack_trace` 还可能包含 message + traceback。不要把它当干净的结构化堆栈。
- `LogstashHandler` 是 `logging.StreamHandler` 子类，loguru 会把它识别为 `logging.Handler` sink；`logstash_handler()` 的 `extra` 必须是 dict 或 `None`，否则抛 `TypeError`。
- `logstash_handler()` 默认 `format="{message}"`、`level="INFO"`，并且 `filter=lambda record: "uvicorn" not in record["name"]`；`format` 改了以后 JSON 的 `message` 字段也会跟着变。

## Configuration matrix

`useLogger(...)`：

| 参数 | 类型 / 默认 | 行为 |
| --- | --- | --- |
| `handlers` | `list[dict] or None`，默认 `None` | `None` → `[default_handler()]`；`[]` → 移除全部 handler；非 list → `TypeError` |
| `packages` | `list[str] or tuple[str, ...] or None`，默认 `None` | 传给 `intercept_logger(..., include_child=True)`；`[]` → `ValueError`；`("",)` → 先扫一遍已存在命名 logger |
| `tz` | `tzinfo or None`，默认 `None` | 注册 `record["time"].astimezone(tz)` patcher；只影响 loguru `{time}` |
| `extra` | `dict`，默认 `{}` | 通过 kwargs 取出；会清空并替换 loguru 全局 extra；非 dict → `TypeError` |
| 其他 kwargs | — | 传给 `logger.configure`；`level` 不合法；`patcher` 是保留参数 |

`intercept_logger(names=None, include_child=False)`：

| 输入 | 结果 |
| --- | --- |
| `names=None` | 遍历当前 `logging.root.manager.loggerDict` 的命名 logger；root 和之后新建的 logger 不在内 |
| `names=("",)` | 先执行一次 `names=None` 的全量扫描，再处理后面的名字 |
| `names=["lib"]` | `logging.getLogger("lib")`：level 0 → 5，handler 替换为 `InterceptHandler` |
| `names=["lib.sub"]`, `include_child=False` | 把 `lib.sub` 的 handler 清空（`[]`），不安装拦截，依赖向父 logger 传播 |
| `names=["lib.sub"]`, `include_child=True` | 给 `lib.sub` 安装 `InterceptHandler` |
| `names=[]` | `ValueError: not enough values to unpack` |
| 任意名字 | 不修改 `propagate`；原 handler 被覆盖，不保存 |

`JsonFormatter` / handler 默认值：

| 位置 | 参数 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `JsonFormatter` | `extra_ignore_keys` | `EXTRA_IGNORE_FIELDS_DEFAULT` | 模块级共享 list；忽略标准 LogRecord 字段，保留 `levelname`、`extra` 等 |
| `JsonFormatter` | `with_timestamp` | `True` | 输出 `timestamp`（毫秒） |
| `JsonFormatter` | `**kwargs` | 无 | 变成 JSON 顶层字段；同名 record 字段会覆盖同名 kwargs |
| `default_handler` | `level` / `format` | `DEBUG` / 彩色格式 | 其他 kwargs 传给 `logger.add` |
| `logstash_handler` | `level` / `format` | `INFO` / `{message}` | 其他 kwargs 传给 `logger.add` |
| `logstash_handler` | `filter` | 丢弃名字含 `uvicorn` 的记录 | 想保留 uvicorn 时传 `filter=None` |
| `logstash_handler` | `extra` | `None` | 传给 `JsonFormatter(**extra)`，作为 JSON 顶层字段 |

## Common pitfalls

1. **`useLogger()` 不是全局拦截开关**：它只配置 loguru；不传 `packages` 时标准库日志仍走原 handler 或 `logging.lastResort`。
2. **`names=None` 是快照**：调用之后新建的 logger 和 root logger 不会被拦截；root 的 `logging.warning()` 仍输出 `WARNING:root:...` 纯文本。
3. **`packages=[]` 会炸**：实现是 `first, *names = names`，空列表抛 `ValueError`；要“全部已存在”用 `packages=("",)`，不是 `[]`。
4. **`packages` 不接受单个字符串**：`useLogger(packages="myapp")` 抛 `TypeError`，且错误信息写的是 “should be a dict”，容易误判；传 `["myapp"]`。
5. **拦截会覆盖原 handler**：`intercept_logger` 直接赋值 `handlers`，不是追加；重复调用不会叠加同一个 logger 的 handler，但会丢掉原来的文件/控制台 handler。带点名字且 `include_child=False` 时是清空 handler 而不是安装拦截；如果该 logger 又设置了 `propagate=False`，日志会被静默丢弃。
6. **父子 logger 都拦截会重复**：`useLoggerInterceptUvicorn()` 同时拦截 `uvicorn` 和 `uvicorn.error` 等，默认 `propagate=True` 时一条日志会出现两次；设置子 logger 的 `propagate=False`，或只拦截父 logger + access。
7. **没有卸载 API**：`useLogger()` 用 `logger.configure(handlers=...)` 移除旧 loguru handler；`intercept_logger` 覆盖标准库 handler。恢复必须在调用前快照 `handlers`、`level`、`propagate`、`disabled`，然后手动还原。
8. **`useLogger()` 会清空 loguru extra**：`extra` 默认 `{}` 且 `logger.configure(extra=...)` 会 clear；之前 `logger.configure(extra=...)` 设置的全局值要重新传。`logger.bind` 的绑定值按调用/实例生效，不受这个全局配置影响。`tz=None` 时之前的 patcher 不会被清除。
9. **级别不是 `useLogger` 的参数**：`useLogger(level="INFO")` 抛 `TypeError`；写成 `useLogger(handlers=[default_handler(level="INFO")])`。
10. **`logstash_handler` 默认过滤 uvicorn**：filter 是 `"uvicorn" not in record["name"]`；JSON 日志里看不到 uvicorn 是预期行为，要保留就传 `filter=None`。
11. **`JsonFormatter` 的异常字段名有误导**：`message` 可能是 traceback 的 repr，`stack_trace` 是去掉换行的 log message（loguru bridge 下还可能包含 traceback）；不要拿 `stack_trace` 当结构化堆栈。
12. **`JsonFormatter` 默认忽略列表是共享的**：`tests/test_formatter.py` 会 `.remove("pathname")`，同进程后续实例也会受影响；自定义时传 `list(EXTRA_IGNORE_FIELDS_DEFAULT)` 或自己的列表。
13. **时间戳是毫秒**：`timestamp` 是 epoch 毫秒，不是秒；需要秒级字段时自己转换，或关掉 `with_timestamp` 用 `record.created`。
14. **自定义 logging level 会破坏拦截**：`logging.addLevelName(25, "NOTICE")` 后，`InterceptHandler` 会先 `logger.level("NOTICE")` 失败，再 `logger.log("25", ...)` 抛 `ValueError: Level '25' does not exist`；先注册 loguru level，或不拦截这些记录。
15. **`uvicorn.run(app_object)` 会重置 uvicorn handler**：模块导入早于 `Config.configure_logging()`，模块级拦截会丢；用 `uvicorn app:app`、`uvicorn.run("app:app")`，或在 `Config` 之后调用拦截。
16. **`useLogger(tz="UTC")` 不会在初始化时报错**：字符串没有 `astimezone`，第一次写日志才炸；必须传 `datetime.timezone.utc` 或 `ZoneInfo(...)` 这类 `tzinfo`。
17. **`usepy.plugin` 是可选入口**：`from usepy.plugin import useLogger` 需要另外安装 `usepy>=0.2.8`；规范入口仍是 `from use_logger import useLogger`，editable 安装下 usepy 的扫描可能找不到包。

## Validation

仓库基线（Python 3.11）：

```bash
# shell：仓库根目录
uv venv /tmp/use-logger-verify --python 3.11
uv pip install --python /tmp/use-logger-verify/bin/python -e . pytest
/tmp/use-logger-verify/bin/python -m pytest -q tests
```

预期：`2 passed`。仓库当前只有 `tests/test_formatter.py` 两个测试，均不依赖网络或外部服务。

隔离环境验证（不要复用仓库 `.venv`）：

```bash
# shell：安装当前仓库源码和示例依赖
uv venv /tmp/use-logger-skill-venv --python 3.11
uv pip install --python /tmp/use-logger-skill-venv/bin/python -e . pytest fastapi uvicorn httpx
```

公开 API 检查：

```python
# file: check_public_api.py
import use_logger
from use_logger.formatters import JsonFormatter
from use_logger.handlers import default_handler, logstash_handler

REQUIRED = [
    "useLogger",
    "useLoggerHandlers",
    "useLoggerFormatters",
    "useLoggerIntercept",
    "useLoggerInterceptUvicorn",
]

missing = [name for name in REQUIRED if not hasattr(use_logger, name)]
assert not missing, f"missing: {missing}"
assert JsonFormatter and default_handler and logstash_handler
print(f"public API OK: {len(REQUIRED)} names + 3 helpers")
```

预期输出：`public API OK: 5 names + 3 helpers`。

行为验收（用列表 sink，避免依赖 stderr 文本）：

```python
# file: check_behavior.py
import logging

from loguru import logger

from use_logger import useLogger

records = []
useLogger(
    handlers=[
        {
            "sink": lambda message: records.append(str(message).strip()),
            "format": "{message}",
        }
    ],
    packages=["demo"],
)

logging.getLogger("demo").warning("stdlib warning")
logger.info("loguru info")

assert records == ["stdlib warning", "loguru info"], records
print("behavior OK")
```

预期输出：`behavior OK`。

恢复全局状态：库没有卸载 API，下面的模式在调用前快照标准库 logger，在验证结束后还原；loguru 则回到一个已知的 stderr baseline。

```python
# file: restore_state.py
import logging
import sys

from loguru import logger

from use_logger import useLogger

saved = {
    name: (obj.handlers[:], obj.level, obj.propagate, obj.disabled)
    for name, obj in list(logging.root.manager.loggerDict.items())
    if isinstance(obj, logging.Logger)
}
saved_root = (logging.root.handlers[:], logging.root.level)

useLogger(packages=["demo"])
logging.getLogger("demo").warning("during verification")
logger.info("during verification")

logger.remove()
logger.add(sys.stderr)
for name, (handlers, level, propagate, disabled) in saved.items():
    target = logging.getLogger(name)
    target.handlers[:] = handlers
    target.setLevel(level)
    target.propagate = propagate
    target.disabled = disabled
for name in list(logging.root.manager.loggerDict):
    if name not in saved:
        logging.root.manager.loggerDict.pop(name, None)
logging.root.handlers[:] = saved_root[0]
logging.root.setLevel(saved_root[1])
```

验证时建议把每个示例放进独立子进程，或使用上面的快照/还原；否则前一段的 handler、level、`propagate` 会污染后一段。`useLogger()` 只保留当前 handler 列表，无法还原之前的 loguru sink；如果你有自定义 sink，快照后要自己重新 `logger.add`。

FastAPI/uvicorn 验收：

- 用 `uvicorn app:app` 启动上面的 `app.py`，请求 `/`；确认启动、访问和应用日志各出现一次，且格式是 loguru 格式。
- 单独运行 `useLoggerInterceptUvicorn()` 版本，确认启动/错误行会出现两次；再设置 `uvicorn.error`、`uvicorn.asgi` 的 `propagate=False` 后恢复为一次。
- 调用 `useLogger(packages=[])`，确认抛 `ValueError`；调用 `useLogger(packages="demo")`，确认抛 `TypeError`。

## Version & compatibility

- **基准**：`use-logger 0.2.1`（`pyproject.toml` 版本；当前 main `c05f507`，2026-12-17）。PyPI `0.2.1` wheel 的 `use_logger/` 源码与当前 main 一致。
- **Python 边界**：当前 main 与 PyPI `0.2.1` 都要求 `>=3.11,<4.0`，`pyproject.toml` classifiers 覆盖 3.11/3.12，CI 只跑 3.11。
- **依赖边界**：唯一运行时依赖是 `loguru>=0,<1`（Poetry `^0`）；本文件在 loguru 0.8.0 上验证。`usepy` 是 dev 依赖（`^0.2.8`），只有可选的 `usepy.plugin` 入口需要。
- **示例依赖**：FastAPI/uvicorn 不是本包依赖；本文件的 FastAPI 示例在 `fastapi 0.167.0`、`uvicorn 0.56.0`、Python 3.11.15 上验证。
- **API 稳定性**：项目仍是 0.x，minor 版本可能承载 breaking change；建议约束为 `use-logger>=0.2.0,<0.3`。
- **版本读取**：`use_logger.__version__` 从已安装包元数据读取（`importlib.metadata`，取不到时兜底 `0.0.0`），不进 `__all__`；也可用 `importlib.metadata.version("use-logger")`。
- **打包边界**：`skills/use-logger/SKILL.md` 只存在于仓库，不会进入 wheel；wheel 只包含 `use_logger/` 包。
