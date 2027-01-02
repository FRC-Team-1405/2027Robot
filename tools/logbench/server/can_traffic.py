"""Rank one CanTraffic window by classic CAN wire time, excluding bit stuffing."""


def summarize(data, devices):
    if data is None:
        return None
    if (not isinstance(data, (list, tuple)) or not 2 <= len(data) <= 1538
            or (len(data) - 2) % 3 or any(type(v) is not int for v in data)):
        return {'message': 'Invalid CAN capture.'}
    micros, incomplete = data[:2]
    if micros < 0:
        return {'message': 'CAN stream unavailable. Restart monitoring to retry.'}
    if not micros:
        return {'message': 'Collecting the first second of CAN traffic…'}
    if len(data) == 2:
        return {'message': 'No frames captured. Check the stream and bus connection.'}

    # Phoenix 6 model IDs on the wire. Never match by device number alone.
    kinds = {2: 'TalonFX', 5: 'CANcoder', 21: 'Pigeon2'}
    names = {(d['kind'], d['id']): d['name'] for d in devices}
    groups = {}
    for i in range(2, len(data), 3):
        raw, count, size = data[i:i + 3]
        if not 0 < count <= 2**31 or not 0 <= size <= count * 8:
            return {'message': 'Invalid CAN capture.'}
        standard = bool(raw & 0x40000000)
        arb = raw & (0x7ff if standard else 0x1fffffff)
        frame = f'0x{arb:08X}'
        if standard:
            key = label = f'11-bit 0x{arb:03X}'
        else:
            model, vendor, number = arb >> 24, (arb >> 16) & 255, arb & 63
            key = f'{vendor}/{model}/{number}'
            kind = kinds.get(model) if vendor == 4 else None
            name = names.get((kind, number))
            label = f'{name} · {kind} #{number}' if name else f'Mfr {vendor} · type {model} · #{number}'
            frame += f' · API {(arb >> 6) & 1023}'
        if raw & 0x80000000:
            frame += ' RTR'
        # SOF through EOF plus three intermission bits, 1 bit/us on the roboRIO.
        bits = (47 if standard else 67) * count + 8 * size
        row = groups.setdefault(key, dict(key=key, label=label, hz=0, pct=0, frames=[]))
        hz, pct = count * 1e6 / micros, bits * 100 / micros
        row['hz'] += hz
        row['pct'] += pct
        row['frames'].append(dict(label=frame, hz=hz, pct=pct))

    rows = sorted(groups.values(), key=lambda r: -r['pct'])
    for row in rows:
        row['frames'].sort(key=lambda f: -f['pct'])
    return dict(rows=rows, incomplete=bool(incomplete), seconds=micros / 1e6,
                pct=sum(row['pct'] for row in rows))
