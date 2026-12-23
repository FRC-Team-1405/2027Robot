# Team 1405 experiment downloads

Both [AP-side Ethernet](AP_statusPage.md) and [robot-side Ethernet](BOT_statusPage.md)
queried `10.14.5.1/status`. Both report TEAM_ROBOT_RADIO, VH-109 2.0.1 and QoS enabled.
These are two views of the same radio. The [AP guide](https://frc-radio.vivid-hosting.net/access-points/setting-vh-109-to-access-point-mode)
places the team AP at `10.14.5.4`. Its settings are unverified.

The 6 GHz link reports excellent quality with 47 and 45 dB signal-to-noise ratios.
The PHY rates are link parameters. The 0.545 and 0.01 Mbps usage readings are snapshots.
Neither measures sustained file throughput. The [radio guide](https://frc-radio.vivid-hosting.net/overview/programming-your-radio-at-home)
documents a 7 Mbps QoS limit. That gives at most 0.875 MB/s for traffic subject to the cap.
A 100 MB download would take at least 114 seconds before overhead or other traffic.

## Practice and collection

- Keep QoS on for field-like practice and network-sensitive runs. For pose solver replay,
  use the [runner defaults](../../tools/exprunner/README.md#choosing-downloads-for-robot-plans).
  The two cameras feed the robot over the onboard network. Fetching files to a laptop at
  the AP crosses the wireless link.
- For bulk retrieval, park and disable the robot and connect directly to the robot Ethernet
  network. Keep the radio settings unchanged. Compare a fresh transfer of the same closed
  log over each path, with separate empty destination folders to avoid resume. Divide
  actual transferred MB by elapsed seconds and multiply by eight for Mbps.
- For uncapped wireless bench use, the robot radio's **Enable QoS BW Limit** can be
  cleared before the session. [Toggling schedules a reboot](https://frc-radio.vivid-hosting.net/advanced-topics/firmware-changelog).
  Keep the robot disabled during reconfiguration and restore QoS before field-like tests.
  Changing the AP alone may leave the robot-side limit in place.

## Verification

An integration check connected the runner client to LogBench with simulated remote storage.
Two Pi sessions overlapped the log. The default fetched zero sessions and the opt-in
fetched both. Experiment Runner passed 90 tests. LogBench passed 586 tests with one skipped for a missing Q24 log.
No robot transfer was timed and no radio setting was changed.
