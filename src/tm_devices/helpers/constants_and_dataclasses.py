"""Module containing constants and dataclasses for the `tm_devices` package."""

import warnings

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import (
    Annotated,
    Any,
    cast,
    Final,
    Literal,
    Optional,
    TYPE_CHECKING,
)

from dc_schema import SchemaAnnotation  # pyright: ignore[reportMissingTypeStubs]
from pyvisa import constants as pyvisa_constants

from tm_devices.helpers.dataclass_mixins import (
    AsDictionaryMixin,
    AsDictionaryUseEnumNameUseCustEnumStrValueMixin,
)
from tm_devices.helpers.enums import (
    ConnectionTypes,
    DeviceTypes,
    LoadImpedanceAFG,
    SupportedModels,
)
from tm_devices.helpers.logging import LoggingLevels
from tm_devices.helpers.standalone_helpers import (
    PYVISA_PY_BACKEND,
    validate_address,
)

if TYPE_CHECKING:
    from tm_data_types import (  # pyright: ignore[reportMissingTypeStubs]
        AnalogWaveform,
        DigitalWaveform,
    )


@dataclass(frozen=True)
class Waveforms:
    """Container for waveforms downloaded from a device.

    Waveforms are stored as [`tm_data_types`](https://github.com/tektronix/tm_data_types)
    objects keyed by source name, such as ``"CH1"``, ``"MATH1"``, or ``"DCH1"``. Analog and
    math sources are stored as ``AnalogWaveform`` objects, and digital sources are stored as
    ``DigitalWaveform`` objects containing all bits of the digital channel.

    Attributes:
        waveforms: The downloaded waveforms, keyed by source name.
        idn_string: The ``*IDN?`` response of the device the waveforms were downloaded from.
    """

    waveforms: "dict[str, AnalogWaveform | DigitalWaveform]" = field(
        default_factory=dict[str, "AnalogWaveform | DigitalWaveform"]
    )
    idn_string: str = ""

    def __post_init__(self) -> None:
        """Strip trailing EOL characters from the ``*IDN?`` response."""
        object.__setattr__(self, "idn_string", self.idn_string.rstrip("\r\n"))

    def __str__(self) -> str:
        """Summarize waveforms without printing every sample."""
        import numpy as np  # noqa: PLC0415

        from tm_data_types import (  # noqa: PLC0415  # pyright: ignore[reportMissingTypeStubs]
            DigitalWaveform,
        )

        preview_size = 5

        def preview(values: Any) -> str:
            array = np.asarray(values)
            shown: list[Any] = array[:preview_size].tolist()
            remaining = len(array) - len(shown)
            suffix = f" ... ({remaining} more)" if remaining else ""
            return f"{shown!r}{suffix}"

        lines = ["Waveforms:", f"  idn_string: {self.idn_string!r}"]
        for source, waveform in self.waveforms.items():
            lines.append(
                f"  {source}: {type(waveform).__name__}, {waveform.record_length} samples "
                f"(unit={waveform.y_axis_units!r}, time_unit={waveform.x_axis_units!r})"
            )
            lines.append(f"    time: {preview(waveform.normalized_horizontal_values)}")
            values = (
                waveform.y_axis_byte_values
                if isinstance(waveform, DigitalWaveform)
                else waveform.normalized_vertical_values
            )
            lines.append(f"    data: {preview(values)}")

        return "\n".join(lines)


@dataclass
class USBTMCConfiguration:
    """Dataclass for holding USBTMC configuration information.

    Each instance of the dataclass holds a Vendor ID and a Model ID to allow easier creation of
    USBTMC VISA resource expressions.
    """

    vendor_id: str
    """The hexadecimal Vendor ID used to create the USBTMC resource expression."""
    model_id: str
    """The hexadecimal Model ID used to create the USBTMC resource expression."""


class _ConfigEntryEnvStrMixin(AsDictionaryMixin):
    """Implements __str__ dunder method to format configuration information as an env variable.

    Handles nested classes through a prefix mapping stored in CONFIG_CLASS_STR_PREFIX_MAPPING.
    Changes to the mapping need to be reversible in the dm_config_parser which needs to bundle
    prefixed values under their own dictionary (to mimic the return type from the toml/yaml config
    files -> ``Dict[str, Union[str, int, Dict[str,...]]]``).

    So make sure to also modify DMConfigParser's _CONFIG_NESTED_DICT_MAPPING class property.
    """

    def __str__(self) -> str:
        """Return a single line of comma separated, key-value pairs for an environment variable."""
        ret_list: list[str] = []
        for key, val in self.to_dict(ignore_none=True).items():
            # must pull class type from actual value, not the to_dict()'s representation
            if (
                prefix := CONFIG_CLASS_STR_PREFIX_MAPPING.get(type(getattr(self, key)))  # pyright: ignore[reportUnknownArgumentType]
            ) is not None:
                if any(val.values()):
                    # still need to ignore the None values
                    str_pair = ",".join(
                        f"{prefix}{key2}={val2}" for key2, val2 in val.items() if val2 is not None
                    )
                else:
                    continue  # pragma: no cover
            else:
                str_pair = f"{key}={val}"
            ret_list.append(str_pair)
        return ",".join(ret_list)


