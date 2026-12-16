; -----------------------------------------------------------------------------
; nmtc.s -- "NMT-C", a deliberately MINIMAL original 6502 playback engine.
;
; WHAT THIS IS AND IS NOT
;
; This is HMP-0 Candidate C, and its purpose is to establish a FLOOR, not to be
; a product. It implements the smallest feature set that can still play the
; benchmark material: four channels, note sequencing with run-length durations,
; per-instrument volume and arpeggio envelopes, a fixed duty per instrument,
; reusable patterns through a one-deep call, and a loop point.
;
; It deliberately does NOT implement vibrato, pitch envelopes, slides, note
; release, a channel volume track, duty envelopes, sound effects, DPCM, PAL, or
; tempo changes. So its measurements MUST NOT be compared against the
; FamiStudio engine's full-feature configuration -- only against the minimal
; one, and even then it does less. What the comparison answers is a bounded
; question: *how much could a custom engine possibly save?* If the floor is
; close to an established engine's figure, a custom engine has nothing to win,
; and HMP-0 §7's instruction not to recommend one merely because it is possible
; applies directly.
;
; DESIGN RULES, chosen to suit the NES JRPG Engine's constraints:
;   * The sequencer runs on the MAIN THREAD. The engine's vertical blank has a
;     measured 109-cycle margin before the animated-water bank write leaves it,
;     and no NES sequencer fits in 109 cycles.
;   * No data is read through a PRG window by the engine itself; the caller
;     owns window mapping entirely.
;   * No mapper register is touched, which is what the engine's invariant 3 and
;     its far-call convention both require.
;   * Parallel per-channel arrays, so a new per-channel byte costs four bytes
;     and not sixteen.
;   * Instrument fields are RESOLVED ON CHANGE, not per frame. Twenty bytes of
;     RAM buy the removal of a two-level indirection from the inner loop. The
;     trade is recorded rather than hidden: on this engine RAM is scarcer than
;     cycles everywhere except the audio update, and a measurement of a
;     sequencer that re-walks its instrument table every frame would not be a
;     floor.
;
; Register values are decoded in comments. References:
; https://www.nesdev.org/wiki/APU_Pulse, https://www.nesdev.org/wiki/APU_Triangle,
; https://www.nesdev.org/wiki/APU_Noise (read 2026-12-16).
; -----------------------------------------------------------------------------

.include "bench.inc"

NMTC_CHANNELS   = 4             ; pulse 1, pulse 2, triangle, noise
CH_PULSE1       = 0
CH_PULSE2       = 1
CH_TRIANGLE     = 2
CH_NOISE        = 3

NMTC_INST_SIZE  = 6             ; vol env word, arp env word, duty, reserved

; ---- stream opcodes --------------------------------------------------------
; $00        rest: stop the sounding note, then wait one note length
; $01..$5F   note: pitch-table index 1..95, then wait one note length
; $60..$7F   set the note length to (value - $5F) frames, 1..32
; $80..$9F   set the instrument to (value - $80), 0..31
; $A0 lo hi  call a shared pattern; one level deep
; $A1        return from a pattern
; $A2 lo hi  loop: jump to an absolute address
; $A3        end: halt this channel for good
; $A4 nn     set the note length to nn frames, 1..255
OP_CALL         = $A0
OP_RETURN       = $A1
OP_LOOP         = $A2
OP_END          = $A3
OP_LONG_LENGTH  = $A4

; ---- envelope encoding -----------------------------------------------------
; $00..$7F   an output value
; $80+n      jump to index n and continue reading
; $FF        hold the last value for ever
ENV_HOLD        = $FF

.segment "AUDIOZP": zeropage
; Zero page holds only what the inner loops dereference. It is the scarce kind
; of RAM and the host engine's streamer has already taken what it needs.
nmtc_ptr:       .res 2
nmtc_env:       .res 2

