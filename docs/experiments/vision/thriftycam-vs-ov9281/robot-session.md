# ThriftyCam on the robot: step-by-step session

Why: the 11-29 bench run used a Pi on a wall adapter with no fan. It ran at 85-88 C and hard-reset itself five times, so those
numbers can't be trusted. The robot Pi gets regulated power from the PDH through the GPIO pins and has a fan. This is the same
experiment ([README](README.md), Stage 0), done properly. Allow about 2.5 hours.

You do everything below at the robot with your laptop. Commands are PowerShell, run from the repo root
(`C:\Users\importsjc\robotics\2027Robot`).

## Before you go (10 minutes)

- [ ] The printed ChArUco board, on something flat and stiff. Settings are in
      [PhotonVision_CameraCalibrationGuide.md](../../../guides/PhotonVision_CameraCalibrationGuide.md): Dict_4x4_1000,
      15 x 15 squares, square 1.1811 in, marker 0.866142 in.
- [ ] One AprilTag printed at the real size, and painter's tape.
- [ ] A way to hold the camera still: a tripod, a clamp, or the robot sitting still with the camera on its bracket.
- [ ] An Ethernet cable for the laptop.
- [ ] On the laptop, once: `pip install -r tools/exprunner/requirements.txt`, and `git pull` on `feature/experiment-attempts`.

## Part 1: hook it up (15 minutes)

1. Robot **powered off**. Take the old Left Pi off the robot network (unplug its Ethernet). The new Pi is also named
   `LeftPi`; two of them on one network would fight over the name.
2. Mount the new Pi where the Left Pi goes. Power it the robot way: regulator output to the GPIO power pins. **Check the
   polarity and that the regulator is the 5 V one before you switch on.**
3. Plug the fan into the Pi's fan header (not the regulator) so the Pi controls it.
4. Plug the ThriftyCam into a **blue USB3 port**. Ethernet from the Pi to the robot's switch.
5. Power the robot on. Wait about 90 seconds.
6. **The fan must be turning.** If it is not, stop here: nothing after this is trustworthy.

## Part 2: check the Pi (10 minutes)

Connect your laptop to the robot's network (the usual way).

```powershell
ping LeftPi.local
```

```powershell
ssh -i $HOME\.ssh\id_ed25519_orangepi pi@LeftPi.local "uptime; cat /sys/class/thermal/thermal_zone0/temp; lsusb -t | grep -i video"
```

What you want to see:

| Line | Good | Bad |
|---|---|---|
| `ping` | replies | no reply: check Ethernet and that the hostname really is `LeftPi` |
| `thermal_zone0/temp` | **under 60000** (60 C) after a couple of minutes idle | 75000 or more at idle: the fan is not working or not touching the chip |
| `lsusb` video lines | end in `5000M` | `480M`: the camera is in a USB2 port, move it |

If the SSH key is missing on this laptop, copy `coprocessor/ssh/id_ed25519_orangepi` to `~\.ssh\` (the bootstrap does this too).

Open `http://LeftPi.local:5800` in a browser. On the Settings page check: **team number 1405**, and the red "NetworkTables
Server Address is not set" banner is **gone**. On the Dashboard `LeftCam` should show a live image. Then **close that browser
tab for the rest of the session** (an open stream costs the Pi CPU and would be inside every number).

## Part 3: the gate (10 minutes): does this Pi survive the heavy settings?

This is the test that crashed the bench Pi. Run it first so you do not spend an hour on a Pi that resets.

```powershell
python docs/experiments/vision/thriftycam-vs-ov9281/sweep.py --mode "1600x1304 MJPG @60" --host LeftPi.local --measure 10 --only decimate --out docs/experiments/vision/thriftycam-vs-ov9281/attempts/gate/m
```

```powershell
python docs/experiments/vision/thriftycam-vs-ov9281/analyze.py docs/experiments/vision/thriftycam-vs-ov9281/attempts/gate
```

Pass: the sweep finishes, no line says `lost PhotonVision`, the analysis prints **no "Pi restarted" warning**, and the
`max C` column stays **under 80**. Then delete the `attempts/gate` folder (it is only a check, do not commit it).

