from enum import Enum, unique
from functools import reduce
from typing import cast, NamedTuple, TYPE_CHECKING

import numpy as np

from pyvisa.util import BINARY_DATATYPES
from tqdm import tqdm

from tm_devices.driver_mixins.device_control import PIControl

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pyvisa.resources.messagebased import SupportsUpdate
    from tm_data_types import (  # pyright: ignore[reportMissingTypeStubs]
        AnalogWaveform,
        DigitalWaveform,
    )


UNLOCK_DELAY = 0.01
MAX_EVENTS = 33


@unique
class WaveType(Enum):
    ANALOG = 1
    DIGITAL = 2
    MATH = 3


class JobParameters(NamedTuple):
    wave_type: WaveType
    channel_names: tuple[str, ...]
    encoding: str
    bit_nr: int
    data_type: BINARY_DATATYPES
    record_length: int
    unit: str


def _classify_waveform(source: str) -> WaveType:
    if source[0:4] == "MATH":
        wave_type = WaveType.MATH
    elif "_" in source:
        wave_type = WaveType.DIGITAL
    else:
        wave_type = WaveType.ANALOG
    return wave_type


def _has_data_available(instr: PIControl, source: str) -> bool:
    """Checks that the source seems to have actual data available for download.

    This function should be called before performing a curve query.
    """
    # Use "display:global:CH{x}:state?" to determine if the channel is displayed
    # and available for download
    if source == "NONE":
        display_on = False
    else:
        display_on = bool(int(instr.query(f"DISPLAY:GLOBAL:{source}:STATE?")))
    return display_on


def _apply_horizontal_scale(instr: PIControl, waveform: "AnalogWaveform | DigitalWaveform") -> None:
    """Apply the horizontal scale of the most recent curve query to the waveform."""
    # This function will generate a VISA timeout if there is no waveform data
    # available and the channel is enabled.
    xincr = float(instr.query("WFMOUTPRE:XINCR?").strip())
    pt_off = float(instr.query("WFMOUTPRE:PT_OFF?").strip())
    xzero = float(instr.query("WFMOUTPRE:XZERO?").strip())
    xunit = instr.query("WFMOUTPRE:XUNIT?").strip().strip('"')

    # tm_data_types computes time as (index - trigger_index) * x_axis_spacing, while the
    # instrument computes time as (index - PT_OFF) * XINCR + XZERO.
    waveform.x_axis_spacing = xincr
    waveform.trigger_index = pt_off - xzero / xincr if xincr else pt_off
    waveform.x_axis_units = xunit


def _make_jobs(instr: PIControl, sources: list[str]) -> dict[str, JobParameters]:
    """Scan the instrument for available sources of data construct a list of jobs.

    Each digital channel becomes a single job that downloads every one of its available bit
    sources (for example ``CH5_D7``) individually, since the instrument only accepts the bit
    sources it lists as available.
    """
    # Digital bits are downloaded with a width of 1 byte, which returns the state in the LSB
    encoding_table: dict[WaveType, tuple[str, int, BINARY_DATATYPES]] = {
        WaveType.MATH: ("FPBinary", 16, "f"),
        WaveType.DIGITAL: ("RIBinary", 8, "b"),
        WaveType.ANALOG: ("RIBinary", 16, "h"),
    }

    results: dict[str, JobParameters] = {}
    for source in sources:
        if (name := source.split("_")[0]) in results:
            # Add the bit source to the existing digital channel job
            job = results[name]
            results[name] = job._replace(channel_names=(*job.channel_names, source))
        else:
            # Determine the type of waveform and set key interface parameters
            wave_type = _classify_waveform(source)
            encoding, bit_nr, datatype = encoding_table[wave_type]
            rec_len = int(instr.query("HORIZONTAL:RECORDLENGTH?").strip())
            unit = ""

            # Keep track of each super channel and math source that has been handled
            results[name] = JobParameters(
                wave_type, (source,), encoding, bit_nr, datatype, rec_len, unit
            )

    return results


def _setup_curve_query(instr: PIControl, channel: str, job: JobParameters) -> None:
    """Set up the instrument for the curve query operation.

    Raises:
        AssertionError: Indicates the instrument did not accept the data source.
    """
    # Switch to the source and verify the instrument accepted it, otherwise the curve
    # query would silently return the data of the previously selected source
    instr.write(f"DATA:SOURCE {channel}")
    selected_source = instr.query("DATA:SOURCE?").strip()
    if selected_source.upper() != channel.upper():
        msg = (
            f"The instrument did not accept the data source {channel!r}, "
            f"the selected source is {selected_source!r}"
        )
        raise AssertionError(msg)

    # Set up the data encoding
    instr.write(f"DATA:ENC {job.encoding}")
    instr.write(f"WFMOUTPRE:BIT_NR {job.bit_nr}")

    # Set the start and stop point of the record
    rec_len = instr.query("HORIZONTAL:RECORDLENGTH?").strip()
    instr.write("DATA:START 1")
    instr.write(f"DATA:STOP {rec_len}")


