; -----------------------------------------------------------------------------
; harness.s -- the common benchmark harness for every HMP-0 playback-engine
;              candidate.
;
; It is deliberately minimal and IDENTICAL for every candidate, so that a
; difference between two measurements is a difference between two playback
; engines and nothing else.
;
; What it does:
;   * boots an MMC3 cartridge the way the NES JRPG Engine boots one: APU frame
;     IRQ inhibited ($4017 = $40), DMC IRQ disabled ($4010 = 0), all channels
;     silenced ($4015 = 0), mapper IRQ disabled;
;   * maps bank 0 into window A ($8000) and bank 1 into window B ($A000),
;     which is what `world_configure_banks` does in the engine;
;   * arms the PPU NMI and nothing else -- rendering stays OFF, because the
;     subject of the measurement is the audio update and a rendering workload
;     would only add noise. The engine's own rendering cost is a separately
;     measured figure and the two are composed arithmetically, never summed
;     from one run.
;   * runs one `bench_audio_update` per frame, immediately after the NMI
;     returns. Starting there guarantees ~29,700 cycles before the next NMI,
;     so no measured update is ever interrupted by one.
;
; Hardware register values are decoded in comments per the engine's own
; convention. References: https://www.nesdev.org/wiki/APU,
; https://www.nesdev.org/wiki/MMC3, https://www.nesdev.org/wiki/PPU_registers
; (read 2026-12-16).
; -----------------------------------------------------------------------------

.include "bench.inc"

.segment "ZEROPAGE"
nmi_count:      .res 1
bench_phase:    .res 1          ; scenario step counter, read by the shim
bench_tmp:      .res 1

.segment "BSS"
; Exported so an oracle can align a score frame with an emulated frame EXACTLY
; rather than inferring the boot length. Inferring it was tried: "the first
; frame on which a channel is enabled" is the frame `famistudio_init` runs, not
; the frame the first update runs, and every envelope comparison was two frames
; out as a result.
.export bench_frames
bench_frames:   .res 2

.segment "CODE"

; -----------------------------------------------------------------------------
; reset -- cold boot.
; -----------------------------------------------------------------------------
.proc reset
        sei
        cld
        ldx #$FF
        txs
        inx                         ; X = 0
        stx PPUCTRL                 ; NMI off while we boot
        stx PPUMASK                 ; rendering off

        ldx #$40
        stx APU_FRAMECTR            ; $4017 = $40: 4-step sequencer, frame IRQ inhibited
        ldx #0
        stx APU_DMC_FREQ            ; $4010 = 0: DMC IRQ disabled, rate 0, no loop
        stx APU_STATUS              ; $4015 = 0: every channel silenced
        stx MMC3_IRQ_DISABLE        ; mapper IRQ disabled and acknowledged

        ; ---- first vblank wait (PPU warm-up, NESdev PPU_power_up_state) ----
        bit PPUSTATUS
:       bit PPUSTATUS
        bpl :-

        ; ---- clear internal RAM, excluding the stack page ----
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

        ; ---- second vblank wait ----
:       bit PPUSTATUS
        bpl :-

        ; ---- MMC3: PRG mode 0, CHR mode 0, R6 = bank 0, R7 = bank 1 ----
        ; PRG mode 0 puts R6 at $8000 and the second-to-last bank at $C000,
        ; which is the engine's layout.
        lda #MMC3_SEL_PRG_A         ; register 6, PRG mode 0, CHR mode 0
        sta MMC3_BANK_SELECT
        lda #0
        sta MMC3_BANK_DATA
        lda #MMC3_SEL_PRG_B         ; register 7
        sta MMC3_BANK_SELECT
        lda #1
        sta MMC3_BANK_DATA
        lda #0
        sta MMC3_MIRROR             ; vertical mirroring; nothing renders anyway
        lda #$40
        sta MMC3_PRG_RAM            ; PRG-RAM disabled and write protected

        jsr bench_audio_init

        ; ---- arm the NMI ----
        ; Arm at the START of a vertical blank, the way the engine's own
        ; `frame_begin` does, so the first NMI arrives at the NEXT vblank and
        ; not immediately. Setting PPUCTRL while the vblank flag was still set
        ; fired an NMI at once, so TWO updates completed inside the first
        ; emulated frame and score frame 0 was unobservable -- which broke
        ; every oracle's frame alignment, measured.
        bit PPUSTATUS               ; clear any stale vblank latch
