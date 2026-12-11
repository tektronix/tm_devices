"""An example showing a basic waveform download."""

from tm_devices import DeviceManager
from tm_devices.drivers import MSO4B

with DeviceManager(verbose=False) as dm:
    # Add a scope via hostname (use IP address if necessary)
    scope: MSO4B = dm.add_scope("192.168.0.66")
    scope.device_clear()

    # Perform waveform download and print the waveform data to the console
    waveform = scope.download_waveforms(decompose_dch=False)
    print(waveform)
