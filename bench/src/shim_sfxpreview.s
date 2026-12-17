; -----------------------------------------------------------------------------
; shim_sfxpreview.s -- plays ONE sound effect, once, at boot.
;
; Used only to render an individual preview of a single effect
; (tools/make_previews.py). The benchmark shim cannot do this job: its
; BENCH_SFX_EVERY path alternates between effect 0 and effect 1, so a
; one-effect preview library would spend half its time asking for an index that
; does not exist.
;
; The music path is still initialised, with a silent song, because
; `famistudio_init` sets up the output buffer the effect is mixed into and an
; effect played without it would be mixing into uninitialised RAM. The song is
; never started, so nothing competes with the effect and the preview is the
; effect alone -- which is the only way to hear what the effect itself sounds
; like, since over music the volume arbitration may keep part of it off the APU
; entirely.
;
; The configuration is identical to the qualification builds, so a preview is of
; the same engine the project would ship.
; -----------------------------------------------------------------------------

.include "bench.inc"

.import famistudio_init, famistudio_update
.import famistudio_sfx_init, famistudio_sfx_play
.import music_data_bench, sfx_data_bench

SFX_STREAM_STRIDE = 15              ; FAMISTUDIO_SFX_STRUCT_SIZE

.segment "AUDIOCODE"

.proc bench_audio_init
        lda #1                      ; 1 = NTSC
        ldx #<music_data_bench
        ldy #>music_data_bench
        jsr famistudio_init
        ldx #<sfx_data_bench
        ldy #>sfx_data_bench
        jsr famistudio_sfx_init
        ; Effect 0 on stream 0. No famistudio_music_play: the song stays
        ; stopped so the preview is the effect by itself.
        ldx #0                      ; stream 0 is byte offset 0
        lda #0                      ; effect index 0
        jsr famistudio_sfx_play
        rts
.endproc

.proc bench_audio_update
        jmp famistudio_update
.endproc
