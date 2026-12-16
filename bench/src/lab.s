; -----------------------------------------------------------------------------
; lab.s -- the standalone NES audio laboratory.
;
; HMP-2 sections 7 and 9 ask for an interactive ROM so that the Executive can
; audition the instrument library and the sound effect library on real hardware
; or in an emulator, without a build of the game and without reading any source.
;
; THIS IS NOT A MODIFICATION OF THE NES JRPG ENGINE. It is a standalone
; cartridge that links the same vendored playback runtime against the toolkit's
; own compiled data. The engine repository is untouched (HMP-2 section 22).
;
; WHAT IT CONTAINS
;   bank 0  PULSE      11 instrument auditions
;   bank 1  TRIANGLE    5 instrument auditions
;   bank 2  NOISE       7 instrument auditions
;   bank 3  MUSIC       5 demonstration arrangements
;   bank 4  EFFECTS    22 sound effects, auditionable over a music bed
;
; CONTROLS
;   Left / Right   select a bank
;   Up / Down      select an item within the bank
;   A              play the selected item
;   B              stop
;   SELECT         toggle the music bed (EFFECTS bank: play effects over music)
;   START          replay the current item from its beginning
;
; DESIGN NOTES, each of which is a constraint rather than a preference:
;
;   * **The audio update never runs in the NMI.** HMP-2 section 4 forbids music
;     processing in the NMI, and the whole CPU qualification is built on the
;     update being one call per frame from the main loop. The NMI here does
;     nothing but set a flag and push at most one row of text to VRAM.
;
;   * **All data is permanently mapped.** The music collections and the effect
;     data total about 4.4 KiB and the display text about 3 KiB, so they fit in
;     window A and window B respectively with no bank switching at all. A
;     laboratory that switched banks around the engine would be measuring its
;     own bank switching.
;
;   * **Text is pre-rendered by the build.** Every line the ROM can display is
;     generated as a padded 32-byte row of tile indices by `tools/make_lab.py`,
;     so the ROM contains no number formatting and no string code: showing a
;     line is a 32-byte copy. That is also why the row data is in its own bank.
;
;   * **One row of VRAM per frame.** Vertical blank is about 2,273 cycles and
;     $2007 writes are not free; pushing five rows in one blank would overrun it
;     and corrupt the nametable. A dirty-row bitmask is drained one row per
;     frame, so a full refresh takes five frames and is not perceptible.
;
; Register references: https://www.nesdev.org/wiki/PPU_registers,
; https://www.nesdev.org/wiki/Standard_controller,
; https://www.nesdev.org/wiki/MMC3 (read 2026-12-16).
; -----------------------------------------------------------------------------

.include "bench.inc"

.import famistudio_init, famistudio_music_play, famistudio_music_stop
.import famistudio_update
.import famistudio_sfx_init, famistudio_sfx_play

.import lab_bank_items, lab_bank_first, lab_bank_row_lo, lab_bank_row_hi
.import lab_bank_data_lo, lab_bank_data_hi
.import lab_item_name_lo, lab_item_name_hi
.import lab_item_info_lo, lab_item_info_hi
.import lab_status_rows, lab_static_rows, lab_static_text
.import lab_sfx_data
.importzp LAB_BANK_COUNT, LAB_SFX_BANK, LAB_BED_BANK, LAB_BED_SONG
.importzp LAB_STATIC_ROW_COUNT

; Sound effect stream offsets. `famistudio_sfx_play` takes a BYTE OFFSET into
; the stream array in X, not a stream index: the streams are
; FAMISTUDIO_SFX_STRUCT_SIZE = 15 bytes apart, so stream 1 is offset 15. The
; constants are defined inside the vendored engine, which this file does not
; include, so they are restated here with their derivation rather than
; hard-coded as bare numbers.
LAB_SFX_STRUCT_SIZE = 15
FAMISTUDIO_SFX_CH0  = LAB_SFX_STRUCT_SIZE * 0
FAMISTUDIO_SFX_CH1  = LAB_SFX_STRUCT_SIZE * 1

; Controller bits, per the standard controller's shift order.
PAD_A      = $80
PAD_B      = $40
PAD_SELECT = $20
PAD_START  = $10
PAD_UP     = $08
PAD_DOWN   = $04
PAD_LEFT   = $02
PAD_RIGHT  = $01

; The five dynamic rows and the nametable row each occupies.
ROW_BANK   = 0
ROW_ITEM   = 1
ROW_INFO   = 2
ROW_STATUS = 3
ROW_COUNT  = 4

