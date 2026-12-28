"""The fault codes CAN devices report, in plain words, and what each device's light should be doing.

The robot (CanHealth.java) sends the codes by name. The PDH's come from AdvantageKit's own power
distribution log. Light patterns are named by the keys in web/src/can/lights.ts, which draws them. They
follow the makers' tables, linked from that file.
"""
from typing import Dict, List, Optional

# code: (what it means, what to do, whether it is a problem). A code that isn't a problem still explains
# why a motor isn't moving or what its light is doing.
FAULTS: Dict[str, tuple] = {
    'Hardware': ('Hardware failure', 'Run Self Test in Phoenix Tuner X, then plan to replace it.', True),
    'Undervoltage': ('Input voltage is very low', 'Check the battery and its power wires.', True),
    'BridgeBrownout': ('Motor output cut off by low voltage', 'Check the battery and its power wires.', True),
    'UnstableSupplyV': ('Input voltage is unstable', 'Check its power wires and connectors.', True),
    'OverSupplyV': ('Input voltage is too high', 'Check the battery or power supply.', True),
    'BootDuringEnable': ('Restarted while the robot was enabled', 'It lost power, so check its power wires.', True),
    'DeviceTemp': ('Motor is too hot', 'Let it cool down.', True),
    'ProcTemp': ('Motor controller chip is too hot', 'Let it cool down.', True),
    'RemoteSensorDataInvalid': ('Can’t trust its CANcoder', 'Check that CANcoder’s CAN wire and magnet.', True),
    'RemoteSensorReset': ('Its CANcoder restarted', 'Check that CANcoder’s power wires.', True),
    'FusedSensorOutOfSync': ('Motor and CANcoder disagree', 'Look for a slipping gear or a wrong gear ratio setting.', True),
    'MissingHardLimitRemote': ('Can’t hear its limit switch device', 'Check that device’s CAN wire.', True),
    'MissingSoftLimitRemote': ('Can’t hear its soft limit device', 'Check that device’s CAN wire.', True),
    'MissingDifferentialFX': ('Can’t hear its partner motor', 'Check the partner’s CAN wire.', True),
    'RotorFault1': ('Lost its rotor position for a moment', 'If it keeps happening, check for side load or static at the shaft.', True),
    'RotorFault2': ('Lost its rotor position for a moment', 'If it keeps happening, check for side load or static at the shaft.', True),
    'BadMagnet': ('Magnet is missing or at the wrong distance', 'Check the magnet is in place, centered and close enough.', True),
    'BootIntoMotion': ('Robot was moving while the gyro started', 'Keep the robot still and restart it.', True),
    'BootupAccelerometer': ('Accelerometer failed its startup check', 'Keep the robot still and restart it.', True),
    'BootupGyroscope': ('Gyro failed its startup check', 'Keep the robot still and restart it.', True),
    'UnlicensedFeatureInUse': ('Using a Phoenix Pro feature without a license', 'License it, or use a non-Pro control mode.', True),
    'UsingFusedCANcoderWhileUnlicensed': ('Fused CANcoder needs a Phoenix Pro license', 'It is using the plain CANcoder mode instead.', False),
    'ForwardHardLimit': ('Forward limit switch is pressed', '', False),
    'ReverseHardLimit': ('Reverse limit switch is pressed', '', False),
    'ForwardSoftLimit': ('At its forward soft limit', '', False),
    'ReverseSoftLimit': ('At its reverse soft limit', '', False),
    # Power Distribution Hub
    'PdhBrownout': ('Battery voltage is low', 'Charge or change the battery.', True),
    'PdhCanWarning': ('Trouble talking on CAN', 'Check the CAN wires at the PDH and its termination switch.', True),
    'PdhCanBusOff': ('Shut itself off the CAN bus after too many errors', 'Check the CAN wires at the PDH and its termination switch.', True),
    'PdhHardwareFault': ('Hardware failure', 'Plan to replace it.', True),
    'PdhFirmwareFault': ('Firmware crashed', 'Update its firmware in REV Hardware Client.', True),
    'PdhHasReset': ('Restarted', '', False),
}
LIMITS = {'ForwardHardLimit', 'ReverseHardLimit', 'ForwardSoftLimit', 'ReverseSoftLimit'}
PDH_CHANNELS = 24

