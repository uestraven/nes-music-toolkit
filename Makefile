# =============================================================================
# NES Music Toolkit -- the unified build entry point.
#
# HMP-2 section 15 asks for one documented entry point, for fast development
# checks to be separated from comprehensive qualification, and for concurrent
# builds to be prevented from corrupting shared output directories.
#
# TWO SPEEDS, and the distinction is load-bearing:
#
#   make check          seconds.  Host-only: parses, validates and compiles
#                       every source, runs the host test classes. No assembler,
#                       no emulator. This is what to run while editing.
#   make qualify        ~65 min.  The full milestone gate: clean tree, build
#                       every ROM, run every oracle, every negative control,
#                       the CPU budget, the laboratory verification, the sound
#                       effect qualification, every audio preview, the artifact
#                       sets, the Executive review package and the whole
#                       regression suite, SERIALLY.
#
#                       Previews are produced INSIDE the gate because it begins
#                       with `clean`: assembling the review package against
#                       previews the gate had just deleted would produce a
#                       package with a quiet hole in it.
#
# EVERY TARGET THAT TOUCHES build/ TAKES A LOCK.
#
# `tools/with_lock.py` holds an exclusive lock on build/.lock for the duration
# of the child process. This is not defensive programming for its own sake: a
# verification run during HMP-1 reported OK while a second sequence was
# rewriting the ROMs underneath it, and that OK had to be withdrawn. A
# misleading pass is worse than a failure. A second invocation WAITS and says
# who holds the lock rather than failing, so a script that calls two targets
# still works.
#
# ISOLATED OUTPUTS. Each ROM is built into its own directory under build/bench/
# and each artifact set into its own under build/artifacts/, so two targets that
# do run cannot write the same file even if the lock were bypassed.
#
# NOT AUTHORISED by any target here: engine modification, production
# integration, remote publication (HMP-2 section 22). There is deliberately no
# `push`, `publish` or `deploy` target.
# =============================================================================

PY      := python3 -I
LOCK    := $(PY) tools/with_lock.py --label
CA65    ?= $(HOME)/.local/cc65-2.19/bin/ca65
LD65    ?= $(HOME)/.local/cc65-2.19/bin/ld65

