#!/usr/bin/env bash
# Stage 0a-0c of docs/experiments/vision/thriftycam-vs-ov9281: what does a camera offer, and what does it
# really deliver? Run on the Pi with the camera plugged into a USB3 (blue) port. Read-only apart from
# briefly stopping PhotonVision, which holds the camera.
#
#   bash ~/bench/code/camera-survey.sh [--device /dev/video0] [--out DIR] [--seconds 5]
#
# Writes to DIR (default ~/bench/results/survey-<device>-<time>):
#   usb.txt            lsusb -t and the camera's line: look for 5000M (USB3) vs 480M (USB2)
#   formats.txt        v4l2-ctl --list-formats-ext: every pixel format, size and advertised fps
#   controls.txt       v4l2-ctl --all: exposure, gain, auto-exposure, etc. and their ranges
#   delivered.csv      for each size x format x fps tried: the fps the camera DELIVERED over --seconds,
#                      and the average frame size (MJPG) or an error. Advertised is not delivered.
#   summary.txt        the same, readable, plus a reminder of what to copy into the experiment's spec table
# Then pick the modes worth timing and run the frame-cost steps on them (capture, then inspect/inflight):
#   bash ~/bench/code/run.sh capture --results DIR --name tc800 --width 800 --height 600 --fps 100
set -uo pipefail

DEV=/dev/video0; SECS=5; OUT=""
while [ $# -gt 0 ]; do
    case "$1" in
        --device)  DEV="$2"; shift 2 ;;
        --out)     OUT="$2"; shift 2 ;;
        --seconds) SECS="$2"; shift 2 ;;
        *) echo "unknown option $1" >&2; exit 2 ;;
    esac
done
command -v v4l2-ctl >/dev/null || { echo "needs v4l-utils (sudo apt install v4l-utils)" >&2; exit 2; }
[ -e "$DEV" ] || { echo "$DEV not found. Video devices:" >&2; ls /dev/video* >&2; exit 2; }
OUT="${OUT:-$HOME/bench/results/survey-$(basename "$DEV")-$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$OUT"

echo "== USB =="
{ lsusb -t; echo; lsusb; } 2>&1 | tee "$OUT/usb.txt"
echo "(Camera must sit under a 5000M port. 480M means USB2: move it to the blue port.)"

v4l2-ctl -d "$DEV" --info 2>&1 | tee "$OUT/info.txt"
v4l2-ctl -d "$DEV" --list-formats-ext > "$OUT/formats.txt" 2>&1
v4l2-ctl -d "$DEV" --all > "$OUT/controls.txt" 2>&1
echo; echo "== Advertised modes =="; cat "$OUT/formats.txt"

# PhotonVision holds the camera; stop it and always start it again.
PV=no
if systemctl is-active --quiet photonvision; then
    PV=yes; echo "stopping PhotonVision for the survey"; sudo systemctl stop photonvision
fi
trap '[ "$PV" = yes ] && { echo "starting PhotonVision"; sudo systemctl start photonvision; }' EXIT

# Parse formats.txt into "FOURCC WxH fps" lines (the integer fps of each advertised interval).
modes=$(awk '
  /\[[0-9]+\]:/ { gsub(/[\[\]\x27:]/,""); fmt=$2 }
  /Size: Discrete/ { size=$3 }
  /Interval: Discrete/ { s=$0; sub(/.*\(/,"",s); sub(/ fps\).*/,"",s); if (s!="") printf "%s %s %d\n", fmt, size, s+0.5 }
' "$OUT/formats.txt")

echo "format,size,advertised_fps,delivered_fps,avg_frame_kB,status" > "$OUT/delivered.csv"
echo; echo "== Delivered fps ($SECS s each) =="
while read -r fmt size fps; do
    [ -n "$fmt" ] || continue
    w=${size%x*}; h=${size#*x}
    v4l2-ctl -d "$DEV" --set-fmt-video=width="$w",height="$h",pixelformat="$fmt" >/dev/null 2>&1
    v4l2-ctl -d "$DEV" --set-parm="$fps" >/dev/null 2>&1
    n=$((fps*SECS)); tmp=$(mktemp)
    start=$(date +%s.%N)
    if timeout $((SECS*4+10)) v4l2-ctl -d "$DEV" --stream-mmap=4 --stream-count="$n" --stream-to="$tmp" >/dev/null 2>"$tmp.err"; then
        end=$(date +%s.%N)
        bytes=$(stat -c %s "$tmp")
        delivered=$(awk -v n="$n" -v s="$start" -v e="$end" 'BEGIN{printf "%.1f", n/(e-s)}')
        kb=$(awk -v b="$bytes" -v n="$n" 'BEGIN{printf "%.0f", b/n/1024}')
        status=ok
    else
        delivered=0; kb=0; status="failed: $(head -c 80 "$tmp.err" | tr '\n,' '  ')"
    fi
    rm -f "$tmp" "$tmp.err"
    printf "%-5s %-10s advertised %3s  delivered %6s fps  %5s kB/frame  %s\n" "$fmt" "$size" "$fps" "$delivered" "$kb" "$status"
    echo "$fmt,$size,$fps,$delivered,$kb,$status" >> "$OUT/delivered.csv"
done <<< "$modes"

{
  echo "Survey of $DEV, $(date)"
  echo "Camera: $(grep -m1 'Card type' "$OUT/info.txt")"
  echo "Results: $OUT"
  echo
  echo "Delivered vs advertised (raw v4l2 over the USB link, no PhotonVision):"
  column -s, -t "$OUT/delivered.csv"
  echo
  echo "Next, by hand (put the answers in the experiment's spec table):"
  echo "  - shutter type, colour or mono, sensor, FOV: vendor page (not in the v4l2 output)"
  echo "  - MJPG frames of colour vs mono: kB/frame above hints; a colour sensor sends bigger JPEGs"
  echo "  - exposure range: controls.txt, exposure_time_absolute / exposure_absolute (units are 100 us)"
  echo "  - does PhotonVision list the camera and accept manual exposure and gain?"
  echo "  - temperature after the survey: bash ~/bench/code/run.sh env --results $OUT/env"
} | tee "$OUT/summary.txt"