.segment "ZEROPAGE"
nmi_ready:      .res 1          ; set by the NMI, cleared by the main loop
lab_bank:       .res 1
lab_item:       .res 1
lab_bed:        .res 1          ; 0 = off, 1 = on
lab_playing:    .res 1          ; 0 = stopped, 1 = a song is playing
lab_dirty:      .res 1          ; bitmask of rows needing upload
pad:            .res 1
pad_prev:       .res 1
pad_new:        .res 1
src_ptr:        .res 2
tmp:            .res 1

.segment "BSS"
; Exported so an oracle can align a score frame with an emulated frame exactly,
; the same way the benchmark harness does.
.export bench_frames
bench_frames:   .res 2
row_buffer:     .res 32 * ROW_COUNT

.segment "CODE"

; -----------------------------------------------------------------------------
; reset
; -----------------------------------------------------------------------------
.proc reset
        sei
        cld
        ldx #$FF
        txs
        inx                         ; X = 0
        stx PPUCTRL                 ; NMI off while booting
        stx PPUMASK                 ; rendering off

        ldx #$40
        stx APU_FRAMECTR            ; $4017 = $40: frame IRQ inhibited
        ldx #0
        stx APU_DMC_FREQ            ; $4010 = 0: DMC IRQ disabled
        stx APU_STATUS              ; $4015 = 0: channels silenced
        stx MMC3_IRQ_DISABLE        ; mapper IRQ disabled and acknowledged

        bit PPUSTATUS
:       bit PPUSTATUS               ; first vblank wait
        bpl :-

        lda #0                      ; clear RAM except the stack page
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

:       bit PPUSTATUS               ; second vblank wait
        bpl :-

        ; ---- MMC3: window A = bank 0 (music and effect data),
        ;            window B = bank 1 (display rows). Set once, never changed.
        lda #MMC3_SEL_PRG_A
        sta MMC3_BANK_SELECT
        lda #0
        sta MMC3_BANK_DATA
        lda #MMC3_SEL_PRG_B
        sta MMC3_BANK_SELECT
        lda #1
        sta MMC3_BANK_DATA
        lda #0
        sta MMC3_MIRROR             ; vertical mirroring
        lda #$40
        sta MMC3_PRG_RAM            ; PRG-RAM disabled and write protected

        jsr ppu_init

        ; ---- audio ----
        ldx #<lab_sfx_data
        ldy #>lab_sfx_data
        jsr famistudio_sfx_init
        lda #0
        sta lab_bank
        sta lab_item
        sta lab_bed
        jsr load_bank               ; calls famistudio_init for bank 0

        jsr draw_static
        jsr refresh_all

        ; ---- arm the NMI at the START of a vblank, so the first one arrives
        ;      at the NEXT vblank rather than immediately.
        bit PPUSTATUS
:       bit PPUSTATUS
        bpl :-
        lda #0
        sta nmi_ready
        lda #PPUCTRL_NMI
        sta PPUCTRL

main_loop:
        lda nmi_ready
        beq main_loop
        lda #0
        sta nmi_ready

        jsr read_pad
        jsr handle_input

        ; ONE audio update per frame, from the main loop and never from the
        ; NMI. The NMI has already returned by this point, so the update has
        ; the whole visible frame ahead of it.
        jsr famistudio_update

        inc bench_frames
        bne :+
        inc bench_frames+1
:       jmp main_loop
.endproc

; -----------------------------------------------------------------------------
; ppu_init -- palette, nametable clear, scroll.
; -----------------------------------------------------------------------------
.proc ppu_init
        ; Palette: a dark background with one bright text colour. Only entries
        ; 0 and 1 of the first background palette are ever used, because the
        ; font has a single bit plane.
        lda PPUSTATUS
        lda #$3F
        sta PPUADDR
        lda #$00
        sta PPUADDR
        ldx #0
:       lda palette, x
        sta PPUDATA
        inx
        cpx #32
        bne :-

        ; Clear both nametables' worth of tiles and attributes.
        lda PPUSTATUS
        lda #$20
        sta PPUADDR
        lda #$00
        sta PPUADDR
        ldx #0
        ldy #0
        lda #' ' - 32               ; the blank tile
