# Basic Usage

A collection of examples showing the basics of how to use `tm_devices` in a
project.

## List available VISA devices

This will print the available VISA devices to the console when run from a shell terminal.

```console
$ list-visa-resources
[
  "TCPIP0::192.168.0.1::inst0::INSTR",
  "ASRL4::INSTR"
]
```

## Adding devices

Configure device connections as needed using the
[config file](configuration.md#config-file), an
[environment variable](configuration.md#environment-variable), or
via [Python code](configuration.md#python-code) (shown here). See the
[Configuration guide](configuration.md) for more information on how to
configure devices to connect with.

```python
# fmt: off
--8<-- "examples/miscellaneous/adding_devices.py"
```

## Access a module in a mainframe

The `DeviceManager` can be used to connect to a Mainframe, and then its modules' commands can be accessed via the Mainframe driver object.

```python
# fmt: off
--8<-- "examples/mainframes/psu_modules/access_mainframe_and_psu_module.py"
```

## VISA backend selection

The [`DeviceManager`][tm_devices.DeviceManager] can be configured to use VISA backends from different VISA implementations.

```python
# fmt: off
--8<-- "examples/miscellaneous/visa_connection_selectivity.py"
```

## Alias usage

Devices can be given custom alias names and can be referenced by that alias.

```python
# fmt: off
--8<-- "examples/miscellaneous/alias_usage.py"
```

## Adding devices with environment variables

Device configuration information can be defined in an
[environment variable](configuration.md#environment-variable), usually done
outside the Python code for ease of automation
(shown inside the Python code here for demonstration purposes).

```python
# fmt: off
--8<-- "examples/miscellaneous/adding_devices_with_env_var.py"
```

## Customize logging and console output

The amount of console output and logging saved to the log file can be customized as needed. This
configuration can be done in the Python code itself as demonstrated here, or by using the
[config file](configuration.md#general-configuration-options) or
[environment variable](configuration.md#environment-variable). See the
[`configure_logging()` API documentation][tm_devices.helpers.logging.configure_logging] for more
details about logging configuration.

!!! important

    If any configuration is performed in the Python code prior to instantiating the
    [`DeviceManager`][tm_devices.DeviceManager], all other logging configuration methods
    (config file, env var) will be ignored.

```python
# fmt: off
--8<-- "examples/miscellaneous/customize_logging.py"
```

## Disable command checking

This removes an extra query that verifies the property was set to the expected
value. This can be disabled at the device level or disabled for all devices by
disabling verification via the device manager.

```python
# fmt: off
--8<-- "examples/miscellaneous/disable_command_verification.py"
```

## Generate a signal using the Internal AFG

Use the Internal AFG to generate a 1 V, 10 MHz square wave with a 200 mV offset
on CH1 of the SCOPE.

- Requires a SCOPE with a license for the Internal AFG.
- Requires the Internal AFG output to be connected to CH1 on the SCOPE

```python
# fmt: off
--8<-- "examples/scopes/tekscope/generate_internal_afg_signal.py"
```

## Save a screenshot from the device to the local machine

`tm_devices` provides the ability to save a screenshot with device drivers that inherit from the
[`ScreenCaptureMixin`][tm_devices.driver_mixins.abstract_device_functionality.screen_capture_mixin.ScreenCaptureMixin],
and then copy that screenshot to the local machine running the Python script.

```python
# fmt: off
--8<-- "examples/scopes/tekscope/save_screenshot.py"
```

## Curve query saved to csv

Perform a curve query and save the results to a csv file.

- Requires an AFG connected to channel 1 on a SCOPE.

```python
# fmt: off
--8<-- "examples/scopes/tekscope/basic_curve_query.py"
```

## Quickly download waveforms from a scope

Downloads all visible waveform data from the scope into a single data structure. This
is useful for saving the waveform data to a file or for further processing in Python.

- Uses binary data transfer (faster than ASCII data transfer).
- Supports analog and digital channels on the scope.
- Supports math channels on the scope.
- Progress bar shows the overall progress of the waveform download.

download_waveforms() returns a Waveforms object whose `waveforms` attribute is a
dictionary of [`tm_data_types`](https://github.com/tektronix/tm_data_types) waveform
objects keyed by waveform source (for example, "CH1", "MATH1", "DCH1"). Analog and math
sources are stored as `AnalogWaveform` objects. Each digital channel is stored as a single
`DigitalWaveform` holding all eight bits per sample in `y_axis_byte_values` (D0 is the
least significant bit). Each waveform keeps the raw samples along with the vertical and
horizontal scaling, so scaled values are available from `normalized_vertical_values` and
the matching time values from `normalized_horizontal_values`. The read-only `idn_string`
attribute holds the `*IDN?` response of the device the waveforms were downloaded from.

```mermaid
flowchart LR
    W["Waveforms.waveforms"] --> C1["CH1: AnalogWaveform"]
    W --> M1["MATH1: AnalogWaveform"]
    W --> D1["DCH1: DigitalWaveform"]

    C1 --> C1V["normalized_vertical_values<br>normalized_horizontal_values<br>y_axis_units, x_axis_units"]
```

Because the waveforms are `tm_data_types` objects, they can be saved directly to a file
(for example, `.wfm` or `.csv`) using `tm_data_types.write_file()`.

```python
from tm_data_types import write_file

for source, wfm in waveforms.waveforms.items():
    write_file(f"{source}.wfm", wfm)
```

The analog waveforms can also be converted to a pandas DataFrame for easier manipulation
and analysis. Pandas and matplotlib are not required for the `tm_devices` package.

```python
import pandas as pd
from matplotlib import pyplot as plt
from tm_data_types import AnalogWaveform

# Convert the analog waveforms to a pandas DataFrame for easier manipulation and analysis
# All channels share the same time base, so use the first source's time values
analog = {k: v for k, v in waveforms.waveforms.items() if isinstance(v, AnalogWaveform)}
first_source = next(iter(analog.values()))
df = pd.DataFrame({k: v.normalized_vertical_values for k, v in analog.items()})
df.insert(0, "time", first_source.normalized_horizontal_values)

CHANNEL_COLORS = {
    "CH1": "yellow",
    "CH2": "cyan",
    "CH3": "red",
    "CH4": "green",
    "CH5": "orange",
    "CH6": "blue",
}


def get_channel_color(channel: str) -> str | None:
    """Return the plot color for a channel, or None to use the default color cycle."""
    if channel.upper().startswith("MATH"):
        return "orange"
    return CHANNEL_COLORS.get(channel.upper())


# Plot each waveform in its own subplot
channels = df.columns.drop("time")
fig, axes = plt.subplots(len(channels), 1, sharex=True, squeeze=False)
for ax, channel in zip(axes[:, 0], channels):
    ax.plot(df["time"], df[channel], color=get_channel_color(channel))
    ax.set_ylabel(channel)
    ax.autoscale()
axes[-1, 0].set_xlabel("Time")
fig.suptitle("Waveforms")
fig.tight_layout()
plt.show()
```

```python
# fmt: off
--8<-- "examples/scopes/tekscope/basic_download_waveforms.py"
```

## Saving / recalling a waveform and session

We can save a waveform on our scope to an external file. This is useful for
recalling previously saved waveforms if we ever need to use that waveform again.

The same can be done for scope sessions, sessions are essentially a snapshot of
the current state of our scope.

```python
# fmt: off
--8<-- "examples/scopes/tekscope/basic_save_recall.py"
```

## Configuring a measurement on a single sequence

A scope can be configured for a measurement on a single acquisition by setting the appropriate acquisition parameters
and adding the desired measurement on the selected channel.

```python
# fmt: off
--8<-- "examples/scopes/tekscope/get_acquisition_data.py"
```

## Adding DPOJET measurements and plots

DPOJET measurements and plots can be added on a DPO70KSX/C/7KC/DPO5KB scope.
Measurements report can be saved in a `.pdf` format.

```python
# fmt: off
--8<-- "examples/scopes/tekscope_70k/dpojet/adding_dpojet_measurements.py"
```

## Directly accessing the PyVISA resource object

The [PyVISA](https://pyvisa.readthedocs.io/en/latest/) resource object can be directly
accessed if there is a specific action that is not yet available directly through
the drivers in the `tm_devices` package.

```python
# fmt: off
--8<-- "examples/miscellaneous/pyvisa_resource_access.py"
```

## Dynamic reading buffers (SMUs)

Create and read from a dynamic buffer.

```python
# fmt: off
--8<-- "examples/source_measure_units/2600/reading_dynamic_buffers.py"
```

## Registering the Device Manager to be closed at program termination

Sometimes using the [`DeviceManager`][tm_devices.DeviceManager] class as a context manager is not feasible.
In those instances there is an alternative way to enforce the device manager to
close when the Python script execution is finished without needing to explicitly
call the [`.close()`][tm_devices.device_manager.DeviceManager.close] method.

```python
# fmt: off
--8<-- "examples/miscellaneous/register_dm_atexit.py"
```

## Add custom device support

Sometimes there is a need to use a device that is not currently supported by
`tm_devices`. When this is the case, custom device driver classes can be created
and passed to the [`DeviceManager`][tm_devices.DeviceManager] when it is
first instantiated.

In order to do this a few things will need to be created:

1. A custom device class. Ideally this would inherit from one of the
    [main device types](advanced/architecture.md#device-types), though a custom class
    representing an unsupported device type can also be created.
2. A mapping of the parsed model series string to the Python class.

```python
# fmt: off
--8<-- "examples/miscellaneous/custom_device_driver_support.py"
```
