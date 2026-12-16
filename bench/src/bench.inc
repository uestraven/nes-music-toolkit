; -----------------------------------------------------------------------------
; bench.inc -- hardware addresses and harness symbols for the benchmark ROMs.
;
; The register names and values match src/hardware/nes.inc in the NES JRPG
; Engine so that the two can be read side by side.
; References: https://www.nesdev.org/wiki/PPU_registers,
; https://www.nesdev.org/wiki/APU, https://www.nesdev.org/wiki/MMC3
; (read 2026-12-16).
; -----------------------------------------------------------------------------

PPUCTRL         = $2000
PPUMASK         = $2001
PPUSTATUS       = $2002
OAMADDR         = $2003
OAMDATA         = $2004
PPUSCROLL       = $2005
PPUADDR         = $2006
PPUDATA         = $2007
OAMDMA          = $4014

; Controller ports. $4016 is write-strobe and player-one read; $4017 is
; player-two read AND the APU frame counter on write, which is why the audio
; code and the input code must never share a write to it.
; https://www.nesdev.org/wiki/Standard_controller (read 2026-12-16).
JOYPAD1         = $4016
JOYPAD2         = $4017

PPUCTRL_NMI     = $80

APU_PULSE1_CTRL = $4000
APU_PULSE1_SWEEP= $4001
APU_PULSE1_LO   = $4002
APU_PULSE1_HI   = $4003
APU_PULSE2_CTRL = $4004
APU_PULSE2_SWEEP= $4005
APU_PULSE2_LO   = $4006
APU_PULSE2_HI   = $4007
APU_TRI_CTRL    = $4008
APU_TRI_LO      = $400A
APU_TRI_HI      = $400B
APU_NOISE_CTRL  = $400C
APU_NOISE_PERIOD= $400E
APU_NOISE_LEN   = $400F
APU_DMC_FREQ    = $4010
APU_DMC_RAW     = $4011
APU_DMC_START   = $4012
APU_DMC_LEN     = $4013
APU_STATUS      = $4015
APU_FRAMECTR    = $4017

APU_EN_PULSE1   = $01
APU_EN_PULSE2   = $02
APU_EN_TRI      = $04
APU_EN_NOISE    = $08
APU_EN_DMC      = $10

MMC3_BANK_SELECT = $8000
MMC3_BANK_DATA   = $8001
MMC3_MIRROR      = $A000
MMC3_PRG_RAM     = $A001
MMC3_IRQ_LATCH   = $C000
MMC3_IRQ_RELOAD  = $C001
MMC3_IRQ_DISABLE = $E000
MMC3_IRQ_ENABLE  = $E001

; Bank-select values: low three bits are the register, bit 6 the PRG mode and
; bit 7 the CHR mode. PRG mode 0 and CHR mode 0 throughout, as in the engine.
MMC3_SEL_CHR_2K_0 = $00
MMC3_SEL_CHR_2K_1 = $01
MMC3_SEL_CHR_1K_0 = $02
MMC3_SEL_CHR_1K_1 = $03
MMC3_SEL_CHR_1K_2 = $04
MMC3_SEL_CHR_1K_3 = $05
MMC3_SEL_PRG_A    = $06
MMC3_SEL_PRG_B    = $07

.global bench_audio_init, bench_audio_update
.globalzp nmi_count, bench_phase, bench_tmp
.global bench_frames