@dataclass
class SerialConfig(AsDictionaryUseEnumNameUseCustEnumStrValueMixin, _ConfigEntryEnvStrMixin):
    """Serial configuration properties for connecting to a device over SERIAL (ASRL).

    Notes:
        - `baud_rate`: The baud rate controls the communication frequency.
            e.g. 9600
        - `data_bits`: The number of data bits in each character.
            One of [5, 6, 7, 8].
        - `flow_control`: Control for pausing/resuming data stream between slower devices.
            One of ``SerialConfig.FlowControl.[none|xon_xoff|dtr_dsr|rts_cts]``.
        - `parity`: Parity controls checksum bit (added to each data character) behavior.
            One of ``SerialConfig.Parity.[none|odd|even|mark|space]``.
        - `stop_bits`: Number of bits to use to indicate end of a character.
            One of ``SerialConfig.StopBits.[one|one_and_a_half|two]``.
        - `end_input`: Character(s) to indicate the end of a message transmission.
            One of ``SerialConfig.Termination.[termination_break|termination_char|last_bit|none]``.
    """

    FlowControl = pyvisa_constants.ControlFlow
    """A convenience enumeration listing the options for control flow for a serial device.

    It is used to set the
    [`flow_control`][tm_devices.helpers.constants_and_dataclasses.SerialConfig.flow_control]
    attribute when creating a
    [`SerialConfig`][tm_devices.helpers.constants_and_dataclasses.SerialConfig] object.
    """
    Parity = pyvisa_constants.Parity
    """A convenience enumeration listing the options for parity for a serial device.

    It is used to set the
    [`parity`][tm_devices.helpers.constants_and_dataclasses.SerialConfig.parity]
    attribute when creating a
    [`SerialConfig`][tm_devices.helpers.constants_and_dataclasses.SerialConfig] object.
    """
    StopBits = pyvisa_constants.StopBits
    """A convenience enumeration listing the options for stop bits for a serial device.

    It is used to set the
    [`stop_bits`][tm_devices.helpers.constants_and_dataclasses.SerialConfig.stop_bits]
    attribute when creating a
    [`SerialConfig`][tm_devices.helpers.constants_and_dataclasses.SerialConfig] object.
    """
    Termination = pyvisa_constants.SerialTermination
    """A convenience enumeration listing the available methods for terminating a serial transfer.

    It is used to set the
    [`end_input`][tm_devices.helpers.constants_and_dataclasses.SerialConfig.end_input]
    attribute when creating a
    [`SerialConfig`][tm_devices.helpers.constants_and_dataclasses.SerialConfig] object.
    """
    baud_rate: Annotated[
        Optional[int],
        SchemaAnnotation(
            description=(
                "The baud rate of the communication, this controls the communication frequency\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#serial_config"
            ),
        ),
    ] = None
    """The baud rate controls the communication frequency.

    This is a list of common baud rates:
    ``[115200, 57600, 38400, 19200, 9600, 4800, 2400, 1200, 600, 300]``
    """
    data_bits: Annotated[
        Optional[Literal[5, 6, 7, 8]],
        SchemaAnnotation(
            description=(
                "The number of data bits in each character\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#serial_config"
            ),
        ),
    ] = None
    """The number of data bits in each character.

    One of ``[5, 6, 7, 8]``.
    """
    flow_control: Annotated[
        Optional[FlowControl | Literal["none", "xon_xoff", "dtr_dsr", "rts_cts"]],
        SchemaAnnotation(
            description=(
                "The control for pausing/resuming data streaming between slower devices\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#serial_config"
            ),
        ),
    ] = None
    """Control for pausing/resuming data stream between slower devices.

    One of ``SerialConfig.FlowControl.[none|xon_xoff|dtr_dsr|rts_cts]``.
    """
    parity: Annotated[
        Optional[Parity | Literal["none", "odd", "even", "mark", "space"]],
        SchemaAnnotation(
            description=(
                "Define if and where a checksum bit should be added to each data character\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#serial_config"
            ),
        ),
    ] = None
    """Parity adds a checksum bit to each data character.

    This checksum bit enables the target device to determine whether the data was received
    correctly. The parity is used with every frame transmitted and received on a serial session.

    One of ``SerialConfig.Parity.[none|odd|even|mark|space]``.
    """
    stop_bits: Annotated[
        Optional[StopBits | Literal["one", "one_and_a_half", "two"]],
        SchemaAnnotation(
            description=(
                "The number of bits to use to indicate the end of a frame/character\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#serial_config"
            ),
        ),
    ] = None
    """Number of bits to use to indicate end of a character.

    The number of stop bits that indicate the end of a frame on a serial resource.

    One of ``SerialConfig.StopBits.[one|one_and_a_half|two]``.
    """
    end_input: Annotated[
        Optional[
            Termination | Literal["termination_break", "termination_char", "last_bit", "none"]
        ],
        SchemaAnnotation(
            description=(
                "The specific character(s) that indicate the end of a message transmission\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#serial_config"
            ),
        ),
    ] = None
    """Character(s) to indicate the end of a message transmission.

    One of ``SerialConfig.Termination.[termination_break|termination_char|last_bit|none]``.
    """

    def __post_init__(self) -> None:
        """Convert from string to expected type and translate enum string names into the values."""
        if isinstance(self.baud_rate, str):
            self.baud_rate = int(self.baud_rate)
        if isinstance(self.data_bits, str):
            self.data_bits = cast("Literal[5, 6, 7, 8]", int(self.data_bits))
        if isinstance(self.flow_control, str):
            self.flow_control = getattr(self.FlowControl, self.flow_control)
        if isinstance(self.parity, str):
            self.parity = getattr(self.Parity, self.parity)
        if isinstance(self.stop_bits, str):
            self.stop_bits = getattr(self.StopBits, self.stop_bits)
        if isinstance(self.end_input, str):
            self.end_input = getattr(self.Termination, self.end_input)

    class SchemaConfig:  # pylint: disable=too-few-public-methods
        """Schema configuration for the SerialConfig dataclass."""

        annotation: Any = SchemaAnnotation(title="")