:       bit PPUSTATUS
        bpl :-                      ; wait for vblank to begin
        lda #0
        sta nmi_count
        lda #PPUCTRL_NMI
        sta PPUCTRL

;       ---- discard the first NMI ----
        ; Measured: without this, TWO updates completed inside the first
        ; emulated frame after arming, so score frame 0 was never observable at
        ; a frame boundary and every oracle's alignment was one frame out.
        ; Burning one NMI makes the stream exactly one update per frame from
        ; score frame 0 onwards, which is what an oracle needs and costs one
        ; frame of silence at boot.
        lda nmi_count
:       cmp nmi_count
        beq :-

main_loop:
        ; Block until the NMI has run, then WAIT PAST VERTICAL BLANK before
        ; doing the audio update.
        ;
        ; Two earlier attempts were wrong and the second looked right.
        ;
        ; Running the update immediately after the NMI straddles the frame
        ; boundary: vertical blank begins at scanline 241, about 92% of the way
        ; through a frame, leaving roughly 2,300 CPU cycles before the frame
        ; rolls over -- and an audio update costs 1,300 to 3,000. So the update
        ; finished inside frame N on a cheap frame and inside frame N+1 on a
        ; dear one, the per-frame counter advanced by two in some emulated
        ; frames and by none in others, and an oracle sampling at frame
        ; boundaries read an envelope one frame late for exactly the dear
        ; frames. Measured on the demonstration composition: the counter
        ; stalled then double-stepped at frames 484, 836 and 1028 -- the three
        ; dearest frames in the piece, being the loop seam, the slide and a
        ; four-attack bar.
        ;
        ; Polling $2002 for the END of vertical blank CANNOT WORK: reading
        ; $2002 clears the vblank flag, so the second read returns zero whether
        ; or not vertical blank is over, and the wait loop falls straight
        ; through. That version assembled, ran, and changed nothing.
        ;
        ; A calibrated delay is therefore the only option the hardware offers a
        ; polling loop, and it is adequate here because it costs the HARNESS
        ; time and never the measured routine. 2 * 256 iterations of a 5-cycle
        ; loop is about 2,560 cycles against vertical blank's 2,273.
        lda nmi_count
:       cmp nmi_count
        beq :-

        ldy #2
delay_outer:
        ldx #0
delay_inner:
        dex
        bne delay_inner
        dey
        bne delay_outer

        jsr bench_audio_update

        inc bench_frames
        bne :+
        inc bench_frames+1
:       jmp main_loop
.endproc

; -----------------------------------------------------------------------------
; nmi_handler -- deliberately trivial.
;
; It does the absolute minimum so that the harness contributes a constant and
; near-zero amount to every candidate's frame. The engine's real handler does
; OAM DMA and drains the VRAM queue; that cost is in the engine's own ledger
; and is not re-measured here.
; -----------------------------------------------------------------------------
.proc nmi_handler
        pha
        inc nmi_count
        pla
        rti
.endproc

; -----------------------------------------------------------------------------
; irq_handler -- defensive only. No interrupt source other than the PPU NMI is
; enabled, matching the engine's invariant 7.
; -----------------------------------------------------------------------------
.proc irq_handler
        pha
        lda #0
        sta MMC3_IRQ_DISABLE
        lda APU_STATUS              ; reading $4015 clears the frame IRQ flag
        pla
        rti
.endproc

.segment "VECTORS"
        .addr nmi_handler
        .addr reset
        .addr irq_handler