:       sta PPUDATA
        iny
        bne :-
        inx
        cpx #4                      ; 4 * 256 = 1024 bytes: tiles + attributes
        bne :-

        ; Attributes: palette 0 everywhere. The loop above has already written
        ; the blank TILE index into the attribute bytes, which would select a
        ; palette at random, so they are rewritten explicitly.
        lda PPUSTATUS
        lda #$23
        sta PPUADDR
        lda #$C0
        sta PPUADDR
        lda #0
        ldx #64
:       sta PPUDATA
        dex
        bne :-
        rts

palette:
        ; Background: near-black, white, mid grey, dark grey -- repeated for
        ; all four background palettes so an attribute mistake cannot make text
        ; invisible.
        .byte $0F, $30, $10, $00
        .byte $0F, $30, $10, $00
        .byte $0F, $30, $10, $00
        .byte $0F, $30, $10, $00
        ; Sprites: unused, no sprite is ever drawn.
        .byte $0F, $30, $10, $00
        .byte $0F, $30, $10, $00
        .byte $0F, $30, $10, $00
        .byte $0F, $30, $10, $00
.endproc

; -----------------------------------------------------------------------------
; draw_static -- the title and the control legend, written once with rendering
;                still off so there is no vblank budget to respect.
; -----------------------------------------------------------------------------
.proc draw_static
        ldx #0                      ; X = static row index
next_row:
        txa
        asl
        tay                         ; Y = X * 2, the row descriptor offset
        lda lab_static_rows, y      ; nametable address high
        sta tmp
        iny
        lda lab_static_rows, y      ; nametable address low
        sta src_ptr                 ; borrow src_ptr for the address low byte
        lda PPUSTATUS
        lda tmp
        sta PPUADDR
        lda src_ptr
        sta PPUADDR
        ; The row text follows the table of descriptors, 32 bytes per row.
        txa
        asl
        asl
        asl
        asl
        asl                         ; X * 32
        clc
        adc #<lab_static_text
        sta src_ptr
        lda #0
        adc #>lab_static_text
        sta src_ptr+1
        ldy #0
:       lda (src_ptr), y
        sta PPUDATA
        iny
        cpy #32
        bne :-
        inx
        cpx #LAB_STATIC_ROW_COUNT
        bne next_row
        rts
.endproc

; -----------------------------------------------------------------------------
; refresh_all -- mark every dynamic row dirty and rebuild the row buffer.
; -----------------------------------------------------------------------------
.proc refresh_all
        jsr build_rows
        lda #$0F                    ; all four dynamic rows
        sta lab_dirty
        rts
.endproc

; -----------------------------------------------------------------------------
; build_rows -- copy the four current rows from ROM into the RAM row buffer.
;
; Each row is a pre-rendered, pre-padded 32 bytes of tile indices produced by
; tools/make_lab.py, so this is four 32-byte copies and no formatting.
; -----------------------------------------------------------------------------
.proc build_rows
        ; ---- row 0: the bank line, indexed by bank ----
        ldx lab_bank
        lda lab_bank_row_lo, x
        sta src_ptr
        lda lab_bank_row_hi, x
        sta src_ptr+1
        lda #ROW_BANK
        jsr copy_row

        ; ---- the global item index: lab_bank_first[bank] + lab_item ----
        ldx lab_bank
        lda lab_bank_first, x
        clc
        adc lab_item
        tax                         ; X = global item index

        ; ---- row 1: the item name ----
        lda lab_item_name_lo, x
        sta src_ptr
        lda lab_item_name_hi, x
        sta src_ptr+1
        stx tmp                     ; copy_row clobbers X
        lda #ROW_ITEM
        jsr copy_row

        ; ---- row 2: the item info ----
        ldx tmp
        lda lab_item_info_lo, x
        sta src_ptr
        lda lab_item_info_hi, x
        sta src_ptr+1
        lda #ROW_INFO
        jsr copy_row

        ; ---- row 3: the status line ----
        ; Four pre-rendered variants, selected by (bed << 1) | playing, so no
        ; text is assembled at runtime.
        lda lab_bed
        asl
        ora lab_playing
        asl                         ; * 2, two bytes per pointer
        tay
        lda lab_status_rows, y
        sta src_ptr
        iny
        lda lab_status_rows, y
        sta src_ptr+1
        lda #ROW_STATUS
        jsr copy_row
        rts
.endproc

; -----------------------------------------------------------------------------
; copy_row -- 32 bytes from (src_ptr) into row_buffer slot A.
; -----------------------------------------------------------------------------
.proc copy_row
        asl
        asl
        asl
        asl
        asl                         ; A = row * 32
        tax
        ldy #0