.segment "AUDIORAM"
nmtc_ptr_lo:    .res NMTC_CHANNELS
nmtc_ptr_hi:    .res NMTC_CHANNELS
nmtc_ret_lo:    .res NMTC_CHANNELS
nmtc_ret_hi:    .res NMTC_CHANNELS
nmtc_wait:      .res NMTC_CHANNELS      ; frames until the next stream event
nmtc_length:    .res NMTC_CHANNELS      ; current note length in frames
nmtc_note:      .res NMTC_CHANNELS      ; sounding pitch index, 0 = silent
nmtc_vol_lo:    .res NMTC_CHANNELS      ; resolved volume envelope address
nmtc_vol_hi:    .res NMTC_CHANNELS
nmtc_arp_lo:    .res NMTC_CHANNELS      ; resolved arpeggio envelope address
nmtc_arp_hi:    .res NMTC_CHANNELS
nmtc_duty:      .res NMTC_CHANNELS      ; resolved duty bits, already shifted
nmtc_vol_pos:   .res NMTC_CHANNELS      ; volume envelope cursor
nmtc_arp_pos:   .res NMTC_CHANNELS      ; arpeggio envelope cursor
nmtc_vol_out:   .res NMTC_CHANNELS      ; volume this frame, 0..15
nmtc_arp_out:   .res NMTC_CHANNELS      ; arpeggio offset this frame
nmtc_active:    .res NMTC_CHANNELS      ; 0 = channel halted
nmtc_prev_hi:   .res NMTC_CHANNELS      ; last period high byte written
nmtc_inst_lo:   .res 1                  ; instrument table address
nmtc_inst_hi:   .res 1
nmtc_tmp:       .res 1
nmtc_ytmp:      .res 1      ; the stream cursor, parked across a call
nmtc_chan:      .res 1
nmtc_enable:    .res 1                  ; shadow of $4015; it reads as status

.segment "AUDIOCODE"

.export nmtc_init, nmtc_update

; -----------------------------------------------------------------------------
; nmtc_init -- X/Y = low/high byte of the song header.
;
; Song header layout, generated by nmt/emit_nmtc.py:
;   .word instruments
;   .word channel0 .. channel3
; -----------------------------------------------------------------------------
.proc nmtc_init
        stx nmtc_ptr+0
        sty nmtc_ptr+1

        lda #0
        sta nmtc_enable
        sta APU_STATUS              ; every channel off while we set up
        lda #$40
        sta APU_FRAMECTR            ; $4017 = $40: 4-step, frame IRQ inhibited
        lda #0
        sta APU_DMC_FREQ            ; DMC IRQ off; this engine never uses DMC
        lda #$08                    ; sweep disabled: period 0, shift 0
        sta APU_PULSE1_SWEEP
        sta APU_PULSE2_SWEEP

        ldy #0
        lda (nmtc_ptr), y
        sta nmtc_inst_lo
        iny
        lda (nmtc_ptr), y
        sta nmtc_inst_hi

        ldx #NMTC_CHANNELS - 1
clear:
        lda #0
        sta nmtc_note, x
        sta nmtc_vol_pos, x
        sta nmtc_arp_pos, x
        sta nmtc_vol_out, x
        sta nmtc_arp_out, x
        sta nmtc_ret_lo, x
        sta nmtc_ret_hi, x
        sta nmtc_duty, x
        lda #$FF
        sta nmtc_prev_hi, x         ; force the first period-high write
        lda #1
        sta nmtc_wait, x            ; fire on the first update
        lda #6
        sta nmtc_length, x
        lda #1
        sta nmtc_active, x
        dex
        bpl clear

        ; Channel stream pointers follow the instrument-table pointer.
        ldy #2
        ldx #0
load_ptrs:
        lda (nmtc_ptr), y
        sta nmtc_ptr_lo, x
        iny
        lda (nmtc_ptr), y
        sta nmtc_ptr_hi, x
        iny
        inx
        cpx #NMTC_CHANNELS
        bne load_ptrs

        ; Instrument 0 is resolved for every channel so that a stream which
        ; plays a note before selecting an instrument has defined envelopes
        ; rather than a null pointer.
        ldx #NMTC_CHANNELS - 1
resolve0:
        lda #0
        jsr nmtc_resolve_instrument
        dex
        bpl resolve0

        lda #APU_EN_PULSE1 | APU_EN_PULSE2 | APU_EN_TRI | APU_EN_NOISE
        sta nmtc_enable
        sta APU_STATUS
        rts
.endproc

