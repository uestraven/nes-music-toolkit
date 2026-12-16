; -----------------------------------------------------------------------------
; nsf_entry.s -- the INIT and PLAY entry points for an NSF image.
;
; An NSF player supplies the machine: it clears RAM, silences the APU, calls
; INIT once with the song number in A and the region in X, then calls PLAY at
; the header's stated rate. There is no reset vector and no NMI handler of our
; own, so the harness's `reset` is deliberately NOT linked into an NSF.
;
; This is the SAME playback engine and the SAME music data as the cartridge
; build. Only the linker configuration and these two entry points differ, which
; is what lets an NSF be used for review while keeping the cartridge ROM as the
; authoritative production artifact.
;
; Reference: https://www.nesdev.org/wiki/NSF (read 2026-12-16).
; -----------------------------------------------------------------------------

.include "bench.inc"

.segment "NSFENTRY"

.export nsf_init, nsf_play

; -----------------------------------------------------------------------------
; nsf_init -- A = song number, X = 0 for NTSC and 1 for PAL.
;
; The song number is ignored: every image this toolkit builds carries exactly
; one song, and silently playing the wrong one would be worse than ignoring the
; argument. The region is ignored because the engines are built NTSC-only; an
; NSF played as PAL will run at 50 Hz and sound slow, which is a property of
; the player's choice and not something the image can correct.
; -----------------------------------------------------------------------------
.proc nsf_init
        jmp bench_audio_init
.endproc

.proc nsf_play
        jmp bench_audio_update
.endproc
