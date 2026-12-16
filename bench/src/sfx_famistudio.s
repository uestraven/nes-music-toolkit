; -----------------------------------------------------------------------------
; sfx_famistudio.s -- two ORIGINAL diagnostic sound effects in the FamiStudio
; sound engine's SFX stream format.
;
; Hand-authored rather than generated, because HMP-0 needs the engine's SFX
; path measured and the toolkit's sound-effect front end is HMP-2 work. The
; format was derived from `famistudio_sfx_init`, `famistudio_sfx_play` and
; `famistudio_sfx_update` in the vendored engine (read 2026-12-16):
;
;   * the data begins with ONE WORD pointing at the effect pointer table;
;     `sfx_init` reads it at offsets 0 and 1. A PAL build would carry a second
;     word, which is why the indirection exists at all;
;   * `sfx_play` takes the effect number in A, doubles it and reads a word
;     from that table;
;   * a stream is then a sequence of:
;       $80+n, v   write value v into output-buffer slot n
;       1..127     hold for that many frames
;       $00        end of effect
;   * output-buffer slots, read off `famistudio_update`'s write-out and the
;     `sfx_buffer+6` triangle comment:
;       0,1,2   pulse 1 volume, period low, period high
;       3,4,5   pulse 2 volume, period low, period high
;       6,7,8   triangle linear counter, period low, period high
;       9,10    noise volume, noise period
;
; Sound-effect ARBITRATION in this engine is by volume: `sfx_update` compares
; the effect's volume nibble against the music's on the same channel and the
; louder one wins, per channel, per frame. That is the whole priority model,
; and HMP-0 §11's "sound effect priority" and "music channel interruption and
; restoration" are both consequences of it -- restoration is automatic because
; the music's own output buffer is never overwritten at source.
;
; Pulse period values are computed as p = 1789773 / (16 * f) - 1 (NTSC), per
; https://www.nesdev.org/wiki/APU_Pulse (read 2026-12-16).
; -----------------------------------------------------------------------------

.include "bench.inc"

.segment "SFXDATA"

.export sfx_data_bench
sfx_data_bench:
        .word sfx_table             ; NTSC effect pointer table

sfx_table:
        .word sfx_confirm           ; effect 0
        .word sfx_impact            ; effect 1

; ---- effect 0: a two-step rising confirmation blip on pulse 1 --------------
; A4 (period 253) then E5 (period 169), 4 frames each, then silence.
sfx_confirm:
        .byte $80, $BF              ; pulse 1 volume: duty 50%, halt, volume 15
        .byte $81, <253             ; pulse 1 period low
        .byte $82, >253 | $08       ; pulse 1 period high + length counter load
        .byte 4                     ; hold 4 frames
        .byte $81, <169
        .byte $82, >169 | $08
        .byte 4
        .byte $80, $B0              ; volume 0: release the channel to the music
        .byte $00                   ; end

; ---- effect 1: a short percussive impact on the noise channel --------------
sfx_impact:
        .byte $89, $3F              ; noise volume: halt, constant volume 15
        .byte $8A, $05              ; noise period index 5
        .byte 2
        .byte $89, $38              ; volume 8
        .byte $8A, $07
        .byte 2
        .byte $89, $34              ; volume 4
        .byte 3
        .byte $89, $30              ; volume 0
        .byte $00                   ; end