# pylint: disable=too-many-instance-attributes
@dataclass(frozen=True)
class DeviceConfigEntry(AsDictionaryUseEnumNameUseCustEnumStrValueMixin, _ConfigEntryEnvStrMixin):
    """Dataclass for holding configuration information for a single device."""

    device_type: Annotated[
        DeviceTypes,
        SchemaAnnotation(
            description=(
                "The specific type of device to connect to\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#device_type"
            ),
        ),
    ]
    """The specific device type defined in the config entry."""
    address: Annotated[
        str,
        SchemaAnnotation(
            description=(
                "The address to use to connect to the device\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#address"
            ),
        ),
    ]
    """The address used to connect to the device.

    Notes:
        - TCPIP: IP address or the hostname.
        - SOCKET: IP address or the hostname (must define `lan_port` field).
        - REST_API: IP address or the hostname (must define `lan_port` field).
        - SERIAL/ASRL: serial COM port number (as a string).
        - GPIB: the GPIB address number (as a string).
        - USB: use expression format `f"{model}-{serial_number}"` (ex: `"MSO24-ABC0123"`).
    """
    connection_type: Annotated[
        ConnectionTypes,
        SchemaAnnotation(
            description=(
                "The connection type to use to connect with the device\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#connection_type"
            ),
        ),
    ] = ConnectionTypes.TCPIP
    """The specific type of connection defined in the config entry."""
    alias: Annotated[
        Optional[str],
        SchemaAnnotation(
            description=(
                "An alias used to access the device via the DeviceManager\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#alias"
            ),
        ),
    ] = None
    """An optional key/name used to retrieve this devices from the DeviceManager."""
    lan_port: Annotated[
        Optional[int],
        SchemaAnnotation(
            description=(
                "The LAN port number to connect on, used for SOCKET/REST_API connections\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#lan_port"
            ),
        ),
    ] = None
    """The port number to connect on, used for SOCKET/REST_API connections."""
    lan_device_endpoint: Annotated[
        Optional[str],
        SchemaAnnotation(
            description=(
                "The LAN device endpoint (e.g. 'inst0') to connect via, used for TCPIP connections\n"  # noqa: E501
                "https://tm-devices.readthedocs.io/stable/configuration/#lan_device_endpoint"
            ),
        ),
    ] = None
    """The LAN device endpoint to connect on, used for TCPIP connections (defaults to 'inst0')."""
    serial_config: Annotated[
        Optional[SerialConfig],
        SchemaAnnotation(
            description=(
                "The configuration options for SERIAL (ASRL) connections\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#serial_config"
            ),
        ),
    ] = None
    """Serial configuration properties for connecting to a device over SERIAL (ASRL)."""
    device_driver: Annotated[
        Optional[str],
        SchemaAnnotation(
            description=(
                "The name of a specific device driver class to use for the device, only used for "
                "REST_API connections\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#device_driver"
            ),
        ),
    ] = None
    """The name of the Python driver to use for the device (required for connection_type=REST_API, ignored otherwise)."""  # noqa: E501
    gpib_board_number: Annotated[
        Optional[int],
        SchemaAnnotation(
            description=(
                "The GPIB board number to use, only used for GPIB connections\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#gpib_board_number"
            ),
        ),
    ] = None
    """The GPIB board number (also referred to as a controller) to be used when making a GPIB connection (defaults to 0)."""  # noqa: E501

    # pylint: disable=too-many-branches
    def __post_init__(self) -> None:  # noqa: PLR0912, C901
        """Validate data after creation.

        Raises:
            TypeError: Indicates a bad enum type.
            ValueError: Indicates a bad input value.
        """
        # manually handle type conversion from parsing from config file
        # (this is the correct way to edit the frozen data)
        if self.lan_port is not None and isinstance(self.lan_port, str):
            object.__setattr__(self, "lan_port", int(self.lan_port))
        if not isinstance(self.address, str):  # pyright: ignore[reportUnnecessaryIsInstance]
            object.__setattr__(self, "address", str(self.address))

        # Validate the connection and interface types
        try:
            # device and connections are inside this try clause to raise a TypeError on bad values.
            # Convert them from strings (parsed from config/env) to appropriate enum value.
            if not isinstance(self.device_type, DeviceTypes):  # pyright: ignore[reportUnnecessaryIsInstance]
                object.__setattr__(self, "device_type", DeviceTypes(self.device_type))
            if not isinstance(self.connection_type, ConnectionTypes):  # pyright: ignore[reportUnnecessaryIsInstance]
                object.__setattr__(self, "connection_type", ConnectionTypes(self.connection_type))
        except ValueError as error:
            # this is from an invalid enum name
            raise TypeError(*error.args)  # noqa: B904

        # Validate the GPIB board number
        if (
            self.connection_type == ConnectionTypes.GPIB
            and not isinstance(self.gpib_board_number, int)
            and self.gpib_board_number is not None
        ):
            try:
                # noinspection PyTypeChecker
                object.__setattr__(self, "gpib_board_number", int(self.gpib_board_number))
            except ValueError:
                msg = (
                    f'"{self.gpib_board_number}" is not a valid GPIB board number, '
                    f"valid board numbers must be integers."
                )
                raise ValueError(msg)  # noqa: B904

        if (
            self.gpib_board_number is not None
            and not MIN_GPIB_BOARD_NUMBER <= self.gpib_board_number <= MAX_GPIB_BOARD_NUMBER
        ):
            msg = (
                f'The GPIB board number of "{self.gpib_board_number}" is not a valid board number. '
                f"The valid board number range is "
                f"{MIN_GPIB_BOARD_NUMBER} <= gpib_board_number <= {MAX_GPIB_BOARD_NUMBER}."
            )
            raise ValueError(msg)

        # While a SerialConfig is not frozen, if not created here then it cannot be added later.
        # A serial_config must be created if the connection_type is SERIAL (ASRL).
        if self.connection_type == ConnectionTypes.SERIAL and self.serial_config is None:
            object.__setattr__(self, "serial_config", SerialConfig())

        if self.device_type not in VALID_DEVICE_CONNECTION_TYPES:
            msg = (
                f"{self.device_type.name} is not a valid device type. Valid device types: "
                f"{VALID_DEVICE_CONNECTION_TYPES}"
            )
            raise TypeError(msg)
        if self.connection_type not in VALID_DEVICE_CONNECTION_TYPES[self.device_type]:
            msg = (
                f"{self.connection_type.name} is not a valid "
                f"{self.device_type} connection type. Valid connection types: "
                f"{[x.name for x in VALID_DEVICE_CONNECTION_TYPES[self.device_type]]}"
            )
            raise TypeError(msg)

        # Check if a specific device driver is needed to be specified
        if self.connection_type == ConnectionTypes.REST_API and self.device_driver is None:
            msg = (
                f'Device configuration entry "{self}" specified a '
                f"REST_API connection without providing the Python device driver name to use."
            )
            raise ValueError(msg)

        if self.connection_type == ConnectionTypes.SOCKET and self.lan_port is None:
            msg = (
                f'Device configuration entry "{self}" specified a '
                f"socket connection without a port number."
            )
            raise ValueError(msg)

        # validate address
        try:
            if self.connection_type in [
                ConnectionTypes.TCPIP,
                ConnectionTypes.SOCKET,
                ConnectionTypes.REST_API,
            ]:
                validate_address(self.address)
            elif (  # pylint: disable=too-many-boolean-expressions
                (self.connection_type == ConnectionTypes.USB and "-" not in self.address)
                or (self.connection_type == ConnectionTypes.SERIAL and not self.address.isdigit())
                or (
                    self.connection_type == ConnectionTypes.GPIB
                    and not (
                        self.address.isdigit()
                        and MIN_GPIB_ADDRESS <= int(self.address) <= MAX_GPIB_ADDRESS
                    )
                )
            ):
                raise ValueError  # noqa: TRY301
        except ValueError as exc:
            msg = f"""Found invalid value of `address={self.address}`
        Must provide an valid address format for the `connection_type={self.connection_type.value}':
            TCPIP: IP address or the hostname.
            SOCKET: IP address or the hostname (must define `lan_port` field).
            REST_API: IP address or the hostname (must define `lan_port` field).
            SERIAL/ASRL: serial COM port number.
            GPIB: address number ({MIN_GPIB_ADDRESS} <= n <= {MAX_GPIB_ADDRESS}).
            USB: use expression format "<model>-<serial_number>" (ex: "MSO24-ABC0123").
                """
            raise ValueError(msg) from exc

        # Validate serial config
        if self.serial_config is not None:
            # make sure serial attributes with integer input are in valid range
            if (
                self.serial_config.baud_rate is not None
                and self.serial_config.baud_rate not in VALID_SERIAL_BAUD
            ):
                msg = (
                    f"Unexpected baud rate of {self.serial_config.baud_rate}, "
                    f"must be in {sorted(VALID_SERIAL_BAUD)}"
                )
                raise ValueError(msg)
            if (
                self.serial_config.data_bits is not None
                and self.serial_config.data_bits not in VALID_SERIAL_DATA_BITS
            ):
                msg = (
                    f"Unexpected data bits of {self.serial_config.data_bits}, "
                    f"must be in {sorted(VALID_SERIAL_DATA_BITS)}"
                )
                raise ValueError(msg)

    def get_address_expression(self) -> str:
        """Return an address expression.

        This is not the resource expression, it is used to help catch duplicate addresses.
        """
        return (
            self.connection_type.value + " " + self.address + ""
            if self.lan_port is None
            else f":{self.lan_port}"
        )

    def get_visa_resource_expression(self) -> str:
        """Construct the VISA resource expression for the device.

        Example visa expressions:

            - TCPIP0::MSO58-3000260::instr0::INSTR
            - USB0::0x0699::0x0522::3000260::INSTR
            - TCPIP0::192.168.0.1::4000::SOCKET
            - ASRL3::INSTR  (serial on COM port 3)

        Returns:
            A string containing the VISA resource expression.

        Raises:
            NotImplementedError: Indicates that the USBTMC lookup dictionary needs to be
                updated to support the current device.
            ValueError: Indicates that the connection type specified in the config is not valid.
        """
        # If USBTMC for the address check if connected
        if self.connection_type == ConnectionTypes.USB:
            full_model, serial = self.address.split("-", 1)
            # local import here to avoid circular imports
            # pylint: disable=cyclic-import
            from tm_devices.helpers.functions import get_model_series  # noqa: PLC0415

            model_series = get_model_series(full_model)
            model_id_lookup = {
                **_externally_registered_usbtmc_model_id_lookup,
                **_USB_MODEL_ID_STR_LOOKUP,
            }
            try:
                usbtmc_config = model_id_lookup[model_series]

                # This commented out block of code can help deal with devices where the specific
                # model number is the USBTMC model_id but the Python driver is shared between
                # multiple model numbers. It is currently not needed, if this is needed in the
                # future this code block can be uncommented.
                # RELIC # if usbtmc_config.model_id == _USBTMC_UNKNOWN_MODEL:
                # RELIC #     usbtmc_config = USBTMCConfiguration(
                # RELIC #         vendor_id=usbtmc_config.vendor_id,
                # RELIC #         model_id="0x" + (full_model.split(" ", maxsplit=1)[-1])[:4],
                # RELIC #     )

                resource_expr = (
                    f"USB0::{usbtmc_config.vendor_id}::{usbtmc_config.model_id}::{serial}::0::INSTR"
                )
            except KeyError as exc:
                msg = (
                    f"USBTMC model ID has not been configured for the "
                    f"{model_series} model series\nconfig = {self}"
                )
                raise NotImplementedError(msg) from exc
        elif self.connection_type == ConnectionTypes.SOCKET:
            resource_expr = f"TCPIP0::{self.address}::{self.lan_port}::SOCKET"
        elif self.connection_type == ConnectionTypes.TCPIP:
            # Set the LAN device endpoint to "inst0" if one is not provided
            lan_device_endpoint = (
                "inst0" if self.lan_device_endpoint is None else self.lan_device_endpoint
            )
            resource_expr = f"TCPIP0::{self.address}::{lan_device_endpoint}::INSTR"
        elif self.connection_type == ConnectionTypes.SERIAL:
            resource_expr = f"ASRL{self.address}::INSTR"
        elif self.connection_type == ConnectionTypes.MOCK:  # pragma: no cover
            resource_expr = f"MOCK0::{self.address}::INSTR"
        elif self.connection_type == ConnectionTypes.GPIB:
            gpib_board_number = 0 if self.gpib_board_number is None else self.gpib_board_number
            resource_expr = f"GPIB{gpib_board_number}::{self.address}::INSTR"
        else:
            msg = (
                f"{self.connection_type.value} is not a valid connection type for a VISA resource."
            )
            raise ValueError(msg)
        return resource_expr

    class SchemaConfig:  # pylint: disable=too-few-public-methods
        """Schema configuration for the DeviceConfigEntry dataclass."""

        annotation: Any = SchemaAnnotation(title="")