:       lda (src_ptr), y
        sta row_buffer, x
        inx
        iny
        cpy #32
        bne :-
        rts
.endproc

; -----------------------------------------------------------------------------
; read_pad -- the standard controller, read twice and accepted only when the
;             two reads agree.
;
; A single read can be corrupted by DMC DMA stealing a cycle during the serial
; shift. This ROM enables no DPCM at all, so the hazard cannot occur here, but
; the double read costs about eighty cycles once per frame and removes a class
; of fault that is extremely hard to recognise from its symptom.
; -----------------------------------------------------------------------------
.proc read_pad
        lda pad
        sta pad_prev
retry:
        jsr read_once
        sta tmp
        jsr read_once
        cmp tmp
        bne retry
        sta pad
        ; Newly pressed buttons only: the menu must not scroll while a
        ; direction is held.
        eor pad_prev
        and pad
        sta pad_new
        rts

read_once:
        lda #1
        sta JOYPAD1                 ; strobe high: latch the buttons
        lda #0
        sta JOYPAD1                 ; strobe low: begin shifting
        ldx #8
        lda #0
loop:
        pha
        lda JOYPAD1
        and #$03                    ; bit 0 is the controller; bit 1 is
                                    ; expansion-port data on some hardware
        cmp #$01                    ; carry set when a button is pressed
        pla
        rol                         ; shift the bit in, A ends up A,B,Sel,...
        dex
        bne loop
        rts
.endproc

; -----------------------------------------------------------------------------
; handle_input
; -----------------------------------------------------------------------------
.proc handle_input
        ; Nothing newly pressed is the common case, so it returns at once.
        ; Written as a short branch over an `rts` rather than as `beq done`:
        ; the end of this routine is 147 bytes away and a relative branch
        ; reaches 127.
        lda pad_new
        bne :+
        rts
:
        lda pad_new
        and #PAD_RIGHT
        beq no_right
        ldx lab_bank
        inx
        cpx #LAB_BANK_COUNT
        bcc :+
        ldx #0
:       stx lab_bank
        jsr bank_changed
no_right:
        lda pad_new
        and #PAD_LEFT
        beq no_left
        ldx lab_bank
        bne :+
        ldx #LAB_BANK_COUNT
:       dex
        stx lab_bank
        jsr bank_changed
no_left:
        lda pad_new
        and #PAD_DOWN
        beq no_down
        ldx lab_bank
        lda lab_item
        clc
        adc #1
        cmp lab_bank_items, x
        bcc :+
        lda #0
:       sta lab_item
        jsr build_rows
        lda #$0F
        sta lab_dirty
no_down:
        lda pad_new
        and #PAD_UP
        beq no_up
        ldx lab_bank
        lda lab_item
        bne :+
        lda lab_bank_items, x       ; wrap to the last item
:       sec
        sbc #1
        sta lab_item
        jsr build_rows
        lda #$0F
        sta lab_dirty
no_up:
        lda pad_new
        and #PAD_A
        beq no_a
        jsr play_current
no_a:
        lda pad_new
        and #PAD_START
        beq no_start
        jsr play_current
no_start:
        lda pad_new
        and #PAD_B
        beq no_b
        jsr famistudio_music_stop
        lda #0
        sta lab_playing
        jsr build_rows
        lda #$0F
        sta lab_dirty
no_b:
        lda pad_new
        and #PAD_SELECT
        beq no_select
        lda lab_bed
        eor #$01
        sta lab_bed
        jsr apply_bed
no_select:
        rts
.endproc

; -----------------------------------------------------------------------------
; bank_changed -- point the engine at the new bank's collection.
; -----------------------------------------------------------------------------
.proc bank_changed
        lda #0
        sta lab_item
        jsr load_bank
        jsr build_rows
        lda #$0F
        sta lab_dirty
        rts
.endproc

; -----------------------------------------------------------------------------
; load_bank -- famistudio_init against this bank's music collection.
;
; The engine holds exactly ONE song list, so selecting a bank re-initialises it.
; The EFFECTS bank has no collection of its own and borrows the MUSIC
; collection, which is what lets a sound effect be auditioned over a music bed.
; -----------------------------------------------------------------------------
.proc load_bank
        lda #0
        sta lab_playing
        ldx lab_bank
        cpx #LAB_SFX_BANK
        bne :+
        ldx #LAB_BED_BANK
