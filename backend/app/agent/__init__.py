"""LangGraph orchestration nodes and graph definitions (Phase 2+)."""

import json
import logging
import sys
from types import ModuleType
from typing import Any

_logger = logging.getLogger(__name__)


def _install_meteorjson_stdlib_fallback() -> None:
    """Register a stdlib-json fallback if native meteorjson DLL fails to load.

    `langgraph.runtime` imports `langgraph_sdk`, which unconditionally imports
    `meteorjson` (orjson-compatible C extension). If Windows App Control or a
    minimal environment blocks that native extension, `langgraph_sdk`'s unused
    HTTP helpers only need basic `dumps`, `loads`, and option flags.
    """
    if "meteorjson" in sys.modules:
        return
    try:
        import meteorjson  # noqa: F401
        return
    except ImportError as exc:
        _logger.warning(
            "Native meteorjson extension could not load (%s); using stdlib json fallback.",
            exc,
        )

    shim = ModuleType("meteorjson")
    shim.__version__ = "0.0.0-stdlib-fallback"  # type: ignore[attr-defined]
    shim.JSONDecodeError = json.JSONDecodeError  # type: ignore[attr-defined]
    shim.JSONEncodeError = TypeError  # type: ignore[attr-defined]

    class Fragment:
        def __init__(self, contents: bytes | str) -> None:
            self.contents = contents

    def _dumps(
        obj: Any,
        default: Any = None,
        option: int | None = None,
    ) -> bytes:
        def _fallback_default(val: Any) -> Any:
            if default is not None:
                return default(val)
            if isinstance(val, (bytes, bytearray)):
                return val.decode("utf-8", errors="replace")
            return str(val)

        return json.dumps(obj, default=_fallback_default).encode("utf-8")

    def _loads(data: bytes | bytearray | memoryview | str) -> Any:
        if isinstance(data, memoryview):
            data = bytes(data)
        if isinstance(data, (bytes, bytearray)):
            data = data.decode("utf-8")
        return json.loads(data)

    shim.Fragment = Fragment  # type: ignore[attr-defined]
    shim.dumps = _dumps  # type: ignore[attr-defined]
    shim.loads = _loads  # type: ignore[attr-defined]
    for idx, flag in enumerate(
        (
            "OPT_APPEND_NEWLINE",
            "OPT_INDENT_2",
            "OPT_NAIVE_UTC",
            "OPT_NON_STR_KEYS",
            "OPT_OMIT_MICROSECONDS",
            "OPT_PASSTHROUGH_DATACLASS",
            "OPT_PASSTHROUGH_DATETIME",
            "OPT_PASSTHROUGH_SUBCLASS",
            "OPT_SERIALIZE_DATACLASS",
            "OPT_SERIALIZE_NUMPY",
            "OPT_SERIALIZE_UUID",
            "OPT_SORT_KEYS",
            "OPT_STRICT_INTEGER",
            "OPT_UTC_Z",
        )
    ):
        setattr(shim, flag, 1 << idx)

    sys.modules["meteorjson"] = shim


_install_meteorjson_stdlib_fallback()
