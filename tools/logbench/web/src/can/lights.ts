// What the lights on our CAN devices mean, from the makers' own tables (linked below; checked 2026-12-28).
// Keys are shared with server/can_codes.py, which says which one a device should be showing.

export type LedColor = 'off' | 'red' | 'orange' | 'yellow' | 'green' | 'blue' | 'magenta' | 'cyan' | 'white' | 'dim-red' | 'dim-orange' | 'dim-green';
/** What every light on the device shows, and for how long (ms). One phase means it doesn't blink. */
export interface Phase { leds: LedColor[]; ms: number }
export interface Light {
  key: string;
  phases: Phase[];
  look: string;
  means: string;
  fix?: string;
  level: 'ok' | 'warn' | 'fail';
}
export interface LightGuide { device: string; where: string; url: string; lights: Light[] }

const steady = (...leds: LedColor[]): Phase[] => [{ leds, ms: 1000 }];
const swap = (a: LedColor[], b: LedColor[]): Phase[] => [{ leds: a, ms: 300 }, { leds: b, ms: 300 }];
const flicker = (color: LedColor): Phase[] => [{ leds: [color], ms: 300 }, { leds: ['off'], ms: 20 }];

const NO_POWER = 'Check its power wires and breaker.';
const NO_CAN = 'Check the yellow and green CAN wires here, and that the roboRIO is on.';
const DAMAGED = 'Run Self Test in Phoenix Tuner X. If it agrees, contact CTRE.';
const BOOTLOADER = 'Update its firmware in Phoenix Tuner X.';
const NO_PHOENIX = 'Check that robot code is running. If it is, check the CAN wires here.';
const MAGNET = 'Check the magnet is in place, centered and at the right distance.';