@dataclass
class DMConfigOptions(AsDictionaryMixin):
    """Device Management Configuration options."""

    standalone: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Deprecated, use `visa_library` instead. "
                "Indicate if PyVISA-py's pure Python VISA backend should be used\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#standalone"
            ),
        ),
    ] = None
    """An option indicating to use PyVISA-py's pure Python VISA backend.

    Deprecated, use
    [`visa_library`][tm_devices.helpers.constants_and_dataclasses.DMConfigOptions.visa_library]
    instead.
    """
    setup_cleanup: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if a device's `cleanup()` method should be run when opening "
                "the connection\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#setup_cleanup"
            ),
        ),
    ] = None
    """An option indicating to run a device's ``cleanup()`` method when opening the connection."""
    teardown_cleanup: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if a device's `cleanup()` method should be run when closing "
                "the connection\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#teardown_cleanup"
            ),
        ),
    ] = None
    """An option indicating to run a device's ``cleanup()`` method when closing the connection."""
    verbose_mode: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if more verbose output should be printed to stdout instead of "
                "just the log file\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#verbose_mode"
            ),
        ),
    ] = None
    """A verbosity flag to turn on more printouts to stdout."""
    disable_command_verification: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if command verification should be disabled for all devices\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#disable_command_verification"
            ),
        ),
    ] = None
    """A flag that disables command verification for all devices.

    This can have the effect of speeding up automation scripts by no longer checking each command
    after it is sent via the `.set_and_check()` method.
    """
    verbose_visa: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if verbose VISA logging should be printed to stdout instead of "
                "just the log file\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#verbose_visa"
            ),
        ),
    ] = None
    """A verbosity flag to enable extremely verbose VISA logging to stdout."""
    retry_visa_connection: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if the VISA connection attempt should be retried after a failure\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#retry_visa_connection"
            ),
        ),
    ] = None
    """A flag to enable retrying the first VISA connection attempt."""
    default_visa_timeout: Annotated[
        Optional[int],
        SchemaAnnotation(
            description=(
                "The default VISA timeout value (in milliseconds) to use when creating "
                "VISA connections\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#default_visa_timeout"
            ),
        ),
    ] = None
    """A default VISA timeout value (in milliseconds) to use when creating VISA connections.

    When this option is not set, a default value of 5000 milliseconds (5 seconds) is used.
    """
    check_for_updates: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if the package should check for updates on creation of the "
                "DeviceManager\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#check_for_updates"
            ),
        ),
    ] = None
    """A flag indicating if a check for updates for the package should be performed on creation of the DeviceManager."""  # noqa: E501
    log_console_level: Annotated[
        Optional[str],
        SchemaAnnotation(
            description=(
                "Set the logging level for the console\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#log_console_level"
            ),
        ),
    ] = None
    """The logging level to set for the console.

    One of `["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL", "NONE"]`, see the
    [`LoggingLevels`][tm_devices.helpers.logging.LoggingLevels] enum for details.
    Defaults to `"INFO"`. See the
    [`configure_logging()`][tm_devices.helpers.logging.configure_logging] function for more
    information.
    """
    log_file_level: Annotated[
        Optional[str],
        SchemaAnnotation(
            description=(
                "Set the logging level for the log file\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#log_file_level"
            ),
        ),
    ] = None
    """The logging level to set for the log file.

    One of `["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL", "NONE"]`, see the
    [`LoggingLevels`][tm_devices.helpers.logging.LoggingLevels] enum for details.
    Defaults to `"DEBUG"`. See the
    [`configure_logging()`][tm_devices.helpers.logging.configure_logging] function for more
    information.
    """
    log_file_directory: Annotated[
        Optional[str],
        SchemaAnnotation(
            description=(
                "Set the directory to save log files to\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#log_file_directory"
            ),
        ),
    ] = None
    """The directory to save log files to.

    Defaults to "./logs". See the
    [`configure_logging()`][tm_devices.helpers.logging.configure_logging] function for more
    information and default values.
    """
    log_file_name: Annotated[
        Optional[str],
        SchemaAnnotation(
            description=(
                "Set the name of the log file to save the logs to\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#log_file_name"
            ),
        ),
    ] = None
    """The name of the log file to save the logs to.

    Defaults to a timestamped filename with the .log extension. See the
    [`configure_logging()`][tm_devices.helpers.logging.configure_logging] function for more
    information and default values.
    """
    log_colored_output: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if colored output should be used for the console logging\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#log_colored_output"
            ),
        ),
    ] = None
    """Whether to use colored output from the `colorlog` package for the console.

    Defaults to False. See the [`configure_logging()`][tm_devices.helpers.logging.configure_logging]
    function for more information and default values.
    """
    log_pyvisa_messages: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if PyVISA logs should be included in the log file\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#log_pyvisa_messages"
            ),
        ),
    ] = None
    """Whether to include logs from the `pyvisa` package in the log file.

    Defaults to False. See the [`configure_logging()`][tm_devices.helpers.logging.configure_logging]
    function for more information and default values.
    """
    log_uncaught_exceptions: Annotated[
        Optional[bool],
        SchemaAnnotation(
            description=(
                "Indicate if uncaught exceptions should be logged to "
                "the log file with full tracebacks\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#log_uncaught_exceptions"
            )
        ),
    ] = None
    """Whether to log uncaught exceptions to the log file with full tracebacks.

    This behavior also reduces the traceback size of exceptions in the console. Setting
    [`log_file_level`][tm_devices.helpers.constants_and_dataclasses.DMConfigOptions.log_file_level]
    to `"NONE"` will disable this feature regardless of the value of
    [`log_uncaught_exceptions`][tm_devices.helpers.constants_and_dataclasses.DMConfigOptions.log_uncaught_exceptions].

    Defaults to True. See the [`configure_logging()`][tm_devices.helpers.logging.configure_logging]
    function for more information and default values.
    """
    visa_library: Annotated[
        Optional[str],
        SchemaAnnotation(
            description=(
                "The VISA library to use when connecting to devices, as a PyVISA backend string "
                '(for example `"@py"` or `"@ivi"`) or the path to a VISA library file\n'
                "https://tm-devices.readthedocs.io/stable/configuration/#visa_library"
            ),
        ),
    ] = None
    """The VISA library to use when connecting to devices.

    The value is passed directly to PyVISA when it creates the VISA resource manager. Common
    values are `"@ivi"` for the VISA library installed on the system, `"@py"` for PyVISA-py
    (which needs no separate VISA installation), or the full path to a VISA library file.

    When this option is not set, PyVISA uses the system's default VISA library and falls back to
    PyVISA-py if none is installed.
    """

    def __post_init__(self) -> None:
        """Validate data after creation.

        Raises:
            ValueError: Indicates a bad input value.
        """
        for attribute in ("log_console_level", "log_file_level"):
            try:
                if (value := getattr(self, attribute)) is not None:
                    _ = LoggingLevels(value)
            except ValueError as error:
                msg = (
                    f'Invalid value for {attribute}: "{getattr(self, attribute)}". '
                    f"Valid values are {LoggingLevels.list_values()}"
                )
                raise ValueError(msg) from error

        if self.standalone is not None:
            deprecation_msg = (
                "`standalone` is deprecated. Use the `visa_library` option instead. "
                f'(visa_library="{PYVISA_PY_BACKEND}" is equivalent to standalone=True.)'
            )
            warnings.warn(deprecation_msg, DeprecationWarning, stacklevel=2)

    def __str__(self) -> str:
        """Complete config entry line for an environment variable."""
        return ",".join(
            [
                opt_key.upper() + (f"={opt_val}" if not isinstance(opt_val, bool) else "")
                for opt_key, opt_val in self.to_dict(ignore_none=True).items()
                if opt_val
            ]
        )

    class SchemaConfig:  # pylint: disable=too-few-public-methods
        """Schema configuration for the DMConfigOptions dataclass."""

        annotation: Any = SchemaAnnotation(title="")


