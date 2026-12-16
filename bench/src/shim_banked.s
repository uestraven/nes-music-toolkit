; -----------------------------------------------------------------------------
; shim_banked.s -- the fixed-bank audio service for the banked qualification ROM.
;
; This is the shape the integration contract proposes: the main loop calls ONE
; fixed-bank entry point, which sets up a far call into the audio bank and
; returns. The benchmark measures from the main loop's `jsr` to its return, so
; the figure it produces is the WHOLE audio-service cost with nothing left out
; and nothing counted twice -- which is what HMP-1 section 7 asks for.
;
; The audio bank's own entry points are in `shim_famistudio.s`, which is linked
; into AUDIOCODE and therefore into bank 0.
; -----------------------------------------------------------------------------

.include "bench.inc"

.import bench_far_call, mmc3_set_prg_a
.importzp far_bank, far_addr
.import mmc3_banks
.import bench_frames
.import banked_audio_init, banked_audio_update

AUDIO_BANK    = 0
RESOURCE_BANK = 2       ; what window A holds between audio calls

.segment "CODE"

.export bench_audio_init, bench_audio_update

; -----------------------------------------------------------------------------
; bench_audio_init -- called once, from boot, in forced blank.
;
; The integration contract recommends making the first update here: it is the
; dearest one, because it establishes every envelope, and in a scene load there
; is no frame deadline. This ROM does the same so the per-frame figures below
; describe steady playback and not initialisation.
; -----------------------------------------------------------------------------
.proc bench_audio_init
        ; Put a RESOURCE bank in window A first, the way a scene load does, so
        ; every far call has something real to restore. A trampoline that
        ; "restored" the bank it had just mapped would pass a test that proves
        ; nothing.
        lda #RESOURCE_BANK
        jsr mmc3_set_prg_a

        lda #AUDIO_BANK
        sta far_bank
        lda #<banked_audio_init
        sta far_addr+0
        lda #>banked_audio_init
        sta far_addr+1
        jsr bench_far_call

        ; The first update, in boot. It is COUNTED, because `bench_frames` is
        ; the oracles' definition of "how many score frames have been played"
        ; and an uncounted update puts the banked build one score frame ahead
        ; of the flat one. Measured: comparing the two placements frame for
        ; frame, the banked build showed the second note where the flat build
        ; showed the first.
        jsr bench_audio_update
        inc bench_frames
        bne :+
        inc bench_frames+1
:       rts
.endproc

; -----------------------------------------------------------------------------
; bench_audio_update -- one call per frame from the main loop.
; -----------------------------------------------------------------------------
.proc bench_audio_update
        lda #AUDIO_BANK
        sta far_bank
        lda #<banked_audio_update
        sta far_addr+0
        lda #>banked_audio_update
        sta far_addr+1
        jmp bench_far_call
.endproc