def _digital_bit_number(channel: str) -> int:
    """Return the bit number of a digital bit source, for example 7 for ``CH5_D7``."""
    return int(channel.rsplit("_D", maxsplit=1)[1])


def _read_curve(
    instr: PIControl, channel: str, job: JobParameters, monitor: "SupportsUpdate"
) -> list[int]:
    """Select the source and read its waveform data from the instrument."""
    _setup_curve_query(instr, channel, job)
    return cast(
        "list[int]",
        instr.query_binary(
            query="CURV?",
            datatype=job.data_type,
            is_big_endian=True,
            expect_termination=True,
            monitoring_interface=monitor,
        ),
    )


def _read_digital(instr: PIControl, job: JobParameters, monitor: "SupportsUpdate") -> np.ndarray:
    """Read each available bit of a digital channel and pack them into one byte per sample.

    Each bit source returns its state in the LSB of each sample, which is stored at the bit
    position of the source (D0 is the LSB). Bits that are not available are zero.
    """
    packed = np.zeros(job.record_length, dtype=np.uint8)
    for channel in job.channel_names:
        states = np.asarray(_read_curve(instr, channel, job, monitor)) & 1
        packed |= (states << _digital_bit_number(channel)).astype(np.uint8)
    return packed


def list_sources(instr: PIControl) -> list[str]:
    """Returns a list of channel name strings that we could query."""
    available_waveforms = instr.query("DATA:SOURCE:AVAIL?").strip().split(",")

    # Condense digital channel bits into a single channel
    available_channels = {i.split("_")[0] for i in available_waveforms}

    # Only include channels that available for download
    useful_channels = [i for i in available_channels if _has_data_available(instr, i)]

    # Return only waveforms that are available and have a corresponding useful
    # channel
    return [i for i in available_waveforms if i.split("_")[0] in useful_channels]


def _bytes_per_job(job: JobParameters) -> int:
    """Calculate the number of bytes to be downloaded for a given job."""
    bytes_per_sample = {"FPBinary": 4, "RIBinary": job.bit_nr // 8}
    payload_length = bytes_per_sample[job.encoding] * job.record_length
    header_length = len(f"{payload_length}") + 3
    return (header_length + payload_length) * len(job.channel_names)


def get_data(
    instr: PIControl,
    sources: list[str],
    use_pbar: bool,
) -> "Iterable[tuple[str, AnalogWaveform | DigitalWaveform]]":
    """Returns an iterator that yields the source name and waveform from the oscilloscope.

    Analog and math sources are yielded as ``AnalogWaveform`` objects. Digital sources are
    yielded as a single ``DigitalWaveform`` per digital channel, with each available bit
    downloaded individually and stored at its bit position (D0 is the LSB). Bits that are not
    available are zero.

    Raises:
        AssertionError: Indicates the instrument did not accept one of the data sources.
    """
    from tm_data_types import (  # noqa: PLC0415  # pyright: ignore[reportMissingTypeStubs]
        AnalogWaveform,
        DigitalWaveform,
        RawSample,
    )

    jobs = _make_jobs(instr, sources)

    # remember the state of the acquisition system and then stop acquiring waveforms
    acq_state = instr.query("ACQUIRE:STATE?").strip()
    instr.write("ACQUIRE:STATE STOP")

    # Calculate the total number of bytes of data to be downloaded from the
    # instrument (all jobs)
    total_bytes = reduce(
        lambda a, b: a + b,
        [_bytes_per_job(job) for _, job in jobs.items()],
        0,
    )

    try:
        with tqdm(
            desc="Downloading",
            unit="B",
            total=total_bytes,
            disable=not use_pbar,
            unit_scale=True,
        ) as progress_bar:
            monitor = cast("SupportsUpdate", cast("object", progress_bar))
            for name, job in jobs.items():
                waveform: AnalogWaveform | DigitalWaveform
                if job.wave_type is WaveType.DIGITAL:
                    waveform = DigitalWaveform()
                    waveform.y_axis_byte_values = RawSample(_read_digital(instr, job, monitor))
                elif job.wave_type is WaveType.ANALOG:
                    source_data = _read_curve(instr, job.channel_names[0], job, monitor)
                    waveform = AnalogWaveform()
                    waveform.y_axis_values = RawSample(np.asarray(source_data, dtype=np.int16))
                    waveform.y_axis_spacing = float(instr.query("WFMOUTPRE:YMULT?"))
                    waveform.y_axis_offset = float(instr.query("WFMOUTPRE:YZERO?"))
                else:
                    source_data = _read_curve(instr, job.channel_names[0], job, monitor)
                    waveform = AnalogWaveform()
                    waveform.y_axis_values = RawSample(np.asarray(source_data, dtype=np.float32))

                waveform.source_name = name
                waveform.y_axis_units = instr.query("WFMOUTPRE:YUNIT?").strip().strip('"')
                _apply_horizontal_scale(instr, waveform)
                yield name, waveform
    finally:
        # Restore the acquisition state
        instr.write(f"ACQUIRE:STATE {acq_state}")
