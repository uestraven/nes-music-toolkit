; -----------------------------------------------------------------------------
; sfxtest.s -- a host-driven harness for qualifying sound effect behaviour.
;
; HMP-2 section 12 requires sound effect duration, termination, replacement,
; concurrency, music interruption, music restoration and invalid identifiers to
; be verified. None of those can be checked from a ROM that plays one fixed
; effect at boot: they are all about WHEN an effect is started relative to
; another effect and to the music.
;
; So this ROM takes its orders from RAM. The host writes a command into a
; mailbox, the ROM executes it on the next frame and clears the trigger, and the
; host then reads the APU registers back. The verification emulator can write
; RAM directly, so the host has frame-exact control over the one thing that
; matters -- the moment an effect starts -- without any of it being compiled in.
;
; THE MAILBOX (zero page, exported so the host can find it by name rather than
; by a hard-coded address):
;
;   sfxtest_effect    effect index to play
;   sfxtest_stream    0 or 1: which of the two streams to play it on
;   sfxtest_trigger   nonzero: play `effect` on `stream` this frame, then clear
;   sfxtest_music     1 = music should be playing, 0 = stopped
;   sfxtest_music_set nonzero: apply `music` this frame, then clear
;
; The audio update runs ONCE PER FRAME FROM THE MAIN LOOP, never from the NMI,
; exactly as in the benchmark harness and for the same reason.
; -----------------------------------------------------------------------------

.include "bench.inc"

.import famistudio_init, famistudio_music_play, famistudio_music_stop
.import famistudio_update, famistudio_sfx_init, famistudio_sfx_play
.import music_data_bench, sfx_data_bench

; `famistudio_sfx_play` takes a BYTE OFFSET in X, not a stream index: the
; streams are FAMISTUDIO_SFX_STRUCT_SIZE = 15 bytes apart. Restated here with
; its derivation because this file does not include the engine source.
SFXTEST_STREAM_STRIDE = 15

.segment "ZEROPAGE"
nmi_count:          .res 1
.export sfxtest_effect, sfxtest_stream, sfxtest_trigger
.export sfxtest_music, sfxtest_music_set
sfxtest_effect:     .res 1
sfxtest_stream:     .res 1
sfxtest_trigger:    .res 1
sfxtest_music:      .res 1
sfxtest_music_set:  .res 1

.segment "BSS"
.export bench_frames
bench_frames:       .res 2

.segment "CODE"

.proc reset
        sei
        cld
        ldx #$FF
        txs
        inx
        stx PPUCTRL
        stx PPUMASK

        ldx #$40
        stx APU_FRAMECTR            ; $4017 = $40: frame IRQ inhibited
        ldx #0
        stx APU_DMC_FREQ
        stx APU_STATUS
        stx MMC3_IRQ_DISABLE

        bit PPUSTATUS
:       bit PPUSTATUS
        bpl :-

        lda #0
        tax
:       sta $0000, x
        sta $0200, x
        sta $0300, x
        sta $0400, x
        sta $0500, x
        sta $0600, x
        sta $0700, x
        inx
        bne :-

:       bit PPUSTATUS
        bpl :-

        lda #MMC3_SEL_PRG_A
        sta MMC3_BANK_SELECT
        lda #0
        sta MMC3_BANK_DATA
        lda #MMC3_SEL_PRG_B
        sta MMC3_BANK_SELECT
        lda #1
        sta MMC3_BANK_DATA
        lda #0
        sta MMC3_MIRROR
        lda #$40
        sta MMC3_PRG_RAM

        ; ---- audio ----
        lda #1                      ; 1 = NTSC
        ldx #<music_data_bench
        ldy #>music_data_bench
        jsr famistudio_init
        ldx #<sfx_data_bench
        ldy #>sfx_data_bench
        jsr famistudio_sfx_init
        ; The music does NOT start automatically: a test that wants music says
        ; so through the mailbox, and a test of an effect in isolation must be
        ; able to run with the music stopped.

        bit PPUSTATUS
:       bit PPUSTATUS
        bpl :-
        lda #0
        sta nmi_count
        lda #PPUCTRL_NMI
        sta PPUCTRL

        lda nmi_count
:       cmp nmi_count
        beq :-                      ; burn the first NMI

main_loop:
        lda nmi_count
:       cmp nmi_count
        beq :-

        ; Wait past vertical blank with the same calibrated delay the benchmark
        ; harness uses, so a measured window here is comparable with one there.
        ; Polling $2002 for the END of vblank cannot work: reading it clears the
        ; flag, so the second read returns zero either way.
        ldy #2
delay_outer:
        ldx #0
delay_inner:
        dex
        bne delay_inner
        dey
        bne delay_outer

        ; ---- the mailbox ----
        lda sfxtest_music_set
        beq no_music_cmd
        lda #0
        sta sfxtest_music_set
        lda sfxtest_music
        beq stop_music
        lda #0                      ; song 0
        jsr famistudio_music_play
        jmp no_music_cmd
stop_music:
        jsr famistudio_music_stop
no_music_cmd:

        lda sfxtest_trigger
        beq no_sfx_cmd
        lda #0
        sta sfxtest_trigger
        ; X = stream * 15, computed rather than looked up so the derivation is
        ; visible: stream 0 -> 0, stream 1 -> 15.
        ldx #0
        lda sfxtest_stream
        beq :+
        ldx #SFXTEST_STREAM_STRIDE
:       lda sfxtest_effect
        jsr famistudio_sfx_play
no_sfx_cmd:

        jsr famistudio_update

        inc bench_frames
        bne :+
        inc bench_frames+1
:       jmp main_loop
.endproc

.proc nmi_handler
        pha
        inc nmi_count
        pla
        rti
.endproc

.proc irq_handler
        pha
        lda #0
        sta MMC3_IRQ_DISABLE
        lda APU_STATUS
        pla
        rti
.endproc

.segment "VECTORS"
        .addr nmi_handler
        .addr reset
        .addr irq_handler
