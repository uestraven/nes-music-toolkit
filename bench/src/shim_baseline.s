; -----------------------------------------------------------------------------
; shim_baseline.s -- the null candidate.
;
; `bench_audio_update` does nothing but return. Its purpose is to establish the
; harness's own per-frame cost so that every candidate's figure can be reported
; as a cost ATTRIBUTABLE TO THE PLAYBACK ENGINE rather than as a raw frame
; total. The baseline is subtracted explicitly and the subtraction is shown.
; -----------------------------------------------------------------------------

.include "bench.inc"

.segment "AUDIOCODE"

.proc bench_audio_init
        rts
.endproc

.proc bench_audio_update
        rts
.endproc