# Bit numbers from WPILib's PowerDistributionFaults and PowerDistributionStickyFaults (2026.2.1).
_PDH_NOW = {24: 'PdhBrownout', 25: 'PdhCanWarning', 26: 'PdhHardwareFault'}
_PDH_EARLIER = {24: 'PdhBrownout', 25: 'PdhCanWarning', 26: 'PdhCanBusOff', 27: 'PdhHardwareFault',
                28: 'PdhFirmwareFault', 29: 'PdhHasReset'}


def explain(code: str) -> dict:
    meaning, fix, problem = FAULTS.get(code, (code, '', True))      # a code newer than this file still shows
    return {'code': code, 'meaning': meaning, 'fix': fix, 'problem': problem}


def explain_all(codes: str) -> List[dict]:
    """The robot's comma-separated codes, explained."""
    return [explain(c) for c in codes.split(',') if c]


# -- Lights -----------------------------------------------------------------------------------------

def light(device: dict, robot_enabled: Optional[bool]) -> Optional[str]:
    """The pattern this device's light should be showing, or None when CAN can't tell us. A silent device is
    always None: off (no power) and red (no CAN) look the same from here, so someone has to look."""
    if not device['connected'] or not device['codes_known']:
        return None
    codes, kind = {f['code'] for f in device['faults']}, device['kind']
    if kind == 'TalonFX':
        if 'Hardware' in codes:
            return 'talonfx.damaged'
        if 'DeviceTemp' in codes:
            return 'talonfx.hot'
        if device['enable'] == 'Disabled':
            return 'talonfx.disabled'
        if device['enable'] != 'Enabled':
            return None
        if 'UnlicensedFeatureInUse' in codes:
            return 'talonfx.unlicensed'
        return 'talonfx.limit' if codes & LIMITS else 'talonfx.enabled'
    if kind == 'CANcoder':
        if 'Hardware' in codes:
            return 'cancoder.damaged'
        return {'Magnet_Red': 'cancoder.magnet-red', 'Magnet_Orange': 'cancoder.magnet-orange',
                'Magnet_Green': 'cancoder.magnet-green'}.get(device['magnet'])
    if kind == 'Pigeon2':
        if 'Hardware' in codes:
            return 'pigeon2.damaged'
        return {True: 'pigeon2.enabled', False: 'pigeon2.disabled'}.get(robot_enabled)
    return None


# -- Power Distribution Hub ---------------------------------------------------------------------------

def _pdh_codes(bits: int, names: Dict[int, str]) -> List[dict]:
    out = [explain(name) for bit, name in names.items() if bits >> bit & 1]
    tripped = [ch for ch in range(PDH_CHANNELS) if bits >> ch & 1]
    if tripped:
        out.append({'code': 'Breaker', 'problem': True,
                    'meaning': f'No power on channel {", ".join(map(str, tripped))}',
                    'fix': 'Check that breaker or fuse.'})
    return out


def pdh(snapshot: dict) -> Optional[dict]:
    """The PDH's own codes, or None if the robot isn't reading a PDH. Needs no switch: AdvantageKit logs them."""
    def read(field):
        return snapshot.get(f'PowerDistribution/{field}', (None, None))[0]
    if read('ChannelCount') != PDH_CHANNELS or not read('Voltage'):
        return None
    faults = _pdh_codes(int(read('Faults') or 0), _PDH_NOW)
    codes = [f['code'] for f in faults if f['code'] != 'Breaker']
    patterns = {'PdhBrownout': 'pdh.low-battery', 'PdhCanWarning': 'pdh.can', 'PdhHardwareFault': 'pdh.damaged'}
    # With two faults at once, REV doesn't say which one the light shows.
    shows = 'pdh.ok' if not codes else patterns[codes[0]] if len(codes) == 1 else None
    return {'faults': faults, 'earlier': _pdh_codes(int(read('StickyFaults') or 0), _PDH_EARLIER), 'light': shows}
