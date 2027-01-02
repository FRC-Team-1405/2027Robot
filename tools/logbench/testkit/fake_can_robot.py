"""A pretend robot for the CAN Bus page: an NT4 server that publishes what CanHealth.java does.

    python testkit/fake_can_robot.py            # everything fine
    python testkit/fake_can_robot.py break      # the wire is open after FR encoder
    python testkit/fake_can_robot.py wiggle     # same spot, loose: drops for half a second every 5 s
    python testkit/fake_can_robot.py blip       # FL encoder alone, gone for 0.3 s every 7 s
    python testkit/fake_can_robot.py power      # BL steer keeps losing power
    python testkit/fake_can_robot.py faults     # everything answers, but some devices report fault codes
    python testkit/fake_can_robot.py busy       # bus 95 % full, encoders dropping (October 2026)

Then open the CAN Bus page and connect to 127.0.0.1. Needs pyntcore.
"""
import argparse
import time

import ntcore

DEVICES = [(1, 'FL drive', 'TalonFX'), (21, 'FL steer', 'TalonFX'), (31, 'FL encoder', 'CANcoder'),
           (2, 'FR drive', 'TalonFX'), (22, 'FR steer', 'TalonFX'), (32, 'FR encoder', 'CANcoder'),
           (4, 'BL drive', 'TalonFX'), (24, 'BL steer', 'TalonFX'), (34, 'BL encoder', 'CANcoder'),
           (3, 'BR drive', 'TalonFX'), (23, 'BR steer', 'TalonFX'), (33, 'BR encoder', 'CANcoder'),
           (60, 'Gyro', 'Pigeon2'), (28, 'Intake deploy', 'TalonFX'), (41, 'Shooter 1', 'TalonFX')]
FAULTS = {31: 'BadMagnet', 24: 'Hardware', 28: 'ForwardSoftLimit'}
AFTER_BREAK = {i for i, _n, _k in DEVICES[6:]}


def down_now(scenario: str, t: float) -> set:
    if scenario == 'break':
        return AFTER_BREAK if t > 2 else set()
    if scenario == 'blip':
        return {31} if t > 2 and t % 7 < 0.3 else set()
    pulse = t > 2 and t % 5 < 0.5
    return {'wiggle': AFTER_BREAK, 'power': {24}, 'busy': {33, 34}}.get(scenario, set()) if pulse else set()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('scenario', nargs='?', default='ok', choices=['ok', 'break', 'wiggle', 'blip', 'power', 'busy', 'faults'])
    p.add_argument('--no-switch', action='store_true', help='act like robot code without CanHealth')
    args = p.parse_args()

    inst = ntcore.NetworkTableInstance.create()
    inst.startServer('', '127.0.0.1')
    if args.no_switch:
        while True:
            time.sleep(1)
    switch = inst.getBooleanTopic('/Tuning/ExperimentSwitches/CAN_HEALTH_LOGGING').getEntry(False)
    switch.set(False)
    table = inst.getTable('AdvantageKit/RealOutputs/CanHealth/rio')
    n = len(DEVICES)
    dropouts, reboots, last, was_down, start = [0] * n, [0] * n, [time.time()] * n, set(), None
    print(f'Pretend robot running: {args.scenario}. Connect LogBench to 127.0.0.1. Ctrl+C stops it.', flush=True)
    while True:
        time.sleep(0.2)
        if not switch.get():
            start = None
            continue
        now = time.time()
        if start is None:
            start, dropouts, reboots, was_down = now, [0] * n, [0] * n, set()
        down = down_now(args.scenario, now - start)
        for i, (can_id, _name, _kind) in enumerate(DEVICES):
            if can_id not in down:
                last[i] = now
            if can_id in down and can_id not in was_down:
                dropouts[i] += 1
            if can_id not in down and can_id in was_down and args.scenario == 'power':
                reboots[i] += 1
        was_down = down
        table.putNumberArray('AgeSec', [now - x for x in last])
        table.putNumberArray('MaxGapMs', [20.0] * n)
        for key, values in (('Ids', [d[0] for d in DEVICES]), ('Dropouts', dropouts), ('Reboots', reboots)):
            table.getEntry(key).setIntegerArray(values)
        table.putStringArray('Names', [d[1] for d in DEVICES])
        table.putStringArray('Kinds', [d[2] for d in DEVICES])
        table.putBooleanArray('Connected', [d[0] not in down for d in DEVICES])
        table.putBooleanArray('EverSeen', [True] * n)
        faulty = args.scenario == 'faults'
        # The robot code turns the code frames off on some motors (BusLoad.java); Shooter 1 plays that part.
        table.putBooleanArray('CodesKnown', [d[0] not in down and d[0] != 41 for d in DEVICES])
        table.putStringArray('Faults', [FAULTS.get(d[0], '') if faulty else '' for d in DEVICES])
        table.putStringArray('StickyFaults', ['Undervoltage,BootDuringEnable' if faulty and d[0] == 2 else '' for d in DEVICES])
        table.putStringArray('Enable', ['Disabled' if d[2] == 'TalonFX' and d[0] != 41 else '' for d in DEVICES])
        table.putStringArray('Magnet', ['' if d[2] != 'CANcoder' else 'Magnet_Red' if faulty and d[0] == 31
                                        else 'Magnet_Green' for d in DEVICES])
        table.putBoolean('RobotEnabled', False)
        power = inst.getTable('AdvantageKit/PowerDistribution')
        power.putNumber('Voltage', 12.4)
        for key, value in (('ChannelCount', 24), ('Faults', 1 << 25 if faulty else 0),
                           ('StickyFaults', 1 << 26 | 1 << 3 if faulty else 0)):
            power.getEntry(key).setInteger(value)
        table.putBoolean('StatusOK', True)
        table.putNumber('UtilizationPct', 95.0 if args.scenario == 'busy' else 54.0)
        for key in ('REC', 'TEC', 'TxFullCount', 'BusOffCount'):
            table.getEntry(key).setInteger(0)
        if args.scenario == 'busy':
            # Synthetic traffic, deliberately give FL drive the most frames.
            traffic = [1_000_000, 0]
            for number, _, kind in DEVICES:
                model = {'TalonFX': 2, 'CANcoder': 5, 'Pigeon2': 21}[kind]
                base = (model << 24) | (4 << 16) | number
                count = 500 if number == 1 else 250
                traffic.extend([base, count, count * 8, base + 64, 200, 1600])
            table.getEntry('Traffic').setIntegerArray(traffic)
        table.putNumber('UpdatedSec', now - start)
        inst.flush()


if __name__ == '__main__':
    main()
