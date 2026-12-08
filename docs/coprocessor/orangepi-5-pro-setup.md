# Setting up a new Orange Pi 5 Pro

From a blank microSD card to a Pi the robot code can use. About 30 minutes per board. Written for the
Orange Pi 5 Pro (v1.2); our first two Pis are Orange Pi 5s and follow the same steps with a different image.

You need: the Pi, a **name-brand microSD card, 32 GB or more** (a failing card died mid-flash on 11-25, so
don't reuse a card that logged bad blocks), a 5 V / 3 A or better USB-C power supply (a weak one makes the
Ethernet link drop every ~20 s), a USB-Ethernet adapter on the laptop, the camera, and this repo.

## 1. Flash the card

1. Download the image (about 595 MB):
   [photonvision-v2026.3.4-linuxarm64_orangepi5pro.img.xz](https://github.com/PhotonVision/photonvision/releases/download/v2026.3.4/photonvision-v2026.3.4-linuxarm64_orangepi5pro.img.xz).
   Don't use the plain `orangepi5` file: it is for a different board. Other versions are on the
   [PhotonVision releases page](https://github.com/PhotonVision/photonvision/releases); pick the file ending `_orangepi5pro.img.xz`.
2. Install **Raspberry Pi Imager 2.0.0**:
   [imager-v2.0.0.exe](https://github.com/raspberrypi/rpi-imager/releases/download/v2.0.0/imager-v2.0.0.exe).
   PhotonVision says versions 2.0.2 and later fail to write to SD cards, and Balena Etcher is no longer supported.
3. In Imager: **Use custom**, pick the `.img.xz`, then pick the card. Check the size shown matches your card,
   since the laptop's own drives are listed too. Decline the "edit settings" prompt, then Write and wait for the verify.
4. Eject the card, put it in the Pi's microSD slot, connect the camera and Ethernet, then power on. Wait one minute.

The black stick on the "ANT" connector is the Wi-Fi/Bluetooth antenna. We don't use the Pi's radio, and leaving it
unplugged does no harm to anything we run. Whatever you do with it, Wi-Fi must be off when the Pi goes on the robot.

## 2. Connect the Pi to the laptop

Plug the USB-Ethernet adapter straight into the Pi, then turn on Internet Connection Sharing as described in
[orangepi-internet-access.md](orangepi-internet-access.md) (steps 1 and 2). The bootstrap finds the Pi after that.
Turn sharing off when you finish.

## 3. Check the login first

The PhotonVision images changed their login from `pi` to **`photon` / `vision`** (notes 7-26), and the bootstrap
and `setup-orangepi.sh` only work as the **`pi`** account. Check which logins this image has:

```powershell
ssh pi@photonvision.local        # password raspberry, if the account exists
ssh photon@photonvision.local    # password vision
```

If `pi` works, go to step 4.

**If only `photon` works, create the `pi` account** (one time per board). Log in as `photon`, then paste these
two lines:

```bash
sudo useradd -m -s /bin/bash -G sudo,video pi
echo 'pi:raspberry' | sudo chpasswd
```

Type `exit`, then check `ssh pi@photonvision.local` works with password `raspberry` (the same password the
logbench config uses for our other Pis). Go to step 4; the bootstrap installs the team key and passwordless sudo
for `pi`. If the first line says `useradd: user 'pi' already exists`, the account is there already: only run the
second line.

## 4. Run the bootstrap

From the repo's `coprocessor` folder. The board isn't in `robots.json`, so give it a name and camera by hand.
Pick a **new** name for each board (letters, digits, `_`, `-`); it must differ from `LeftPi` and `RightPi`.

```powershell
cd coprocessor
.\Bootstrap-OrangePi.ps1 -BoardName <Name> -Cameras <camera>
```

Examples of `<Name>`: `FrontPi`, `BenchPi1`. The camera name is the recorder instance and recordings folder, such as
`front`. With no options at all it runs a wizard and asks the same questions.

It stops with exact instructions when it needs a person: pressing **ACTIVATE** on the camera in PhotonVision
(`http://<pi>:5800`), or typing the Pi password once to install the team key. It is safe to re-run.

## 5. Verify

The bootstrap's last step runs these checks. Run them again any time:

```powershell
ssh -i $HOME\.ssh\id_ed25519_orangepi pi@<pi-address> "bash ~/coprocessor/setup-orangepi.sh --status"
```

Healthy means: the Python environment imports `ntcore`, a board name is set, and `photonvision`,
`orangepi-nt-publisher` and each `orangepi-vision-recorder@<camera>` are **active** and **enabled**. That proves the
services run, not that the data is right. Also check:

- PhotonVision shows the camera, the team number is **1405**, and the camera stream plays.
- With no robot, `coprocessor\sim\Run-SimulatedMatch.ps1` plays a fake match and checks the recordings
  (see `coprocessor\sim\README.md`).
- On the robot network, `/OrangePi/<Name>/` topics appear in NetworkTables.

## Open items for this board type

These are untested on a 5 Pro. Nothing in the scripts was changed for it.

1. **`pi` account.** Step 3 creates it by hand. The bootstrap could do this itself later.
2. **`robots.json`.** New boards need entries (name, address, camera) before `.\Bootstrap-OrangePi.ps1 <Name>` or `-All` works.
3. **Fan.** The 5 Pro has a 5 V, 2-pin, 1.25 mm fan header. `enable-fan.sh` and `check-fan.sh` were written for the
   Orange Pi 5's device tree and have not been run on a 5 Pro. Read the board's temperatures under load first.
4. **Version.** These boards run PhotonVision v2026.3.4; LeftPi and RightPi run v2026.1.1. Keep this in mind
   when comparing experiments across boards.
