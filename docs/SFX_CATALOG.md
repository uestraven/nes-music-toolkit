# Sound effect catalogue

22 effects, NMT-SFX format v1. 750 bytes of stream data plus a 46-byte pointer table.

> Every asset listed here is an ARTISTIC CANDIDATE pending Executive approval. Technical acceptance of HMP-2 is not artistic approval of its instruments, sound effects or demonstration compositions (HMP-2 section 20).

## How the runtime decides which sound wins

Unchanged from the runtime; the toolkit adds no priority system (HMP-2 section 8).

- **pulse and noise** -- the effect wins when its volume nibble is >= the music's; ties go to the effect
- **triangle** -- no comparison; an effect with a nonzero triangle slot always wins, because the triangle has no volume to compare
- **stream order** -- streams are mixed CH0, CH1, ... against the running output buffer, so a higher-numbered stream beats a lower-numbered one on a tie
- **restoration** -- automatic: the music rewrites the whole output buffer every frame before any effect is mixed in, so an effect that ends simply stops winning

`loudness` below is the band an effect was AUTHORED at and `stream` is advice to the game integration. Neither is a runtime mechanism: the runtime compares volume nibbles and stream order, and that is all.

## Index

The **index** is what `famistudio_sfx_play` takes in A. An out-of-range index plays nothing and reports nothing.

### Battle (10)

| Index | Identifier | Name | Role | Channels | Frames | Seconds | Bytes | Loudness | Stream |
|--:|---|---|---|---|--:|--:|--:|---|---|
| 0 | `battle.defeat` | Enemy Defeated | an enemy is destroyed | noise, pulse1 | 34 | 0.57 | 113 | loud | urgent |
| 1 | `battle.fire` | Fire | a fire spell resolving | noise | 32 | 0.53 | 60 | loud | urgent |
| 2 | `battle.heal` | Healing | restorative magic taking effect | pulse1 | 21 | 0.35 | 34 | medium | normal |
| 3 | `battle.ice` | Ice | an ice spell resolving | pulse1 | 16 | 0.27 | 50 | loud | urgent |
| 4 | `battle.impact` | Impact | a blow connecting with a target | noise, triangle | 10 | 0.17 | 27 | loud | urgent |
| 5 | `battle.magic` | Magic Cast | a spell being cast, before its element resolves | pulse1 | 18 | 0.30 | 60 | medium | normal |
| 6 | `battle.miss` | Miss | an attack that evades or fails to connect | noise | 7 | 0.12 | 21 | medium | normal |
| 7 | `battle.status` | Status Effect | a status ailment or buff being applied | pulse2 | 20 | 0.33 | 31 | medium | normal |
| 8 | `battle.sword` | Sword Swing | a melee weapon swung through the air | noise | 10 | 0.17 | 30 | loud | urgent |
| 9 | `battle.thunder` | Lightning | a lightning spell resolving | noise | 22 | 0.37 | 50 | loud | urgent |

### Exploration (6)

| Index | Identifier | Name | Role | Channels | Frames | Seconds | Bytes | Loudness | Stream |
|--:|---|---|---|---|--:|--:|--:|---|---|
| 16 | `world.chest_open` | Chest Opening | a treasure chest, drawer or lid being opened | noise, pulse1 | 20 | 0.33 | 45 | medium | normal |
| 17 | `world.door_open` | Door Opening | a door, gate or portcullis swinging open | noise | 20 | 0.33 | 48 | medium | normal |
| 18 | `world.footstep` | Footstep | one step while walking | noise | 3 | 0.05 | 12 | soft | ambient |
| 19 | `world.interact` | Interaction | examining scenery, signs and immobile objects | noise, pulse2 | 5 | 0.08 | 17 | soft | ambient |
| 20 | `world.item_get` | Item Acquired | an item is added to the inventory | pulse1 | 14 | 0.23 | 16 | medium | normal |
| 21 | `world.save` | Save Confirmed | the game state has been written successfully | pulse1 | 20 | 0.33 | 25 | medium | normal |

### Interface (6)

| Index | Identifier | Name | Role | Channels | Frames | Seconds | Bytes | Loudness | Stream |
|--:|---|---|---|---|--:|--:|--:|---|---|
| 10 | `ui.cancel` | Cancel | backs out of a menu or declines a prompt | pulse2 | 8 | 0.13 | 13 | medium | normal |
| 11 | `ui.confirm` | Confirm | accepts a menu selection | pulse2 | 8 | 0.13 | 13 | medium | normal |
| 12 | `ui.cursor` | Cursor Move | moves the selection between menu entries | pulse2 | 2 | 0.03 | 10 | soft | ambient |
| 13 | `ui.invalid` | Invalid Selection | rejects an impossible action | pulse2 | 8 | 0.13 | 25 | medium | urgent |
| 14 | `ui.menu_close` | Menu Close | closes a menu or window | pulse2 | 6 | 0.10 | 25 | soft | normal |
| 15 | `ui.menu_open` | Menu Open | opens a menu or window | pulse2 | 6 | 0.10 | 25 | soft | normal |

## Descriptions

