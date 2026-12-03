"""A mixin class providing common methods for devices that download waveforms."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import final, TYPE_CHECKING

if TYPE_CHECKING:
    from tm_devices.helpers import Waveforms


class DownloadWaveformsMixin(ABC):
    """A mixin class providing common methods for devices that download waveforms."""

    @final
    def list_sources(self) -> list[str]:
        """Returns a list of available channel name strings.

        Returns:
            List[str]: A list of available channel name strings.
        """
        return self._list_sources()

    @final
    def download_waveforms(
        self,
        *,
        use_pbar: bool = True,
        decompose_dch: bool = True,
    ) -> Waveforms:
        """Download waveforms from the device.

        Args:
            use_pbar: Whether to show a progress bar during the download.
            decompose_dch: Whether to decompose DCH signals into one bit per channel.
        """
        return self._download_waveforms(
            use_pbar=use_pbar,
            decompose_dch=decompose_dch,
        )

    @abstractmethod
    def _list_sources(self) -> list[str]:
        """Returns a list of available channel name strings.

        Returns:
            List[str]: A list of available channel name strings.
        """

    @abstractmethod
    def _download_waveforms(
        self,
        *,
        use_pbar: bool = True,
        decompose_dch: bool = True,
    ) -> Waveforms:
        """Download waveforms from the device.

        Args:
            use_pbar: Whether to show a progress bar during the download.
            decompose_dch: Whether to decompose DCH signals into one bit per channel.
        """