- **Pass:** go on to Part 4.
- **Pi restarted again:** it is not the bench setup. Right after it comes back, run
  `ssh -i $HOME\.ssh\id_ed25519_orangepi pi@LeftPi.local "sudo journalctl -b -1 --no-pager | tail -60"`, save the output in
  `notes/<date>/`, and stop. Next suspects: the regulator's current rating (a Pi 5 Pro with a USB3 camera wants a real
  5 V / 4 A), a loose power or GPIO connection, the camera cable.
- **Temp 80 or more but no restart:** the fan is not doing its job; fix airflow before continuing.

## Part 4: calibrate, twice (about 25 minutes each)

Camera held still, printed board flat, lens focused. Do **1280x720 first**.

1. PhotonVision, **Cameras** page, `LeftCam`, Calibration card.
2. Set **Resolution to 1280x720 MJPEG**, and the board settings from the checklist above. (Use the 15 x 15 board values from the
   guide, not the "5x5" in the competition checklist.)
3. Hold the board in view and **capture 12 or more snapshots**: tilted left, right, up, down; near and far; in every corner of
   the image; never blurred. PhotonVision shows the count.
4. **Calibrate.** Write down the reprojection error. Under 1 px is good. If it is much worse, delete and capture again.
5. Download the calibration JSON and save it as `docs/experiments/vision/thriftycam-vs-ov9281/calibration/1280x720.json`.
6. Fill in the calibration table in the [README](README.md) (date, board, snapshots, error, file).
7. Repeat steps 2-6 for **1600x1304 MJPEG**, saving `calibration/1600x1304.json`. Do not touch the focus ring between them.
8. Close the PhotonVision tab again.

More background: [photonvision-camera-intrinsics-calibration.md](../../../vision/photonvision-camera-intrinsics-calibration.md).

## Part 5: set up the scene and pick the exposure (15 minutes)

1. Tape the tag flat on a wall at about **1.5-2 m** from the camera, at the camera's height, facing it.
2. Fix the camera (or robot) so it cannot move. Steady light, nobody walking in front of it.
3. Run the exposure group:

   ```powershell
   python docs/experiments/vision/thriftycam-vs-ov9281/sweep.py --mode "1280x720 MJPG @60" --host LeftPi.local --only exposure
   ```

   ```powershell
   python docs/experiments/vision/thriftycam-vs-ov9281/analyze.py
   ```

4. In the exposure rows pick the value with the highest **tag %** at a full frame rate. If two tie, take the lower (shorter
   exposures blur less when the robot moves). Edit `sweep.toml` and set `exposure =` under `[baseline]` to it.
5. Delete the folder `attempts/<today>` that this step made, so the real sweeps start clean.

## Part 6: the real sweeps (about 25 minutes)

Both modes, plus the mode comparison once. Do not touch the camera or the tag between them.

```powershell
python docs/experiments/vision/thriftycam-vs-ov9281/sweep.py --mode "1280x720 MJPG @60" --host LeftPi.local --with-modes
```

```powershell
python docs/experiments/vision/thriftycam-vs-ov9281/sweep.py --mode "1600x1304 MJPG @60" --host LeftPi.local
```

```powershell
python docs/experiments/vision/thriftycam-vs-ov9281/analyze.py
```

Each prints one line per condition as it goes. If a sweep stops with `FAILED`, or the analysis prints a **"Pi restarted"**
warning, tell me: the data around a restart is not clean. Both sweeps now include the 3D rows, because both modes are calibrated.

## Part 7: save it (5 minutes)

```powershell
git add docs/experiments/vision/thriftycam-vs-ov9281
```

```powershell
git commit -m "ThriftyCam: calibrated sweeps on the robot Pi"
```

```powershell
git push
```

That takes both `calibration/*.json`, `attempts/<date>/`, the edited `sweep.toml` and the README calibration table. Then ask me
to analyze the results.

## Afterwards

- The sweep puts the camera's PhotonVision settings back to what they were before it. Check the Dashboard once: the camera
  should be in the mode you want for driving (1280x720 MJPEG is the sensible default).
- For an OV9281 comparison, run the same sweep against the other Pi (`--host RightPi.local --camera RightCam`, with a mode from
  that camera's list; `--dry-run` shows the conditions). Do that as a separate session.