; -----------------------------------------------------------------------------
; nmtc_resolve_instrument -- A = instrument index, X = channel.
;
; Copies the instrument's envelope addresses and duty into the channel's own
; RAM, so the per-frame path never walks the instrument table. X is preserved;
; A and Y are not.
; -----------------------------------------------------------------------------
.proc nmtc_resolve_instrument
        ; offset = index * 6, built as (index*2) + (index*4) to avoid a
        ; multiply routine for a value the compiler already bounds to 0..31.
        sta nmtc_tmp
        asl a                       ; index * 2
        asl a                       ; index * 4
        clc
        adc nmtc_tmp
        adc nmtc_tmp                ; + index + index  ->  index * 6
        tay

        lda nmtc_inst_lo
        sta nmtc_env+0
        lda nmtc_inst_hi
        sta nmtc_env+1

        lda (nmtc_env), y
        sta nmtc_vol_lo, x
        iny
        lda (nmtc_env), y
        sta nmtc_vol_hi, x
        iny
        lda (nmtc_env), y
        sta nmtc_arp_lo, x
        iny
        lda (nmtc_env), y
        sta nmtc_arp_hi, x
        iny
        lda (nmtc_env), y           ; duty 0..3
        asl a
        asl a
        asl a
        asl a
        asl a
        asl a                       ; into bits 7-6 of $4000 / $4004
        sta nmtc_duty, x
        rts
.endproc

; -----------------------------------------------------------------------------
; nmtc_update -- advance every channel by one frame and write the APU.
;
; Called once per frame from the MAIN THREAD, not from the NMI.
; -----------------------------------------------------------------------------
.proc nmtc_update
        lda #0
        sta nmtc_chan

chan_loop:
        ldx nmtc_chan
        lda nmtc_active, x
        beq next_chan

        dec nmtc_wait, x
        bne envelopes
        jsr advance_stream
        ldx nmtc_chan
        lda nmtc_active, x
        beq next_chan

envelopes:
        jsr step_volume
        ldx nmtc_chan
        jsr step_arpeggio
        ldx nmtc_chan
        jsr write_channel

next_chan:
        inc nmtc_chan
        lda nmtc_chan
        cmp #NMTC_CHANNELS
        bne chan_loop
        rts
.endproc

; -----------------------------------------------------------------------------
; advance_stream -- read opcodes for channel X until one of them consumes time.
;
; X is the channel index on entry and is NOT preserved; every caller reloads it
; from nmtc_chan. Deliberate: CLAUDE.md's rule about not carrying a loop
; counter in X across a `jsr` is the same hazard, and the host engine has
; already paid for ignoring it once.
;
; Every dispatch arm has a NAMED label. An anonymous-label chain with one more
; `bne :+` than `:` targets assembles cleanly and branches into the next
; routine; that defect cost the host project a whole scheduler prototype.
; -----------------------------------------------------------------------------
.proc advance_stream
        lda nmtc_ptr_lo, x
        sta nmtc_ptr+0
        lda nmtc_ptr_hi, x
        sta nmtc_ptr+1
        ldy #0

read:
        lda (nmtc_ptr), y
        iny
        cmp #$60
        bcc note_or_rest
        cmp #$80
        bcc set_length
        cmp #$A0
        bcc set_instrument
        ; Each arm is `bne <named skip>` + `jmp <named arm>` rather than a
        ; bare `beq`. A relative branch reaches 127 bytes and these arms are
        ; further away than that, and the failure mode of getting it wrong is
        ; an assembler range error at one revision and a silent fall-through
        ; into the next routine at the next. Named labels throughout, for the
        ; reason the host engine's CLAUDE.md gives: an anonymous-label chain
        ; with one more `bne :+` than `:` targets assembles cleanly and jumps
        ; into another routine.
        cmp #OP_CALL
        bne not_call
        jmp do_call
not_call:
        cmp #OP_RETURN
        bne not_return
        jmp do_return
not_return:
        cmp #OP_LOOP
        bne not_loop
        jmp do_loop
not_loop:
        cmp #OP_LONG_LENGTH
        bne not_long_length
        jmp do_long_length
not_long_length:
        ; OP_END and anything unrecognised. An unknown opcode is a compiler
        ; defect, not a runtime condition: halt the channel rather than run on
        ; through data, because a silent channel is diagnosable and a wild
        ; pointer is not.
        jmp do_end

set_length:
        sec
        sbc #$5F
        ldx nmtc_chan
        sta nmtc_length, x
        jmp read

do_long_length:
        lda (nmtc_ptr), y
        iny
        ldx nmtc_chan
        sta nmtc_length, x
        jmp read

