from collections.abc import Callable, Iterable, Sequence
from enum import Enum, unique
from functools import reduce
from typing import cast, NamedTuple, TYPE_CHECKING

from pyvisa.util import BINARY_DATATYPES
from tqdm import tqdm

from tm_devices.driver_mixins.device_control import PIControl

if TYPE_CHECKING:
    from pyvisa.resources.messagebased import SupportsUpdate


UNLOCK_DELAY = 0.01
MAX_EVENTS = 33


@unique
class WaveType(Enum):
    ANALOG = 1
    DIGITAL = 2
    MATH = 3


class JobParameters(NamedTuple):
    wave_type: WaveType
    channel_name: str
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


def _get_time_index(instr: PIControl) -> tuple[list[float], str]:
    """Get the horizontal time index of the instrument."""
    # This function will generate a VISA timeout if there is no waveform data
    # available and the channel is enabled.
    xincr = instr.query("WFMOUTPRE:XINCR?").strip()

    # collect more horizontal data
    pt_off = instr.query("WFMOUTPRE:PT_OFF?").strip()
    xzero = instr.query("WFMOUTPRE:XZERO?").strip()
    xunit = instr.query("WFMOUTPRE:XUNIT?").strip()
    record_length = instr.query("HORIZONTAL:RECORDLENGTH?").strip()

    # calculate horizontal scale
    slope = float(xincr)
    offset = float(pt_off) * -slope + float(xzero)
    unit = xunit.strip('"')
    result = [slope * i + offset for i in range(int(record_length))]
    return result, unit


def _make_jobs(instr: PIControl, sources: list[str]) -> dict[str, JobParameters]:
    """Scan the instrument for available sources of data construct a list of jobs."""
    encoding_table: dict[WaveType, tuple[str, int, BINARY_DATATYPES]] = {
        WaveType.MATH: ("FPBinary", 16, "f"),
        WaveType.DIGITAL: ("RIBinary", 16, "h"),
        WaveType.ANALOG: ("RIBinary", 16, "h"),
    }
    channel_table: dict[WaveType, Callable[[str], str]] = {
        WaveType.MATH: lambda x: x,
        WaveType.DIGITAL: lambda x: "_".join([x.split("_")[0], "DALL"]),
        WaveType.ANALOG: lambda x: x,
    }

    results: dict[str, JobParameters] = {}
    for source in sources:
        if source.split("_")[0] not in results:
            # Determine the type of waveform and set key interface parameters
            wave_type = _classify_waveform(source)
            channel = channel_table[wave_type](source)
            encoding, bit_nr, datatype = encoding_table[wave_type]
            rec_len = int(instr.query("HORIZONTAL:RECORDLENGTH?").strip())
            unit = ""

            # Keep track of each super channel and math source that has been handled
            results[source.split("_")[0]] = JobParameters(
                wave_type, channel, encoding, bit_nr, datatype, rec_len, unit
            )

    return results


def _setup_curve_query(instr: PIControl, source: str, parameters: dict[str, JobParameters]) -> None:
    """Set up the instrument for the curve query operation."""
    # extract the job parameters
    _, channel, encoding, bit_nr, _, rec_len, _ = parameters[source]

    # Switch to the source and set up the data encoding
    instr.write(f"DATA:SOURCE {channel}")
    instr.write(f"DATA:ENC {encoding}")
    instr.write(f"WFMOUTPRE:BIT_NR {bit_nr}")

    # Set the start and stop point of the record
    rec_len = instr.query("HORIZONTAL:RECORDLENGTH?").strip()
    instr.write("DATA:START 1")
    instr.write(f"DATA:STOP {rec_len}")


def _post_process_analog(
    instr: PIControl,
    source: str,
    source_data: list[int | float],
) -> tuple[str, list[float]]:
    """Post processes analog channel data."""
    # Normal analog channels must have the vertical scale and offset applied
    offset = float(instr.query("WFMOUTPRE:YZERO?"))
    scale = float(instr.query("WFMOUTPRE:YMULT?"))
    source_data = [scale * i + offset for i in source_data]

    return source, source_data


def _post_process_digital_bits(
    sources: list[str], source: str, source_data: list[int], bit: int
) -> tuple[str, list[int]]:
    """Post processes digital channel data as separate bits."""
    # if the bit channel is available, decompose the data
    if (bit_channel := f"{source.split('_', maxsplit=1)[0]}_D{bit}") in sources:
        bit_data = [(i >> (2 * bit)) & 1 for i in source_data]
        return bit_channel, bit_data
    return "", []


def _post_process_digital_byte(source: str, source_data: list[int]) -> tuple[str, list[int]]:
    """Post processes digital channel data as a byte."""
    digital: list[int] = []
    for i in source_data:
        a: int = (
            (i & 0x4000) >> 7
            | (i & 0x1000) >> 6
            | (i & 0x400) >> 5
            | (i & 0x100) >> 4
            | (i & 0x40) >> 3
            | (i & 0x10) >> 2
            | (i & 0x4) >> 1
            | i & 0x1
        )
        digital.append(a)
    return source.split("_", maxsplit=1)[0], digital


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
    bytes_per_sample = {"FPBinary": 4, "RIBinary": 2}
    payload_length = bytes_per_sample[job.encoding] * job.record_length
    header_length = len(f"{payload_length}") + 3
    return header_length + payload_length


def get_data(
    instr: PIControl,
    sources: list[str],
    use_pbar: bool,
    decompose_dch: bool,
) -> Iterable[tuple[str, Sequence[float | int], str, Sequence[float], str]]:
    """Returns an iterator that yields the source data from the oscilloscope."""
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

    with tqdm(
        desc="Downloading",
        unit="B",
        total=total_bytes,
        disable=not use_pbar,
        unit_scale=True,
    ) as progress_bar:
        for source, job in jobs.items():
            _setup_curve_query(instr, source, jobs)

            # Read the waveform data sent by the instrument
            source_data: list[float | int] = cast(
                "list[float | int]",
                instr.query_binary(
                    query="CURV?",
                    datatype=job.data_type,
                    is_big_endian=True,
                    expect_termination=True,
                    monitoring_interface=cast("SupportsUpdate", cast("object", progress_bar)),
                ),
            )
            vert_unit = instr.query("WFMOUTPRE:YUNIT?".strip()).strip().strip('"')

            # Post process the waveform data
            if job.wave_type is WaveType.DIGITAL:
                # Digital channel to be decomposed into separate bits
                source_data_int = cast("list[int]", source_data)
                if decompose_dch:
                    for bit in range(8):
                        result = _post_process_digital_bits(sources, source, source_data_int, bit)
                        if result:
                            yield result[0], result[1], vert_unit, *_get_time_index(instr)

                # Digital channel to be converted into an 8-bit word
                else:
                    result = _post_process_digital_byte(
                        source,
                        source_data_int,
                    )
                    yield result[0], result[1], vert_unit, *_get_time_index(instr)
            elif job.wave_type is WaveType.ANALOG:
                result = _post_process_analog(instr, source, source_data)
                yield result[0], result[1], vert_unit, *_get_time_index(instr)
            elif job.wave_type is WaveType.MATH:
                yield source, source_data, vert_unit, *_get_time_index(instr)

    # Restore the acquisition state
    instr.write(f"ACQUIRE:STATE {acq_state}")