export const LIGHT_GUIDES: LightGuide[] = [
  {
    device: 'Talon FX (Kraken, Falcon)', where: 'Two lights',
    url: 'https://v6.docs.ctr-electronics.com/en/stable/docs/hardware-reference/talonfx/index.html#status-light-reference',
    lights: [
      { key: 'talonfx.off', phases: steady('off', 'off'), look: 'Off', means: 'No power', fix: NO_POWER, level: 'fail' },
      { key: 'talonfx.no-can', phases: swap(['red', 'off'], ['off', 'red']), look: 'Red, side to side', means: 'Power, but no CAN', fix: NO_CAN, level: 'fail' },
      { key: 'talonfx.damaged', phases: swap(['red', 'orange'], ['orange', 'red']), look: 'Red and orange, swapping sides', means: 'Damaged hardware', fix: DAMAGED, level: 'fail' },
      { key: 'talonfx.no-phoenix', phases: swap(['orange', 'off'], ['off', 'orange']), look: 'Orange, side to side', means: 'Has CAN, but can’t hear robot code', fix: NO_PHOENIX, level: 'warn' },
      { key: 'talonfx.hot', phases: [{ leds: ['off', 'orange'], ms: 100 }, { leds: ['off', 'off'], ms: 300 }, { leds: ['orange', 'off'], ms: 100 }], look: 'Quick orange flashes, one side then the other', means: 'Too hot, so it shut off', fix: 'Let it cool down.', level: 'warn' },
      { key: 'talonfx.unlicensed', phases: swap(['red', 'green'], ['green', 'red']), look: 'Red and green, swapping sides', means: 'Phoenix Pro command without a license', fix: 'License it, or use a non-Pro control mode.', level: 'warn' },
      { key: 'talonfx.bootloader', phases: swap(['off', 'green'], ['off', 'orange']), look: 'One light only, green and orange', means: 'Stuck waiting for firmware', fix: BOOTLOADER, level: 'warn' },
      { key: 'talonfx.limit', phases: [{ leds: ['red', 'off'], ms: 100 }, { leds: ['off', 'off'], ms: 300 }, { leds: ['off', 'red'], ms: 100 }], look: 'Quick red flashes, one side then the other', means: 'At a limit, so it won’t go further that way', level: 'ok' },
      { key: 'talonfx.disabled', phases: swap(['orange', 'orange'], ['off', 'off']), look: 'Orange, both together', means: 'Fine. Robot disabled, or nothing is telling this motor to move', level: 'ok' },
      { key: 'talonfx.enabled', phases: steady('orange', 'orange'), look: 'Solid orange', means: 'Fine. Enabled and stopped', level: 'ok' },
      { key: 'talonfx.forward', phases: swap(['green', 'green'], ['off', 'off']), look: 'Green, both together', means: 'Fine. Driving forward', level: 'ok' },
      { key: 'talonfx.reverse', phases: swap(['red', 'red'], ['off', 'off']), look: 'Red, both together', means: 'Fine. Driving in reverse', level: 'ok' },
    ],
  },
  {
    device: 'CANcoder', where: 'One light',
    url: 'https://v6.docs.ctr-electronics.com/en/latest/docs/hardware-reference/cancoder/index.html',
    lights: [
      { key: 'cancoder.off', phases: steady('off'), look: 'Off', means: 'No power', fix: NO_POWER, level: 'fail' },
      { key: 'cancoder.no-can', phases: swap(['red'], ['off']), look: 'Slow red blink', means: 'Lost CAN', fix: NO_CAN, level: 'fail' },
      { key: 'cancoder.never-can', phases: [...flicker('dim-red'), ...flicker('dim-red'), ...flicker('dim-orange'), ...flicker('dim-orange'), ...flicker('dim-green'), ...flicker('dim-green')], look: 'Dim flicker, in any one color', means: 'No CAN since it turned on', fix: NO_CAN, level: 'fail' },
      { key: 'cancoder.damaged', phases: swap(['red'], ['orange']), look: 'Red, orange, red, orange', means: 'Damaged hardware', fix: DAMAGED, level: 'fail' },
      { key: 'cancoder.magnet-red', phases: flicker('red'), look: 'Bright red flicker', means: 'CAN is fine, but the magnet is out of range', fix: MAGNET, level: 'warn' },
      { key: 'cancoder.magnet-orange', phases: flicker('orange'), look: 'Bright orange flicker', means: 'CAN is fine, but the magnet is a bit off', fix: MAGNET, level: 'warn' },
      { key: 'cancoder.bootloader', phases: swap(['orange'], ['green']), look: 'Orange, green, orange, green', means: 'Stuck waiting for firmware', fix: BOOTLOADER, level: 'warn' },
      { key: 'cancoder.magnet-green', phases: flicker('green'), look: 'Bright green flicker', means: 'Fine. CAN and magnet are good', level: 'ok' },
    ],
  },
  {
    device: 'Pigeon 2 (gyro)', where: 'Two lights',
    url: 'https://v6.docs.ctr-electronics.com/en/stable/docs/hardware-reference/pigeon2/index.html',
    lights: [
      { key: 'pigeon2.off', phases: steady('off', 'off'), look: 'Off', means: 'No power', fix: NO_POWER, level: 'fail' },
      { key: 'pigeon2.no-can', phases: swap(['red', 'off'], ['off', 'red']), look: 'Red, side to side', means: 'Power, but no CAN', fix: NO_CAN, level: 'fail' },
      { key: 'pigeon2.damaged', phases: swap(['red', 'orange'], ['orange', 'red']), look: 'Red and orange, swapping sides', means: 'Damaged hardware', fix: DAMAGED, level: 'fail' },
      { key: 'pigeon2.no-phoenix', phases: swap(['orange', 'off'], ['off', 'orange']), look: 'Orange, side to side', means: 'Has CAN, but can’t hear robot code', fix: NO_PHOENIX, level: 'warn' },
      { key: 'pigeon2.bootloader', phases: swap(['off', 'green'], ['off', 'orange']), look: 'One light only, green and orange', means: 'Stuck waiting for firmware', fix: BOOTLOADER, level: 'warn' },
      { key: 'pigeon2.disabled', phases: swap(['orange', 'orange'], ['off', 'off']), look: 'Orange, both together', means: 'Fine. Robot disabled', level: 'ok' },
      { key: 'pigeon2.enabled', phases: swap(['green', 'off'], ['off', 'green']), look: 'Green, side to side', means: 'Fine. Robot enabled', level: 'ok' },
    ],
  },
  {
    device: 'Power hub (REV PDH)', where: 'The status light',
    url: 'https://docs.revrobotics.com/ion-control-system/pdh/status-led',
    lights: [
      { key: 'pdh.no-can', phases: swap(['magenta'], ['off']), look: 'Magenta blink', means: 'Can’t hear the roboRIO', fix: 'Check the roboRIO is on, then the CAN wires at the PDH.', level: 'fail' },
      { key: 'pdh.can', phases: swap(['orange'], ['yellow']), look: 'Orange and yellow', means: 'Trouble talking on CAN', fix: 'Check the CAN wires at the PDH and its termination switch.', level: 'fail' },
      { key: 'pdh.damaged', phases: swap(['orange'], ['cyan']), look: 'Orange and cyan', means: 'Hardware failure', fix: 'Contact REV.', level: 'fail' },
      { key: 'pdh.crashed', phases: steady('blue'), look: 'Solid blue or solid white', means: 'Its firmware crashed or didn’t start', fix: 'Turn the robot off and on. If it comes back, reinstall its firmware.', level: 'fail' },
      { key: 'pdh.low-battery', phases: swap(['orange'], ['blue']), look: 'Orange and blue', means: 'Low battery', fix: 'Change the battery.', level: 'warn' },
      { key: 'pdh.fail-safe', phases: swap(['red'], ['orange']), look: 'Red and orange', means: 'Fail-safe: lost the roboRIO, or was told to shut off', fix: 'Check the roboRIO is on, then the CAN wires at the PDH.', level: 'warn' },
      { key: 'pdh.bootloader', phases: [{ leds: ['white'], ms: 125 }, { leds: ['blue'], ms: 125 }], look: 'White and blue, fast', means: 'Updating firmware, or waiting for it', fix: 'Don’t cut the power.', level: 'warn' },
      { key: 'pdh.ok', phases: steady('green'), look: 'Solid green', means: 'Fine. Connected to the roboRIO', level: 'ok' },
    ],
  },
];

export const WPILIB_LIGHTS_URL = 'https://docs.wpilib.org/en/latest/docs/hardware/hardware-basics/status-lights-ref.html';

const BY_KEY = new Map(LIGHT_GUIDES.flatMap((g) => g.lights).map((l) => [l.key, l]));

export function lightFor(key: string | null | undefined): Light | null {
  return (key && BY_KEY.get(key)) || null;
}