set_instrument:
        and #$1F
        ldx nmtc_chan
        ; `nmtc_resolve_instrument` walks the instrument table with Y, and Y
        ; IS THE STREAM CURSOR here. Measured, before this save: pulse 1 and
        ; the triangle each latched one pitch and held it for ever, because
        ; after the call `read` resumed at the instrument table's own offset
        ; instead of the next opcode. The routine's header says Y is not
        ; preserved; that is only useful if the caller reads it.
        sty nmtc_ytmp
        jsr nmtc_resolve_instrument
        ldy nmtc_ytmp
        ; A new instrument restarts its envelopes, so an instrument change
        ; between two notes of the same pitch is audible. Nothing invalidates
        ; these cursors anywhere else, which is what makes that safe.
        lda #0
        sta nmtc_vol_pos, x
        sta nmtc_arp_pos, x
        jmp read

note_or_rest:
        ldx nmtc_chan
        sta nmtc_note, x
        beq store_wait              ; a rest leaves the envelopes alone
        lda #0
        sta nmtc_vol_pos, x
        sta nmtc_arp_pos, x

store_wait:
        lda nmtc_length, x
        sta nmtc_wait, x
        jmp save_ptr

do_call:
        ; Remember the address AFTER the three-byte call, then jump.
        clc
        tya
        adc #2
        adc nmtc_ptr+0
        ldx nmtc_chan
        sta nmtc_ret_lo, x
        lda nmtc_ptr+1
        adc #0
        sta nmtc_ret_hi, x
        lda (nmtc_ptr), y
        sta nmtc_tmp
        iny
        lda (nmtc_ptr), y
        sta nmtc_ptr+1
        lda nmtc_tmp
        sta nmtc_ptr+0
        ldy #0
        jmp read

do_return:
        ldx nmtc_chan
        lda nmtc_ret_lo, x
        sta nmtc_ptr+0
        lda nmtc_ret_hi, x
        sta nmtc_ptr+1
        ldy #0
        jmp read

do_loop:
        lda (nmtc_ptr), y
        sta nmtc_tmp
        iny
        lda (nmtc_ptr), y
        sta nmtc_ptr+1
        lda nmtc_tmp
        sta nmtc_ptr+0
        ldy #0
        jmp read

do_end:
        ldx nmtc_chan
        lda #0
        sta nmtc_active, x
        sta nmtc_note, x
        lda #1
        sta nmtc_wait, x
        jsr write_channel           ; silence the channel on the way out
        rts

save_ptr:
        ; Fold Y back into the stored pointer so the next frame resumes where
        ; this one stopped.
        clc
        tya
        adc nmtc_ptr+0
        ldx nmtc_chan
        sta nmtc_ptr_lo, x
        lda nmtc_ptr+1
        adc #0
        sta nmtc_ptr_hi, x
        rts
.endproc

; -----------------------------------------------------------------------------
; step_volume / step_arpeggio -- advance one envelope by one frame.
;
; Two near-identical routines rather than one parameterised routine: the shared
; version needs the output array and the cursor array selected at run time,
; which on the 6502 means self-modifying code or an indirect store, and both
; cost more than the fourteen bytes the duplication saves.
; -----------------------------------------------------------------------------
.proc step_volume
        lda nmtc_vol_lo, x
        sta nmtc_env+0
        lda nmtc_vol_hi, x
        sta nmtc_env+1
        ldy nmtc_vol_pos, x
read:
        ; The discriminator is BIT 7 OF THE BYTE, tested before anything else.
        ; Testing it with `cmp #$FF` then `bpl` is wrong and looks right: the
        ; branch reads the N flag of A-$FF, which is set for A = $7F as well as
        ; for every jump byte, so a legitimate value of 127 would be taken as a
        ; jump to index 127.
        lda (nmtc_env), y
        bpl value                   ; $00..$7F is an output value
        cmp #ENV_HOLD
        beq hold
        ; $80+n: jump to index n. One jump per frame is enough -- following
        ; jumps repeatedly could be made to spin for ever by bad data, and the
        ; compiler never emits a chain.
        and #$7F
        tay
        lda (nmtc_env), y
value:
        sta nmtc_vol_out, x
        iny
        tya
        sta nmtc_vol_pos, x
        rts
hold:
        rts
.endproc

.proc step_arpeggio
        lda nmtc_arp_lo, x
        sta nmtc_env+0
        lda nmtc_arp_hi, x
        sta nmtc_env+1
        ldy nmtc_arp_pos, x
