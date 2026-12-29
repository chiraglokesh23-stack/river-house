#!/bin/sh
# Builds NoRegrets for River House and trains it. Needs git and Rust (https://rustup.rs).
# About an hour on a recent laptop with 16 GB of memory. Close other big programs first.
set -eu
cd "$(dirname "$0")"
COMMIT=757f769
WORK=work
if [ ! -d $WORK ]; then
  git clone https://github.com/conorarmstrong/noregrets $WORK.part
  git -C $WORK.part checkout --quiet $COMMIT
  git -C $WORK.part apply ../river-house.patch
  mv $WORK.part $WORK
fi
# Rust's linker does not read the macOS 27 SDK yet, so use the one before it when it is there.
OLDER=/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk
if [ "$(uname)" = Darwin ] && [ -d $OLDER ]; then export SDKROOT=$OLDER; fi
(cd $WORK && cargo build --release --locked)
BOT=$WORK/target/release/pluribus
[ -f $WORK/buckets.bin ] || $BOT bucket-table --out $WORK/buckets.bin
[ -f duel.bin ] || $BOT train --players 2 --iters 60000000 --bucket-table $WORK/buckets.bin --out duel.bin
[ -f ring.bin ] || $BOT train --players 6 --iters 500000000 --bucket-table $WORK/buckets.bin --out ring.bin
cp $BOT bot
echo 'Done. Restart River House and the hold'\''em bots will use it.'
