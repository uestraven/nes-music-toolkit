; -----------------------------------------------------------------------------
; songtest.s -- a host-driven harness for qualifying the COLLECTION BOUNDARY.
;
; HMP-2-R1 §3 requires the maximum collection size to be validated against the
; pinned production runtime: that 18 distinct song records play, that index 17
; in particular plays, that an out-of-range index behaves correctly while music
; is already playing, and that no pointer resolves incorrectly.
;
; None of that can be checked from a ROM that plays one fixed song, so this one
; takes a song index from RAM. The host writes the index and a trigger, the ROM
; calls `famistudio_music_play` with it on the next frame, and the host reads
; the APU back to see which song actually started.
;
; THE MAILBOX (zero page, exported so the host finds it by name):
;
;   songtest_index    the song index to play
;   songtest_play     nonzero: play `index` this frame, then clear
;   songtest_stop     nonzero: stop the music this frame, then clear
;
; The audio update runs ONCE PER FRAME FROM THE MAIN LOOP, never from the NMI,
; as everywhere else in this project.
;
; The engine's own index validation is `cmp (song_list),y / bcc @valid / rts`,
; so an out-of-range index returns without playing and WITHOUT REPORTING. That
; is the behaviour this harness exists to observe: the host compares a run that
; asked for a bad index against one that asked for nothing at all.
; -----------------------------------------------------------------------------

.include "bench.inc"

.import famistudio_init, famistudio_music_play, famistudio_music_stop
.import famistudio_update
.import music_data_bench

.segment "ZEROPAGE"
nmi_count:          .res 1
.export songtest_index, songtest_play, songtest_stop
songtest_index:     .res 1
songtest_play:      .res 1
songtest_stop:      .res 1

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
        stx APU_FRAMECTR            ; frame IRQ inhibited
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

        lda #1                      ; 1 = NTSC
        ldx #<music_data_bench
        ldy #>music_data_bench
        jsr famistudio_init
        ; No song is started: the host chooses which, and a boundary test must
        ; be able to observe the state before anything has played.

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

        ; Past vertical blank with the same calibrated delay the other
        ; harnesses use, so a measurement here is comparable with one there.
        ldy #2
delay_outer:
        ldx #0
delay_inner:
        dex
        bne delay_inner
        dey
        bne delay_outer

        lda songtest_stop
        beq no_stop
        lda #0
        sta songtest_stop
        jsr famistudio_music_stop
no_stop:
        lda songtest_play
        beq no_play
        lda #0
        sta songtest_play
        lda songtest_index
        jsr famistudio_music_play
no_play:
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