MUSIC       := $(wildcard music/*.nmt)
# The five HMP-2 arrangements plus the accepted HMP-1 demonstration. Wayfarer
# is included because the review package should carry it -- it is the baseline
# the five are compared against -- and because two HMP-1 regression tests check
# its artifact manifest and would otherwise SKIP, which section 15 does not
# allow a qualification run to accept.
DEMOS       := music/demo_village.nmt music/demo_overworld.nmt \
               music/demo_battle.nmt music/demo_character.nmt \
               music/demo_dungeon.nmt music/demo_wayfarer.nmt
HANDOFF_ZIP := HMP4-External-Qualification.zip
INSTRUMENTS := $(wildcard instruments/*.nmtinst)
EFFECTS     := $(wildcard sfx/*.nmtsfx)

.PHONY: help check env music instruments sfx collection lab preview \
        artifacts cpu cpu-demos oracles controls test qualify clean \
        clean-artifacts capacity sfxqual review audibility activity \
        analyze analyze-repertoire analyze-controls qualify-analysis \
        roundtrip interop-controls qualify-imported external-package interop \
        handoff returned playback gme fidelity studio export \
        studio-controls browser-controls dist \
        review-package review-controls qualify-review

# -----------------------------------------------------------------------------
help:
	@echo "NES Music Toolkit"
	@echo ""
	@echo "FAST (host only, no assembler or emulator):"
	@echo "  make check         parse and compile everything, host tests"
	@echo "  make env           verify the toolchain and report versions"
	@echo "  make music         compile every composition to canonical IR"
	@echo "  make instruments   validate the instrument library, write catalogues"
	@echo "  make sfx           compile the sound effect library"
	@echo "  make collection    compile the five demonstrations into one blob"
	@echo "  make capacity      measured soundtrack capacity model"
	@echo ""
	@echo "BUILDS AND MEASUREMENT (locked, minutes):"
	@echo "  make lab           build and verify the audio laboratory ROM"
	@echo "  make preview       render audio previews for the demonstrations"
	@echo "  make artifacts     full artifact sets with hashed manifests"
	@echo "  make cpu           CPU qualification for the demonstrations"
	@echo "  make oracles       playback oracles over every composition"
	@echo "  make controls      negative controls"
	@echo "  make sfxqual       sound effect behaviour qualification"
	@echo "  make test          the whole regression suite"
	@echo "  make review        assemble the Executive review package"
	@echo ""
	@echo "FAMISTUDIO INTEROPERABILITY (format level only):"
	@echo "  make roundtrip         export, reimport, compare semantically"
	@echo "  make interop-controls  thirteen interchange negative controls"
	@echo "  make external-package  package for external application testing"
	@echo "  make qualify-imported  imported music vs the production gate (~8 min)"
	@echo "  make interop           all of the above except qualify-imported"
	@echo "  make handoff           build handoff/$(HANDOFF_ZIP)"
	@echo "  make returned          analyse returned qualification artifacts"
	@echo "  make playback          APU register equivalence, two built ROMs"
	@echo "  make gme               build the emulator audio backend"
	@echo "  make fidelity          audio fidelity qualification + controls"
	@echo ""
	@echo "AUDITIONING (nmt-cli.py):"
	@echo "  nmt play SOURCE.nmt        compile and audition"
	@echo "  nmt render SOURCE.nmt -o X.wav   render to audio"
	@echo "  nmt inspect SOURCE.nmt     structure and status"
	@echo "  make studio                open NMT Studio in a browser"
	@echo "  make export                every output format for the demos"
	@echo "  make studio-controls       negative controls for the studio"
	@echo "  make browser-controls      drive the studio in Chrome and Firefox"
	@echo "  make review-package        portable HTML review package"
	@echo "  make review-controls       comparison controls (host side)"
	@echo "  make qualify-review        controls, package and browser checks"
	@echo "  make dist                  build the Executive distribution"
	@echo ""
	@echo "GATE:"
	@echo "  make qualify       clean tree, everything, serially (~70 min)"
	@echo ""
	@echo "  make clean         remove build/ entirely"

# -----------------------------------------------------------------------------
# Environment verification. Reports what it found rather than only succeeding,
# because "the build works on my machine" is a claim about the toolchain and
# the toolchain's version is part of every artifact's provenance.
env:
	@echo "== host =="
	@$(PY) -c "import sys; print('python', sys.version.split()[0])"
	@echo "== assembler =="
	@test -x "$(CA65)" || { echo "MISSING: $(CA65)"; exit 1; }
	@test -x "$(LD65)" || { echo "MISSING: $(LD65)"; exit 1; }
	@"$(CA65)" --version 2>&1 | head -1
	@"$(LD65)" --version 2>&1 | head -1
	@echo "  (cc65 2.19 built from a pinned source tarball; the binaries"
	@echo "   self-report V2.18, which is upstream's own version string)"
	@echo "== vendored runtime =="
	@$(PY) -c "import hashlib,pathlib; p=pathlib.Path('third_party/famistudio/famistudio_ca65.s'); print(hashlib.sha256(p.read_bytes()).hexdigest(), p)"
	@echo "== optional =="
	@command -v ffmpeg >/dev/null && ffmpeg -version 2>/dev/null | head -1 \
	  || echo "  ffmpeg not found: MP3 review copies will be skipped (WAV is the artifact)"

# -----------------------------------------------------------------------------
# Host-only compilation. No lock needed: nothing here writes build/bench.
music:
	@mkdir -p build/gen
	@for f in $(MUSIC); do \
	  $(PY) nmt-cli.py compile $$f -o build/gen/`basename $$f .nmt`.json \
	    --asset-id `basename $$f .nmt` >/dev/null || exit 1; \
	done
	@echo "compiled $(words $(MUSIC)) composition(s) to build/gen/"

instruments:
	@mkdir -p build/gen
	@$(PY) tools/catalog.py --instruments --out build/gen/instrument_catalog.json

sfx:
	@mkdir -p build/gen
	@$(PY) tools/catalog.py --effects --out build/gen/sfx_catalog.json

collection:
	@mkdir -p build/gen
	@$(PY) tools/make_collection.py --name soundtrack \
	  --out build/gen/soundtrack.s --json-out build/gen/soundtrack.json $(DEMOS)

capacity:
	@mkdir -p build/gen
	@$(PY) tools/capacity.py --json-out build/gen/capacity.json

accounting:
	@$(LOCK) "resource accounting" -- $(PY) tools/verify_accounting.py \
	  --json-out build/gen/accounting.json

boundary:
	@$(LOCK) "collection boundary" -- $(PY) tools/verify_collection_boundary.py \
	  --json-out build/gen/collection_boundary.json

# -----------------------------------------------------------------------------
# HMP-4 FamiStudio interoperability. Everything here is FORMAT-VERIFIED at
# best: the application has never been executed (docs/evidence/hmp4/
# WP_A_BLOCKED.json), so no target below may be read as application-level
# qualification.

# Fast, host only: export every composition, read it back, compare semantically.
roundtrip:
	@$(LOCK) "interop round trip" -- $(PY) tools/roundtrip.py $(DEMOS) \
	  --json-out build/gen/roundtrip.json

# Fast, host only: thirteen negative controls, each with a named detector.
interop-controls:
	@$(LOCK) "interop negative controls" -- $(PY) tools/interop_controls.py \
	  --json-out build/gen/interop_controls.json

# Builds and measures two ROMs on the emulator -- roughly eight minutes. It is
# the only way to show that imported music faces the same production gate as
# authored music, including being REJECTED by it (HMP-4 section 12).
qualify-imported:
	@$(LOCK) "imported music qualification" -- $(PY) tools/qualify_imported.py \
	  --json-out build/gen/imported_qualification.json

# The package the Executive needs to close the blocked application gate.
external-package: roundtrip
	@$(LOCK) "external qualification package" -- \
	  $(PY) tools/make_external_package.py

# Everything host-only, for iteration. Excludes qualify-imported on purpose.
interop: roundtrip interop-controls external-package

# Build the vendored Game Music Emu, which is the emulator audio backend.
# Without it only MODEL-RENDERED playback is available, which by HMP-5 AC-05
# cannot establish audio fidelity.
gme:
	@$(PY) tools/build_gme.py

# Every production and review output for each demonstration. One compile per
# composition, reused for the assembly, the NSF, the ROM and every render.
export: gme
	@$(LOCK) "exports" -- $(PY) tools/audition.py
	@$(LOCK) "exports: formats" -- $(PY) tools/export_all.py $(DEMOS) \
	  -o build/export --json-out build/gen/export.json

# The interface, driven by real browsers: Chrome over the DevTools Protocol and
# Firefox over Marionette, each in a throwaway profile. Reports NOT AVAILABLE
# and exits zero if neither is present, because an unverified interface must
# not be reported as a verified one.
browser-controls: gme
	@$(LOCK) "browser controls" -- $(PY) tools/browser_controls.py \
	  --json-out build/gen/browser_controls.json

# HMP-5.6. A portable review package for the Watermill Village candidates,
# built from whatever candidates are present: the third is the Music
# Composition Agent's and may not be there.
REVIEW_GROUP := $(wildcard music/mus001_01_periodI.nmt) \
                $(wildcard music/mus001_01_periodI_intro_candidate.nmt) \
                $(wildcard music/the_watermill_village_period_1_intro_fixed.nmt)

review-package: gme
	@$(LOCK) "review package" -- $(PY) nmt-cli.py review $(REVIEW_GROUP) \
	  --title "The Watermill Village -- Period I" \
	  --profile standard --loops 2 \
	  -o build/review-packages/watermill_period1_review.html \
	  --json-out build/gen/review_package.json

review-controls:
	@$(LOCK) "revision comparison controls" -- $(PY) tools/verify_revisions.py \
	  --json-out build/gen/revision_controls.json

qualify-review: review-controls review-package
	@$(LOCK) "review browser controls" -- $(PY) tools/browser_controls.py \
	  --json-out build/gen/browser_controls.json
	@echo "revision comparison: controls, package and browser checks complete"

# Negative controls for the studio, the cache and qualification evidence.
studio-controls:
	@$(LOCK) "studio controls" -- $(PY) tools/studio_controls.py \
	  --json-out build/gen/studio_controls.json

# The Executive distribution package.
dist: gme
	@$(LOCK) "distribution" -- $(PY) tools/make_distribution.py \
	  --all-platforms --json-out build/gen/distribution.json

# Open NMT Studio. Bound to loopback; the browser plays the audio.
studio: gme
	@$(PY) nmt-cli.py studio

# Audio fidelity: emulator-rendered audio against the canonical
# representation, per channel in isolation. See WP C.
fidelity: gme
	@$(LOCK) "audio fidelity" -- $(PY) tools/verify_audio_fidelity.py \
	  $(DEMOS) --json-out build/gen/fidelity.json
	@$(LOCK) "audio fidelity controls" -- \
	  $(PY) tools/verify_audio_fidelity.py --controls \
	  --json-out build/gen/fidelity_controls.json

# PLAYBACK equivalence: build two ROMs and diff their APU register traffic.
# This is the only comparison in the toolkit that speaks to what the hardware
# is told to do; every other one works on the canonical representation.
playback:
	@$(LOCK) "playback: village" -- $(PY) tools/compare_playback.py \
	  music/demo_village.nmt \
	  build/gen/returned_demo_village_unmodified.json \
	  --json-out build/gen/playback_village.json
	@$(LOCK) "playback: battle" -- $(PY) tools/compare_playback.py \
	  music/demo_battle.nmt \
	  build/gen/returned_demo_battle_unmodified.json \
	  --json-out build/gen/playback_battle.json

# Analyse artifacts returned from an external qualification run. An audio-only
# return cannot qualify the interchange format: see
# docs/evidence/hmp4/RETURNED_ARTIFACTS.md.
returned:
	@for n in village battle; do \
	  $(PY) tools/analyse_returned_audio.py \
	    --wav handoff/return/demo_$${n}_unmodified.wav \
	    --score build/gen/demo_$${n}.json --profile \
	    --json-out build/gen/returned_$${n}_unmodified.json; \
	  $(PY) tools/analyse_returned_audio.py \
	    --diff handoff/return/demo_$${n}_unmodified.wav \
	           handoff/return/demo_$${n}_edited.wav \
	    --json-out build/gen/returned_$${n}_diff.json; \
	done

# The archive supplied to the Executive. The zip is not byte-reproducible --
# it records modification times -- so verify the member checksums inside it,
# not the container's own hash.
handoff: external-package
	@rm -f handoff/$(HANDOFF_ZIP)
	@mkdir -p handoff
	@cd build/external_qualification && zip -r -q -X \
	  ../../handoff/$(HANDOFF_ZIP) . -x '.*'
	@cd handoff && sha256sum $(HANDOFF_ZIP)
	@echo "verify members after extracting:"
	@echo "  grep -E '^[0-9a-f]{64}  ' CHECKSUMS.md | sha256sum -c -"

check: music instruments sfx collection
	@$(PY) tests/run_tests.py --fast

# -----------------------------------------------------------------------------
# Builds and measurement. Every one takes the lock.
lab:
	@$(LOCK) "lab ROM" -- $(PY) tools/make_lab.py
	@$(LOCK) "lab verification" -- $(PY) tools/verify_lab.py \
	  --json-out build/bench/lab/lab_verification.json

preview:
	@$(LOCK) "audio previews" -- $(PY) tools/make_previews.py $(DEMOS)

artifacts:
	@$(LOCK) "artifacts" -- $(PY) tools/make_artifacts.py $(DEMOS)

cpu:
	@$(LOCK) "cpu qualification" -- $(PY) tools/cpu_budget.py $(DEMOS) \
	  --json-out build/gen/cpu_demos.json

oracles:
	@$(LOCK) "playback oracles" -- $(PY) tools/run_benchmarks.py

controls:
	@$(LOCK) "negative controls" -- $(PY) tools/run_controls.py

# The silent-channel gate. HMP-5-R2 WP D: a composition may not be accepted
# for production while a channel the score says should be heard is silent.
# Two readings, because neither covers the other -- the register reading lives
# in tools/cpu_budget.py, where production acceptance is decided, and the
# isolated RENDERED reading lives here, because it needs an audio backend the
# CPU measurement must not depend on.
audibility:
	@$(LOCK) "audibility controls" -- $(PY) tools/verify_audibility.py \
	  --controls --json-out build/gen/audibility_controls.json
	@$(LOCK) "audibility" -- $(PY) tools/verify_audibility.py $(MUSIC) \
	  --json-out build/gen/audibility.json

# HMP-5.5 musical analysis. Host-side only: zero NES resources (section 6).
analyze:
	@$(PY) nmt-cli.py analyze $(SRC) \
	  --json-out build/analysis/$(notdir $(SRC)).json

analyze-repertoire:
	@mkdir -p build/analysis
	@$(LOCK) "musical analysis" -- $(PY) tools/analyze_repertoire.py \
	  $(MUSIC) --out-dir build/analysis \
	  --json-out build/gen/analysis_repertoire.json

analyze-controls:
	@$(LOCK) "analysis controls" -- $(PY) tools/verify_analysis.py \
	  --json-out build/gen/analysis_controls.json

qualify-analysis: analyze-controls analyze-repertoire
	@echo "musical analysis: controls and repertoire complete"

# Musical activity: for every note the score attacks, did anything in the APU
# change within a frame of it, and did a re-attack restart the envelope? This
# replaces the attack-count check HMP-5-R2 removed, and it is the oracle's own
# checks pointed at the production repertoire -- which they had never covered.
activity:
	@$(LOCK) "musical activity" -- $(PY) tools/verify_activity.py $(MUSIC) \
	  --json-out build/gen/activity.json

sfxqual:
	@$(LOCK) "sfx qualification" -- $(PY) tools/make_sfxtest.py
	@$(LOCK) "sfx oracle" -- $(PY) tools/sfx_oracle.py \
	  --json-out build/gen/sfx_qualification.json

test:
	@$(LOCK) "regression suite" -- $(PY) tests/run_tests.py

review:
	@$(LOCK) "review package" -- $(PY) tools/make_review.py

# -----------------------------------------------------------------------------
# The milestone gate. Deliberately one recipe of sequential commands rather
# than prerequisites: make would be free to reorder or parallelise
# prerequisites, and the whole point is that these run one at a time, from a
# clean tree, in this order.
qualify: clean
	@echo "=== HMP-2 + HMP-4 + HMP-5 QUALIFICATION: clean, serial, locked ==="
	@$(MAKE) --no-print-directory env
	@$(MAKE) --no-print-directory gme
	@$(LOCK) "qualify: host compile" -- $(MAKE) --no-print-directory \
	  music instruments sfx collection capacity
	@$(LOCK) "qualify: benchmarks and oracles" -- $(PY) tools/run_benchmarks.py
	@$(LOCK) "qualify: negative controls" -- $(PY) tools/run_controls.py
	@$(LOCK) "qualify: laboratory ROM" -- $(PY) tools/make_lab.py
	@$(LOCK) "qualify: laboratory verification" -- $(PY) tools/verify_lab.py \
	  --json-out build/bench/lab/lab_verification.json
	@$(LOCK) "qualify: sfx harness" -- $(PY) tools/make_sfxtest.py
	@$(LOCK) "qualify: sfx qualification" -- $(PY) tools/sfx_oracle.py \
	  --json-out build/gen/sfx_qualification.json
	@$(LOCK) "qualify: resource accounting" -- $(PY) tools/verify_accounting.py \
	  --json-out build/gen/accounting.json
	@$(LOCK) "qualify: collection boundary" -- \
	  $(PY) tools/verify_collection_boundary.py \
	  --json-out build/gen/collection_boundary.json
	@$(LOCK) "qualify: cpu budget" -- $(PY) tools/cpu_budget.py $(DEMOS) \
	  --json-out build/gen/cpu_demos.json
	@# The gate's own negative controls run BEFORE the gate: a silent-channel
	@# check nobody has seen fail is not evidence that it would fail.
	@$(LOCK) "qualify: audibility controls" -- \
	  $(PY) tools/verify_audibility.py --controls \
	  --json-out build/gen/audibility_controls.json
	@$(LOCK) "qualify: silent-channel gate" -- \
	  $(PY) tools/verify_audibility.py $(MUSIC) \
	  --json-out build/gen/audibility.json
	@# HMP-5.5 musical analysis. Host-side: zero NES resources. The controls
	@# run BEFORE the repertoire, because a control set nobody has seen fail
	@# is not evidence that it would fail.
	@$(LOCK) "qualify: analysis controls" -- \
	  $(PY) tools/verify_analysis.py \
	  --json-out build/gen/analysis_controls.json
	@$(LOCK) "qualify: musical analysis" -- \
	  $(PY) tools/analyze_repertoire.py $(MUSIC) \
	  --out-dir build/analysis \
	  --json-out build/gen/analysis_repertoire.json
	@$(LOCK) "qualify: musical activity" -- \
	  $(PY) tools/verify_activity.py $(MUSIC) \
	  --json-out build/gen/activity.json
	@$(LOCK) "qualify: interop round trip" -- $(PY) tools/roundtrip.py $(DEMOS) \
	  --json-out build/gen/roundtrip.json
	@$(LOCK) "qualify: interop negative controls" -- \
	  $(PY) tools/interop_controls.py \
	  --json-out build/gen/interop_controls.json
	@$(LOCK) "qualify: imported music qualification" -- \
	  $(PY) tools/qualify_imported.py \
	  --json-out build/gen/imported_qualification.json
	@$(LOCK) "qualify: external qualification package" -- \
	  $(PY) tools/make_external_package.py
	@$(LOCK) "qualify: instrument auditions" -- $(PY) tools/audition.py
	@$(LOCK) "qualify: audio fidelity" -- \
	  $(PY) tools/verify_audio_fidelity.py $(DEMOS) \
	  --json-out build/gen/fidelity.json
	@$(LOCK) "qualify: audio fidelity controls" -- \
	  $(PY) tools/verify_audio_fidelity.py --controls \
	  --json-out build/gen/fidelity_controls.json
	@$(LOCK) "qualify: studio controls" -- $(PY) tools/studio_controls.py \
	  --json-out build/gen/studio_controls.json
	@# HMP-5.6. The revision comparison: twenty-five host-side controls, and
	@# a portable review package built from whatever candidates are present.
	@$(LOCK) "qualify: revision comparison controls" -- \
	  $(PY) tools/verify_revisions.py \
	  --json-out build/gen/revision_controls.json
	@$(LOCK) "qualify: portable review package" -- $(PY) nmt-cli.py review \
	  $(REVIEW_GROUP) --title "The Watermill Village -- Period I" \
	  --profile standard --loops 2 \
	  -o build/review-packages/watermill_period1_review.html \
	  --json-out build/gen/review_package.json
	@# HMP-5.5-R1 WP F. The server-side controls above cannot tell whether a
	@# button does anything: the HMP-5 defect that cost the most time served
	@# every endpoint correctly while the interface was inert. These drive the
	@# real page in headless Firefox and read the DOM after a real click.
	@$(LOCK) "qualify: browser controls" -- $(PY) tools/browser_controls.py \
	  --json-out build/gen/browser_controls.json
	@$(LOCK) "qualify: exports" -- $(PY) tools/export_all.py $(DEMOS) \
	  -o build/export --json-out build/gen/export.json
	@# The isolated and faded variants exist so that the two labels WP I
	@# requires -- "this is an audition artifact" and "this fade affects this
	@# export only" -- are actually exercised. Without them their tests SKIP,
	@# and a skipped test is not a passing one.
	@$(LOCK) "qualify: audition export" -- $(PY) tools/export_all.py \
	  music/demo_village.nmt -o build/export_solo --solo triangle \
	  --fade-ms 1500 --no-rom --no-mp3
	@# An imported REVISION has to exist for the test that asserts a revision
	@# compiles through the production compiler to exercise rather than skip.
	@# The tests in that class correctly delete the revisions they create, so
	@# the gate produces one, for the same reason the isolated and faded
	@# exports above exist. Found by running this gate from a clean tree.
	@$(LOCK) "qualify: imported revision" -- $(PY) tools/make_revision.py
	@$(LOCK) "qualify: distribution" -- $(PY) tools/make_distribution.py \
	  --all-platforms --json-out build/gen/distribution.json
	@$(LOCK) "qualify: host performance" -- \
	  $(PY) tools/measure_performance.py \
	  --json-out build/gen/performance.json
	@$(LOCK) "qualify: artifacts" -- $(PY) tools/make_artifacts.py $(DEMOS)
	@$(LOCK) "qualify: audio previews" -- $(PY) tools/make_previews.py $(DEMOS)
	@$(LOCK) "qualify: review package" -- $(PY) tools/make_review.py
	@$(LOCK) "qualify: regression suite" -- $(PY) tests/run_tests.py
	@echo ""
	@echo "=== QUALIFICATION COMPLETE ==="
	@echo "FamiStudio interoperability: THE ROUND TRIP THIS GATE RAN is"
	@echo "FORMAT-VERIFIED. It checks the canonical representation against"
	@echo "FamiStudio's own documented reader; it does not run the application"
	@echo "and cannot here -- see docs/evidence/hmp4/WP_A_BLOCKED.json."
	@echo "Authoring DIRECTION is APPLICATION-VERIFIED from artifacts the"
	@echo "application produced in an external run on 2026-12-18, including"
	@echo "playback equivalence. Per-feature rows stay FORMAT-VERIFIED,"
	@echo "because one composition's round trip does not qualify each feature."
	@echo "The matrix, not this banner, is the authority:"
	@echo "docs/FAMISTUDIO_COMPATIBILITY.md sections 1 and 4b."
	@echo "No skipped test may be accepted: check the suite's own skip report."

# -----------------------------------------------------------------------------
clean:
	rm -rf build
	@mkdir -p build

clean-artifacts:
	rm -rf build/artifacts build/review build/review-packages
