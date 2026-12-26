#!/bin/sh
# Build sensord + the plugin runtime (t65u). No make on the board, so a plain script.
#   sh sensord/build.sh [out_dir]        (default: data/sensord/bin next to this folder)
#   sh sensord/build.sh test [out_dir]   C unit tests (ctx writer, scheduler)
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
MODE=build; [ "$1" = test ] && { MODE=test; shift; }
OUT=${1:-$HERE/../data/sensord/bin}
CC=${CC:-gcc}
CFLAGS="-O2 -Wall -Wextra -Wno-unused-parameter -std=gnu11"
GPIOD=""; [ -f /usr/include/gpiod.h ] && GPIOD="-DHAVE_GPIOD"
mkdir -p "$OUT"
if [ $MODE = test ]; then
  $CC $CFLAGS -o "$OUT/test_ctx" "$HERE/tests/test_ctx.c" "$HERE/ctxfile.c" && "$OUT/test_ctx"
  $CC $CFLAGS -o "$OUT/test_sched" "$HERE/tests/test_sched.c" "$HERE/sched.c" && "$OUT/test_sched"
  exit 0
fi
$CC $CFLAGS -o "$OUT/sensord.new" "$HERE/sensord.c" "$HERE/sched.c" && mv "$OUT/sensord.new" "$OUT/sensord"
$CC $CFLAGS $GPIOD -c -o "$OUT/sensor_rt.o" "$HERE/sensor_rt.c"
$CC $CFLAGS -c -o "$OUT/ctxfile.o" "$HERE/ctxfile.c"
rm -f "$OUT/libsensorrt.a" && ar rcs "$OUT/libsensorrt.a" "$OUT/sensor_rt.o" "$OUT/ctxfile.o"
echo "built $OUT/sensord $OUT/libsensorrt.a"