@dataclass
class TMDevicesConfigFileSchema:
    """Configuration file schema for the tm_devices package."""

    devices: Annotated[
        list[DeviceConfigEntry],
        SchemaAnnotation(
            description=(
                "A list of devices for the DeviceManager to connect to\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#device-configuration"
            ),
        ),
    ] = field(default_factory=list[DeviceConfigEntry])
    """A list of devices for the DeviceManager to connect to."""
    options: Annotated[
        DMConfigOptions,
        SchemaAnnotation(
            description=(
                "The options controlling the behavior of the tm_devices package\n"
                "https://tm-devices.readthedocs.io/stable/configuration/#general-configuration-options"
            ),
        ),
    ] = field(default_factory=DMConfigOptions)
    """The options controlling the behavior of the tm_devices package."""

    class SchemaConfig:  # pylint: disable=too-few-public-methods
        """Schema configuration for the TMDevicesConfigFileSchema dataclass."""

        annotation: Any = SchemaAnnotation(
            title="tm_devices Configuration File JSON Schema",
            description=(
                "Configuration options for the tm_devices Python package\n"
                "https://github.com/tektronix/tm_devices"
            ),
        )


###############################################################################
#                                CONSTANTS
###############################################################################
# don't include this in the __init__
MIN_GPIB_ADDRESS: Final[int] = 0
# don't include this in the __init__
MAX_GPIB_ADDRESS: Final[int] = 30
# don't include this in the __init__
MAX_GPIB_BOARD_NUMBER: Final[int] = 32
# don't include this in the __init__
MIN_VGPIB_BOARD_NUMBER: Final[int] = 8
# don't include this in the __init__
MIN_GPIB_BOARD_NUMBER: Final[int] = 0
# don't include this in the __init__
CONFIG_CLASS_STR_PREFIX_MAPPING: Final = MappingProxyType({SerialConfig: "serial_"})
# don't include this in the __init__
VALID_SERIAL_BAUD: Final[frozenset[int]] = frozenset(
    [
        300,
        600,
        1200,
        2400,
        4800,
        9600,
        14400,
        19200,
        28800,
        31250,
        38400,
        57600,
        115200,
    ]
)
# don't include this in the __init__
VALID_SERIAL_DATA_BITS: Final[frozenset[int]] = frozenset([5, 6, 7, 8])

