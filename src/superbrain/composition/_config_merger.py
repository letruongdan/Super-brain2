"""The harness-config merger, loaded only when a config file has to be read."""

from __future__ import annotations

import threading

from superbrain.core.proposals import ManagedFormat
from superbrain.ports.proposals import ConfigMergerPort, MergeOutput

__all__ = ["LazyConfigMerger"]


class LazyConfigMerger(ConfigMergerPort):
    """Defer importing harness-config parsers (tomlkit/json) until config slice merge/remove is needed."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inner: ConfigMergerPort | None = None

    def _get(self) -> ConfigMergerPort:
        if self._inner is None:
            with self._lock:
                if self._inner is None:
                    from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter

                    self._inner = SharedConfigMergerAdapter()
        return self._inner

    def apply_slice(
        self,
        existing_text: str | None,
        *,
        managed_format: ManagedFormat,
        slice_id: str,
        replacement_bytes: bytes,
        expected_slice_digest: str | None,
    ) -> MergeOutput:
        return self._get().apply_slice(
            existing_text,
            managed_format=managed_format,
            slice_id=slice_id,
            replacement_bytes=replacement_bytes,
            expected_slice_digest=expected_slice_digest,
        )

    def remove_slice(
        self,
        existing_text: str,
        *,
        managed_format: ManagedFormat,
        slice_id: str,
        expected_slice_digest: str | None,
        earlier_text: str | None = None,
    ) -> MergeOutput:
        return self._get().remove_slice(
            existing_text,
            managed_format=managed_format,
            slice_id=slice_id,
            expected_slice_digest=expected_slice_digest,
            earlier_text=earlier_text,
        )
