; -----------------------------------------------------------------------------
; shim_nmtc.s -- HMP-0 Candidate C harness glue.
; -----------------------------------------------------------------------------

.include "bench.inc"

.import nmtc_init, nmtc_update
.import nmtc_song_bench

.segment "AUDIOCODE"

.proc bench_audio_init
        ldx #<nmtc_song_bench
        ldy #>nmtc_song_bench
        jmp nmtc_init
.endproc

.proc bench_audio_update
        jmp nmtc_update
.endproc