VALID_DEVICE_CONNECTION_TYPES: Final[Mapping[DeviceTypes, tuple[ConnectionTypes, ...]]] = (
    MappingProxyType(
        {
            DeviceTypes.AFG: (
                ConnectionTypes.TCPIP,
                ConnectionTypes.USB,
                ConnectionTypes.SOCKET,
                ConnectionTypes.SERIAL,
                ConnectionTypes.GPIB,
            ),
            DeviceTypes.AWG: (
                ConnectionTypes.TCPIP,
                ConnectionTypes.USB,
                ConnectionTypes.SOCKET,
                ConnectionTypes.SERIAL,
                ConnectionTypes.GPIB,
            ),
            DeviceTypes.DAQ: (
                ConnectionTypes.TCPIP,
                ConnectionTypes.USB,
                ConnectionTypes.GPIB,
                ConnectionTypes.SERIAL,
            ),
            DeviceTypes.DMM: (
                ConnectionTypes.TCPIP,
                ConnectionTypes.USB,
                ConnectionTypes.SOCKET,
                ConnectionTypes.SERIAL,
                ConnectionTypes.GPIB,
            ),
            # Connection type added for MF.
            DeviceTypes.MF: (
                ConnectionTypes.TCPIP,
                ConnectionTypes.USB,
                ConnectionTypes.SOCKET,
            ),
            DeviceTypes.MT: (ConnectionTypes.REST_API,),
            DeviceTypes.PSU: (
                ConnectionTypes.TCPIP,
                ConnectionTypes.USB,
                ConnectionTypes.SOCKET,
                ConnectionTypes.SERIAL,
                ConnectionTypes.GPIB,
            ),
            DeviceTypes.SCOPE: (
                ConnectionTypes.TCPIP,
                ConnectionTypes.USB,
                ConnectionTypes.SOCKET,
                ConnectionTypes.SERIAL,
                ConnectionTypes.GPIB,
                ConnectionTypes.MOCK,
            ),
            DeviceTypes.SMU: (
                ConnectionTypes.TCPIP,
                ConnectionTypes.USB,
                ConnectionTypes.SOCKET,
                ConnectionTypes.SERIAL,
                ConnectionTypes.GPIB,
            ),
            DeviceTypes.SS: (
                ConnectionTypes.TCPIP,
                ConnectionTypes.USB,
                ConnectionTypes.SOCKET,
                ConnectionTypes.GPIB,
            ),
            DeviceTypes.UNSUPPORTED: tuple(ConnectionTypes),
        }
    )
)
"""Mapping of each device type to its supported connection types.

Any additions to this class need to be added to the [`tm_devices.helpers.enums.DeviceTypes`][] enum
as well.
"""