### `battle.defeat` -- Enemy Defeated (index 0)

A long falling pulse glide across two octaves, C5 down to C3, with a noise wash beneath it that decays over the same span. The descent is the longest in the library at eighteen frames, which is what gives a defeat its sense of collapse.

### `battle.fire` -- Fire (index 1)

Sustained broadband noise whose period wanders up and then back down across twenty-four frames while the volume falls. The wandering period is what makes it roar rather than hiss -- a fixed period for this long reads as static.

### `battle.heal` -- Healing (index 2)

A rising arpeggio across an octave and a half -- C5, G5, C6, E6 -- at 50% duty, each note three frames, with the last held and faded. Pure, consonant and upward, which is the opposite of every damage effect here.

### `battle.ice` -- Ice (index 3)

No noise at all: a very high 12.5% duty pulse falling from C7 to G5 over ten frames. The thin duty and the high register are brittle and glassy, which is how this channel says cold -- and using no noise is what keeps it from sounding like Fire.

### `battle.impact` -- Impact (index 4)

A multi-channel hit: a periodic-mode noise crack at a low period with a triangle thud two octaves below it. The triangle supplies body that the noise channel cannot, and because the triangle has no volume control it is gated off after five frames rather than faded.

### `battle.magic` -- Magic Cast (index 5)

A two-octave rising pulse glide, C4 to C6 over twelve frames, then a fade. Used as the common preamble to the elemental effects, so that casting reads as one action with three possible outcomes.

### `battle.miss` -- Miss (index 6)

A thin, fast whiff: high broadband noise sweeping up in period from 0 to 6 over four frames at medium volume. Quieter and shorter than Sword Swing, and sweeping the opposite way, so a miss is immediately distinguishable from a hit.

### `battle.status` -- Status Effect (index 7)

An unsettled wobble: the pulse alternates between F4 and F#4 -- a semitone apart, which beats rather than reads as a melody -- four times at 25% duty. Neither rising nor falling, because a status change is neither good nor bad until the player reads what it was.

### `battle.sword` -- Sword Swing (index 8)

Broadband noise sweeping from a tight period 2 down to 9 over six frames, then falling away. The downward period sweep is the doppler-like whoosh of something moving past; a static burst reads as a hit instead.

### `battle.thunder` -- Lightning (index 9)

One instantaneous crack at the tightest noise period and full volume, then an immediate drop to a long low rumble that decays over twenty frames. The crack and the rumble are a single gesture, and the abruptness between them is the whole effect.

### `ui.cancel` -- Cancel (index 10)

The exact inverse of Confirm: E5 falling to A4. Pairing the two by interval rather than by timbre is what makes the relationship audible.

### `ui.confirm` -- Confirm (index 11)

A rising perfect fifth, A4 to E5, four frames each. Rising reads as acceptance; Cancel is the same interval falling.

### `ui.cursor` -- Cursor Move (index 12)

Two frames at volume 7. The shortest and quietest effect in the library, because it fires on every single press of the d-pad and anything longer becomes a stutter when the player holds a direction.

### `ui.invalid` -- Invalid Selection (index 13)

A low buzz at 12.5% duty that falls a minor second over six frames. The narrow duty is thin and unpleasant on purpose, and the downward semitone is the smallest interval that still reads as wrong rather than as a note.

### `ui.menu_close` -- Menu Close (index 14)

Menu Open reversed: C6 falling to C5 over six frames. The mirror is exact, which is what makes open and close feel like one gesture in two directions.

### `ui.menu_open` -- Menu Open (index 15)

A rising octave sweep, C5 to C6 over six frames, at 25% duty. Swept rather than stepped so that it reads as a panel moving rather than as two notes.

### `world.chest_open` -- Chest Opening (index 16)

A multi-channel effect: a woody noise creak and, four frames in, a bright pulse chime a twelfth above it. One effect stream writes both channels' output slots, so the two are guaranteed to stay in step -- which they would not be if the game had to fire two effects and hope.

### `world.door_open` -- Door Opening (index 17)

A creak: periodic noise sliding from period 4 down to 13 over fourteen frames while the volume falls away. The periodic mode gives it the woody pitch a hiss cannot, and the slide is what makes it a movement rather than an impact.

### `world.footstep` -- Footstep (index 18)

Three frames of mid-range hiss at volume 6. Quiet, because it repeats roughly twice a second for as long as the player moves, and short enough that consecutive steps never overlap.

### `world.interact` -- Interaction (index 19)

A soft two-channel tap: a single noise tick with a short pulse blip over it. Deliberately neutral -- it answers the player's button press without implying success or failure, which is what separates it from Confirm.

### `world.item_get` -- Item Acquired (index 20)

A rising major triad -- C5, E5, G5 -- four frames each at 25% duty. A triad rather than a sweep, because an acquisition should feel resolved, and a major shape is the plainest way to say so.

### `world.save` -- Save Confirmed (index 21)

A wide ascending arpeggio, C5 to G5 to C6, with the final note held eight frames. The widest and longest interface-like gesture in the library, because saving is the rarest and most reassuring confirmation the game gives.