:       lda #1                      ; 1 = NTSC; ignored in an NTSC-only build
        pha
        lda lab_bank_data_lo, x
        sta src_ptr
        lda lab_bank_data_hi, x
        sta src_ptr+1
        pla
        ldx src_ptr
        ldy src_ptr+1
        jsr famistudio_init
        jsr apply_bed
        rts
.endproc

; -----------------------------------------------------------------------------
; apply_bed -- start or stop the background music bed.
;
; The bed exists so that HMP-2 section 9's "sound effects playing over music"
; can be demonstrated on the ROM rather than only in a rendered file. It is only
; meaningful while the EFFECTS bank is selected, because every other bank's A
; button plays a song and would replace it.
; -----------------------------------------------------------------------------
.proc apply_bed
        lda lab_bank
        cmp #LAB_SFX_BANK
        bne not_sfx
        lda lab_bed
        beq stop_it
        lda #LAB_BED_SONG
        jsr famistudio_music_play
        lda #1
        sta lab_playing
        jmp redraw
stop_it:
        jsr famistudio_music_stop
        lda #0
        sta lab_playing
redraw:
        jsr build_rows
        lda #$0F
        sta lab_dirty
not_sfx:
        rts
.endproc

; -----------------------------------------------------------------------------
; play_current
; -----------------------------------------------------------------------------
.proc play_current
        lda lab_bank
        cmp #LAB_SFX_BANK
        beq play_effect
        lda lab_item
        jsr famistudio_music_play
        lda #1
        sta lab_playing
        jmp redraw
play_effect:
        ; Stream 0 always. The runtime mixes CH0 before CH1, so a tie in volume
        ; goes to the higher stream; using one stream keeps an audition from
        ; depending on arbitration the listener cannot see.
        ldx #FAMISTUDIO_SFX_CH0
        lda lab_item
        jsr famistudio_sfx_play
redraw:
        jsr build_rows
        lda #$0F
        sta lab_dirty
        rts
.endproc

; -----------------------------------------------------------------------------
; nmi_handler -- flag the frame and push AT MOST ONE row of text.
;
; Pushing all four rows would be 128 writes to $2007 plus the address setup,
; which does not fit in vertical blank's ~2,273 cycles once the rest of the
; handler is counted. One row per frame refreshes the display in four frames.
; -----------------------------------------------------------------------------
.proc nmi_handler
        pha
        txa
        pha
        tya
        pha

        lda lab_dirty
        beq no_upload

        ; Find the lowest set bit, which is the row to push this frame.
        ldx #0
        lda #$01
find:
        bit lab_dirty
        bne found
        asl
        inx
        cpx #ROW_COUNT
        bne find
        beq no_upload               ; (unreachable: lab_dirty was nonzero)
found:
        ; Clear that bit.
        eor #$FF
        and lab_dirty
        sta lab_dirty

        ; Nametable address for this row, from the descriptor table.
        txa
        asl
        tay
        lda PPUSTATUS
        lda lab_dynamic_rows, y
        sta PPUADDR
        iny
        lda lab_dynamic_rows, y
        sta PPUADDR

        ; Push the 32 bytes.
        txa
        asl
        asl
        asl
        asl
        asl                         ; X * 32
        tax
        ldy #32
:       lda row_buffer, x
        sta PPUDATA
        inx
        dey
        bne :-

no_upload:
        ; Scroll to the top left every frame: writing PPUADDR above leaves the
        ; PPU's internal address latch pointing into the nametable, and the
        ; renderer uses that same latch, so the picture would be offset without
        ; this. Measured as a visibly shifted screen before it was added.
        lda #0
        sta PPUSCROLL
        sta PPUSCROLL
        lda #PPUCTRL_NMI
        sta PPUCTRL
        lda #$0A                    ; background on, leftmost column shown
        sta PPUMASK

        inc nmi_ready
        pla
        tay
        pla
        tax
        pla
        rti

; Nametable addresses of the four dynamic rows, high byte first.
lab_dynamic_rows:
        .byte $20, $C0              ; row  6: bank          ($2000 + 6*32)
        .byte $21, $00              ; row  8: item name      ($2000 + 8*32)
        .byte $21, $40              ; row 10: item info      ($2000 + 10*32)
        .byte $21, $A0              ; row 13: status         ($2000 + 13*32)
.endproc

; -----------------------------------------------------------------------------
; irq_handler -- defensive only; no interrupt source other than the PPU NMI is
; enabled.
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
