# The hold'em bots

River House's hold'em bots play with [NoRegrets](https://github.com/conorarmstrong/noregrets) by Conor Armstrong
(MIT licence, see `LICENSE`), an open copy of the methods behind the Pluribus poker bot: it learns by playing
itself. Its other half, working out turn and river decisions afresh during play, is switched off here because it won
less against players who do not play like it does.

NoRegrets does not come with a trained player, so it has to be built and trained once:

    sh noregrets/setup.sh

It makes three files here that git ignores: `bot` (the program), `ring.bin` (three to six players) and `duel.bin`
(two players). Until the files exist, hold'em bots play the simple game in `bots.py`, which also plays Omaha. Windows is not
supported by the script, so bots there use the simple game.

`river-house.patch` is what River House changes in NoRegrets: training that merges nearly identical situations at
tables of three or more (so each gets enough practice, and it fits in a laptop's memory), a small file
format for the trained player, and a mode that answers one decision at a time.

**Limits.** This is far less training than the author's own reference player, and it is trained for stacks of 100 big
blinds. With much deeper or shorter stacks, or with more than six players in the hand, expect weaker play.

**Measured** against the simple game in `bots.py`, 100 big blinds deep, every deal played twice with sides swapped:
two players +68 ± 23 big blinds per 100 hands (8,000 hands), six players +28 ± 9 (16,000 hands). It has not been
tested against people.
