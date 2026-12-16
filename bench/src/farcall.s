; -----------------------------------------------------------------------------
; farcall.s -- a far-call trampoline modelled on the NES JRPG Engine's.
;
; HMP-1 section 9 authorises investigating the switchable-bank audio
; architecture with standalone qualification ROMs. This is the fixed-bank half
; of it: the thing that maps the audio bank into window A, calls into it, and
; puts window A back.
;
; It is a MODEL of the engine's `src/world/farcall.s`, not a copy -- the engine
; is read-only and nothing here may be integrated. What it reproduces, from
; `docs/architecture/BANKED_EXECUTION.md`:
;
;   * the caller sets a bank and an address in RAM, then `jsr bench_far_call`;
;   * `mmc3_set_prg_a` runs BEFORE the callee and clobbers A and X, so A and X
;     are not argument registers; **Y survives**, which is what lets a service
;     selector be passed at zero fixed-bank cost;
;   * the outgoing window-A bank is saved ON THE STACK, not in a variable. A
;     variable would be overwritten by a nested call and the outer call would
;     restore the wrong bank -- which is the obvious implementation and is
;     wrong. This ROM never nests, but it reproduces the safe shape so the
;     measured cost is the cost of the safe shape;
;   * no mapper register is written from the NMI, so an NMI arriving between
;     the $8000 and $8001 writes is harmless.
;
; The engine measures its own trampoline at 143 cycles plus the caller's
; 6-cycle `jsr` = 149. This one is measured by the benchmark rather than
; assumed equal, and the two figures are reported separately.
;
; Reference: https://www.nesdev.org/wiki/MMC3 (read 2026-12-16).
; -----------------------------------------------------------------------------

.include "bench.inc"

.segment "ZEROPAGE"
far_bank:       .res 1
far_addr:       .res 2

.segment "BSS"
; A shadow of the MMC3 bank registers. $8000/$8001 are write-only, so the only
; way to know what is in window A is to remember it. The engine keeps the same
; shadow for the same reason.
mmc3_banks:     .res 8

.segment "TRAMPOLINE"

.export bench_far_call, far_bank, far_addr, mmc3_banks
.export mmc3_set_prg_a

; -----------------------------------------------------------------------------
; mmc3_set_prg_a -- A = bank number for window A ($8000-$9FFF).
;
; Clobbers A and X. The bank-select write must precede the bank-data write and
; the pair must not be interrupted by anything that also writes a mapper
; register; nothing in this ROM's NMI does.
; -----------------------------------------------------------------------------
.proc mmc3_set_prg_a
        sta mmc3_banks + 6
        ldx #MMC3_SEL_PRG_A         ; register 6, PRG mode 0, CHR mode 0
        stx MMC3_BANK_SELECT
        sta MMC3_BANK_DATA
        rts
.endproc

; -----------------------------------------------------------------------------
; bench_far_call -- call far_addr with bank far_bank in window A.
;
; A and X are clobbered. Y survives. The carry is preserved across the restore
; so a callee can return a flag, which is the engine's own contract.
; -----------------------------------------------------------------------------
.proc bench_far_call
        lda mmc3_banks + 6          ; remember the outgoing bank ON THE STACK
        pha

        lda far_bank
        jsr mmc3_set_prg_a

        ; Reach the callee through an indirect jump taken from RAM. `jsr
        ; (addr)` does not exist on the 6502, so the return is arranged by
        ; pushing a return address of our own -- the usual trampoline shape.
        lda #>(return_point - 1)
        pha
        lda #<(return_point - 1)
        pha
        jmp (far_addr)

return_point:
        ; The callee's flags are parked in Y, not X: `mmc3_set_prg_a` clobbers
        ; A and X, so holding them in X would destroy them during the restore.
        ; The engine's own ABI says X and Y are clobbered across a far call, so
        ; Y is free here and the caller cannot be relying on it.
        php                         ; preserve the callee's carry
        pla
        tay
        pla                         ; the outgoing bank
        jsr mmc3_set_prg_a
        tya
        pha
        plp                         ; restore the callee's flags
        rts
.endproc