# USBTMC configuration defines
TEKTRONIX_USBTMC_VENDOR_ID: Final[str] = "0x0699"
"""The USBTMC Vendor ID for Tektronix devices."""
KEITHLEY_USBTMC_VENDOR_ID: Final[str] = "0x05E6"
"""The USBTMC Vendor ID for Keithley devices."""
USB_MODEL_ID_LOOKUP: Final[Mapping[SupportedModels, USBTMCConfiguration]] = MappingProxyType(
    {
        SupportedModels.MDO3: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x052C"
        ),
        SupportedModels.MDO3K: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0408"
        ),
        SupportedModels.MSO2: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0105"
        ),
        SupportedModels.MSO2KB: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x03A4"
        ),
        SupportedModels.MSO4: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0527"
        ),
        SupportedModels.MSO4B: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0527"
        ),
        SupportedModels.MSO5: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0522"
        ),
        SupportedModels.MSO5B: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0522"
        ),
        SupportedModels.MSO5LP: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0529"
        ),
        SupportedModels.MSO6: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0528"
        ),
        SupportedModels.MSO6B: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0530"
        ),
        SupportedModels.LPD6: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x052F"
        ),
        SupportedModels.DPO7AX: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0532"
        ),
        SupportedModels.AFG3K: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0345"
        ),
        SupportedModels.AFG31021: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0355"
        ),
        SupportedModels.AFG31022: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0356"
        ),
        SupportedModels.AFG31051: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0357"
        ),
        SupportedModels.AFG31052: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0358"
        ),
        SupportedModels.AFG31101: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0359"
        ),
        SupportedModels.AFG31102: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x035A"
        ),
        SupportedModels.AFG31151: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x035B"
        ),
        SupportedModels.AFG31152: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x035C"
        ),
        SupportedModels.AFG31251: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x035D"
        ),
        SupportedModels.AFG31252: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x035E"
        ),
        SupportedModels.SMU2450: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2450"
        ),
        SupportedModels.SMU2460: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2460"
        ),
        SupportedModels.SMU2461: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2461"
        ),
        SupportedModels.SMU2470: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2470"
        ),
        SupportedModels.SMU2601A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2601"
        ),
        SupportedModels.SMU2602A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2602"
        ),
        SupportedModels.SMU2604A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2604"
        ),
        SupportedModels.SMU2611A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2611"
        ),
        SupportedModels.SMU2612A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2612"
        ),
        SupportedModels.SMU2614A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2614"
        ),
        SupportedModels.SMU2634A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2634"
        ),
        SupportedModels.SMU2635A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2635"
        ),
        SupportedModels.SMU2636A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2636"
        ),
        SupportedModels.SMU2601B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2601"
        ),
        SupportedModels.SMU2602B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2602"
        ),
        SupportedModels.SMU2604B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2604"
        ),
        SupportedModels.SMU2606B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2606"
        ),
        SupportedModels.SMU2611B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2611"
        ),
        SupportedModels.SMU2612B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2612"
        ),
        SupportedModels.SMU2614B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2614"
        ),
        SupportedModels.SMU2634B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2634"
        ),
        SupportedModels.SMU2635B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2635"
        ),
        SupportedModels.SMU2636B: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2636"
        ),
        SupportedModels.PSU2200: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2200"
        ),
        SupportedModels.PSU2220: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2220"
        ),
        SupportedModels.PSU2230: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2230"
        ),
        SupportedModels.PSU2231: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2231"
        ),
        SupportedModels.PSU2231A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2231"
        ),
        SupportedModels.PSU2280: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2280"
        ),
        SupportedModels.PSU2281: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x2281"
        ),
        SupportedModels.AWG5200: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0503"
        ),
        SupportedModels.AWG70KA: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0503"
        ),
        SupportedModels.AWG70KB: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x0503"
        ),
        SupportedModels.SS3706A: USBTMCConfiguration(
            vendor_id=KEITHLEY_USBTMC_VENDOR_ID, model_id="0x3706"
        ),
        SupportedModels.MP5103: USBTMCConfiguration(
            vendor_id=TEKTRONIX_USBTMC_VENDOR_ID, model_id="0x5103"
        ),
    }
)
"""A mapping of device model series to their USBTMC connection information.

This lists the natively supported USBTMC connections of `tm_devices`, use
[``register_additional_usbtmc_model_series()``][tm_devices.helpers.functions.register_additional_usbtmc_mapping]
to register USBTMC connection information for devices not listed here.
"""

LOAD_IMPEDANCE_LOOKUP: Final[Mapping[float | str, LoadImpedanceAFG]] = MappingProxyType(
    {
        9.97e37: LoadImpedanceAFG.HIGHZ,
        1.0e6: LoadImpedanceAFG.HIGHZ,
        "HIGHZ": LoadImpedanceAFG.HIGHZ,
        50.0: LoadImpedanceAFG.FIFTY,
        "FIFTY": LoadImpedanceAFG.FIFTY,
    }
)
"""Conversions of literal values representing impedances to Enum values representing impedances."""


####################################################################################################
# Private Attributes
####################################################################################################
_externally_registered_usbtmc_model_id_lookup: dict[str, USBTMCConfiguration] = {}
_USB_MODEL_ID_STR_LOOKUP: Mapping[str, USBTMCConfiguration] = MappingProxyType(
    {key.value: value for key, value in USB_MODEL_ID_LOOKUP.items()}
)