read:
        ; The discriminator is BIT 7 OF THE BYTE, tested before anything else.
        ; Testing it with `cmp #$FF` then `bpl` is wrong and looks right: the
        ; branch reads the N flag of A-$FF, which is set for A = $7F as well as
        ; for every jump byte, so a legitimate value of 127 would be taken as a
        ; jump to index 127.
        lda (nmtc_env), y
        bpl value                   ; $00..$7F is an output value
        cmp #ENV_HOLD
        beq hold
        ; $80+n: jump to index n. One jump per frame is enough -- following
        ; jumps repeatedly could be made to spin for ever by bad data, and the
        ; compiler never emits a chain.
        and #$7F
        tay
        lda (nmtc_env), y
value:
        sta nmtc_arp_out, x
        iny
        tya
        sta nmtc_arp_pos, x
        rts
hold:
        rts
.endproc

; -----------------------------------------------------------------------------
; write_channel -- emit channel X's APU registers for this frame.
; -----------------------------------------------------------------------------
.proc write_channel
        lda nmtc_note, x
        bne sounding

        ; Silent: hold the channel at volume 0 rather than disabling it in
        ; $4015, so the length counter never reloads and no click is produced.
        cpx #CH_TRIANGLE
        beq mute_tri
        cpx #CH_NOISE
        beq mute_noise
        cpx #CH_PULSE2
        beq mute_pulse2
        lda #$30                    ; duty 0, length halt, constant volume 0
        sta APU_PULSE1_CTRL
        rts
mute_pulse2:
        lda #$30
        sta APU_PULSE2_CTRL
        rts
mute_tri:
        lda #$00                    ; linear counter 0: the triangle stops
        sta APU_TRI_CTRL
        rts
mute_noise:
        lda #$30
        sta APU_NOISE_CTRL
        rts

sounding:
        clc
        adc nmtc_arp_out, x         ; apply the arpeggio offset
        sta nmtc_tmp

        cpx #CH_NOISE
        beq do_noise
        cpx #CH_TRIANGLE
        beq do_triangle
        jmp do_pulse

do_noise:
        ; The noise period register takes four bits and a LOWER value is a
        ; HIGHER pitch, so the stream's pitch byte is used directly, masked.
        lda nmtc_vol_out, x
        ora #$30                    ; length halt, constant volume
        sta APU_NOISE_CTRL
        lda nmtc_tmp
        and #$0F
        sta APU_NOISE_PERIOD
        rts

do_triangle:
        ; The triangle has no volume control, only on or off, so a zero volume
        ; from the envelope means "stop the linear counter".
        lda nmtc_vol_out, x
        bne tri_on
        lda #$00
        sta APU_TRI_CTRL
        rts
tri_on:
        lda #$80                    ; control set: the linear counter holds
        sta APU_TRI_CTRL
        ; The triangle's divisor is 32, not 16, so one table serves both at a
        ; one-octave offset. The COMPILER has already shifted the triangle's
        ; pitch indices up by twelve, so there is no runtime adjustment here --
        ; and a test asserts the emitted period against the intended frequency,
        ; because an octave error sounds entirely plausible.
        ldy nmtc_tmp
        lda nmtc_period_lo, y
        sta APU_TRI_LO
        lda nmtc_period_hi, y
        sta APU_TRI_HI
        rts

do_pulse:
        lda nmtc_vol_out, x
        ora nmtc_duty, x
        ora #$30                    ; length halt, constant volume
        cpx #CH_PULSE2
        beq pulse2_ctrl
        sta APU_PULSE1_CTRL
        ldy nmtc_tmp
        lda nmtc_period_lo, y
        sta APU_PULSE1_LO
        lda nmtc_period_hi, y
        ; Writing the period high byte resets the pulse phase, which is audible
        ; as a click on a sustained note, so it is written only when it
        ; changes. FamiStudio keeps `famistudio_pulse1_prev` for the same
        ; reason; this is not a novel optimisation and is not claimed as one.
        cmp nmtc_prev_hi, x
        beq p1_done
        sta nmtc_prev_hi, x
        sta APU_PULSE1_HI
p1_done:
        rts

pulse2_ctrl:
        sta APU_PULSE2_CTRL
        ldy nmtc_tmp
        lda nmtc_period_lo, y
        sta APU_PULSE2_LO
        lda nmtc_period_hi, y
        cmp nmtc_prev_hi, x
        beq p2_done
        sta nmtc_prev_hi, x
        sta APU_PULSE2_HI
p2_done:
        rts
.endproc

.include "nmtc_tables.inc"
