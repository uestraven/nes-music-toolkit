#!/usr/bin/env python3
"""Portable HTML review packages.

HMP-5.6 WP I. One file the Executive can open in an ordinary browser, with no
toolkit, no server, no account and no network, and audition several candidates
against each other.

WHAT GOES IN IT. Audio rendered by the qualified emulator backend from compiled
production data, embedded as data URIs; the alignment, the musical differences,
both harmonic grids and the composer's notes, embedded as JSON; and a small
transport that decodes the audio and plays two candidates on one clock, exactly
as NMT Studio does. §I.2 forbids reproducing the reference HTML's oscillator:
nothing here synthesises anything.

THREE PROFILES, because fidelity and size pull against each other and the
trade-off is the Executive's to make (§I.3):

    standard   full mixes, MP3 -- the one to send by mail
    detailed   full mixes plus per-channel renders, MP3
    archival   lossless WAV, every channel, full provenance

Sizes are measured and reported rather than estimated.

EVERYTHING EMBEDDED IS UNTRUSTED TEXT (§I.4). Titles, filenames, composer notes
and chord labels all arrive from files this module did not write. They are
embedded as JSON inside a `<script type="application/json">` block with the
sequence that could close it neutralised, and the page writes them into the
document with `textContent`, never with `innerHTML`. There is no `eval`, no
`Function`, no inline event attribute, and no path on this machine in the
output.
"""
import base64
import hashlib
import itertools
import io
import json
import pathlib
import shutil
import subprocess
import tempfile
import time
import wave

from . import playback
from . import produce
from . import revisions as revisions_mod

STANDARD = "standard"
DETAILED = "detailed"
ARCHIVAL = "archival"
PROFILES = (STANDARD, DETAILED, ARCHIVAL)

PROFILE_NOTES = {
    STANDARD: ("Full mixes only, MP3. The package to send to a reviewer: "
               "every candidate at its own tempo and pitch, nothing "
               "isolated."),
    DETAILED: ("Full mixes and per-channel renders, MP3, with the expanded "
               "analysis. Larger, and the one to use when a decision turns "
               "on one voice."),
    ARCHIVAL: ("Lossless WAV, every channel, and the full provenance. The "
               "one to keep."),
}

# Channels that can be isolated. §I.3's warning travels with them: isolated
# renders DO NOT sum to the mix, because the NES mixer is non-linear.
ISOLATABLE = ("pulse1", "pulse2", "triangle", "noise")

MAX_REVISIONS = 8


class PackageError(Exception):
    pass


def _wav_bytes(render):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(render.channels)
        out.setsampwidth(2)
        out.setframerate(render.rate)
        out.writeframes(render.samples)
    return buffer.getvalue()


def _to_mp3(data):
    """MP3, through ffmpeg, or None when ffmpeg is not installed.

    Not a silent fallback: the caller reports which format was used and why,
    because a reviewer comparing candidates needs to know whether they are
    hearing a lossy encode.
    """
    if shutil.which("ffmpeg") is None:
        return None
    work = pathlib.Path(tempfile.mkdtemp(prefix="nmt-pkg-"))
    try:
        source = work / "a.wav"
        target = work / "a.mp3"
        source.write_bytes(data)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i",
                        str(source), "-codec:a", "libmp3lame", "-q:a", "2",
                        str(target)], check=True)
        return target.read_bytes()
    except (subprocess.CalledProcessError, OSError):
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _audio_for(revision, loops, profile, mute=()):
    """One rendered audio asset, with its provenance.

    An isolated channel is rendered for ONE pass even when the mixes carry
    two. Isolation is for hearing a voice, not for hearing the loop seam --
    the seam needs the mix, where the other voices are -- and a second pass of
    every channel would double the part of the package that grows fastest.
    This is stated in the package rather than left for someone to discover
    from the durations.
    """
    render, info = produce.render(pathlib.Path(revision.source), loops=loops,
                                 mute=tuple(mute))
    wav = _wav_bytes(render)
    lossless = profile == ARCHIVAL
    data, mime, codec = wav, "audio/wav", "WAV, 16-bit PCM (lossless)"
    if not lossless:
        encoded = _to_mp3(wav)
        if encoded is not None:
            data, mime, codec = encoded, "audio/mpeg", "MP3, libmp3lame -q:a 2"
        else:
            codec = ("WAV, 16-bit PCM (lossless) -- ffmpeg is not installed, "
                     "so no lossy encode was available and the package is "
                     "larger than the profile intends")
    return {
        "mime": mime,
        "codec": codec,
        "bytes": len(data),
        "wav_bytes": len(wav),
        "seconds": round(len(render.samples)
                         / (2 * render.channels * render.rate), 3),
        "rate": render.rate,
        "channels_rendered": render.channels,
        "muted": sorted(mute),
        "provenance": render.provenance,
        "playback_artifact": ("reused from cache" if info.get("cached")
                              else "built for this package"),
        "data": base64.b64encode(data).decode("ascii"),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def _roll(revision):
    """Every note, as the piano roll needs it: frames, pitch, position.

    Small -- a 32-bar arrangement is about 290 notes -- and it is what lets
    the package highlight a CHANGED NOTE rather than only a changed bar.
    """
    model = revision.model
    lanes = {}
    lowest, highest = 127, 0
    for name, channel in model.channels.items():
        notes = []
        for moment in channel.moments:
            if moment.kind != "note":
                continue
            frame = (moment.frame if moment.frame is not None
                     else model.frame_of_bar(moment.bar, float(moment.beat)))
            end = model.frame_of(moment.end_tick) if hasattr(
                model, "frame_of") else None
            notes.append({
                "frame": frame,
                "frames": max(1, (end - frame) if end else 1),
                "midi": moment.midi,
                "bar": moment.bar,
                "beat": round(float(moment.beat), 3),
                "instrument": moment.instrument,
            })
            if moment.midi is not None and moment.channel != "noise":
                lowest = min(lowest, moment.midi)
                highest = max(highest, moment.midi)
        if notes:
            lanes[name] = sorted(notes, key=lambda n: n["frame"])
    return {"lanes": lanes, "lowest": lowest, "highest": max(highest, lowest),
            "length_frames": revision.score.length_frames}


def _revision_payload(revision, profile, loops, differences, alignment, side):
    from . import review as review_mod
    identities = revision.identities()
    notes, how = review_mod.load_for(revision.source)
    grid = revisions_mod.grid(revision, differences, side=side,
                              alignment=alignment)
    audio = {"mix": _audio_for(revision, loops, profile)}
    if profile in (DETAILED, ARCHIVAL):
        for channel in ISOLATABLE:
            if channel not in revision.model.channels:
                continue
            mute = [c for c in playback.CHANNELS
                    if c != channel]
            audio[channel] = _audio_for(revision, 1, profile, mute=mute)
    payload = {
        "revision_id": revision.revision_id,
        "label": revision.label,
        "title": revision.title,
        "asset_id": revision.asset_id,
        "source_name": pathlib.Path(revision.source).name,
        "bars": revision.model.bars,
        "loop_bar": revisions_mod.loop_bar_of(revision),
        "length_frames": revision.score.length_frames,
        "tempo_bpm": getattr(revision.score, "tempo_bpm", None),
        "time_signature": revision.model.time_signature,
        "key": revision.model.key,
        "instruments": [i.name for i in revision.score.instruments],
        "identities": {
            # The DIGESTS, not the paths: §I.4 forbids private filesystem
            # paths in the output, and a digest is what identity actually is.
            "source_sha256": identities["source_sha256"],
            "compiled_sha256": identities["compiled_sha256"],
            "compiled_bytes": identities["compiled_bytes"],
            "dependencies": {pathlib.Path(k).name: v
                             for k, v in identities["dependencies"].items()},
        },
        "grid": grid,
        "roll": _roll(revision),
        "audio": audio,
        "notes": (notes.to_dict() if notes is not None
                  else {"present": False, "source": how}),
    }
    if notes is not None:
        # §I.4: no private filesystem path leaves this machine. The notes
        # carry the path they were read from; only the FILE NAME is of any
        # use to a reader, and the digest above is what identity rests on.
        payload["notes"]["path"] = pathlib.Path(
            payload["notes"].get("path") or "").name
    if notes is not None:
        payload["notes"]["present"] = True
        payload["notes"]["freshness"] = review_mod.freshness(
            notes, revision.source)
        payload["notes"]["reconciliation"] = review_mod.reconcile(
            notes, differences, side=side)
    return payload


def build(sources, profile=STANDARD, loops=2, title=None, group_id=None,
          labels=None, mode=None):
    """Assemble the data a portable package needs. Returns a dict."""
    if profile not in PROFILES:
        raise PackageError("unknown profile %r; use one of: %s"
                           % (profile, ", ".join(PROFILES)))
    sources = list(sources)
    if len(sources) < 2:
        raise PackageError("a review package compares candidates: give at "
                           "least two sources")
    if len(sources) > MAX_REVISIONS:
        raise PackageError("%d candidates is more than this builder packages "
                           "(%d); the audio alone would be unmanageable"
                           % (len(sources), MAX_REVISIONS))
    started = time.time()
    group = revisions_mod.RevisionGroup.load(sources, group_id=group_id,
                                            title=title, labels=labels)
    # EVERY UNIQUE PAIRING, not just each candidate against the first. With
    # three candidates that is three comparisons rather than two, and the
    # missing one -- Restoration A against Restoration B -- is the one that
    # shows the musical revisions rather than the structural ones.
    pairs = []
    for left, right in itertools.combinations(group.revisions, 2):
        alignment = revisions_mod.align(left, right,
                                       mode=mode or revisions_mod.MUSICAL)
        found, report = revisions_mod.differences(left, right,
                                                  alignment=alignment)
        pairs.append({
            "a": left.revision_id,
            "b": right.revision_id,
            "a_label": left.label,
            "b_label": right.label,
            "alignment": alignment.to_dict(),
            "differences": [d.to_dict() for d in found],
            "totals": report["totals"],
            "source_modifications": report["source_modifications"],
            "note": report["note"],
        })
    # The grids carry NO difference marks: which bars are marked depends on
    # which pair is selected, and the page recomputes them from the pair's own
    # differences every time the selection changes. A mark baked in at build
    # time would be the first pair's answer shown over every other pair.
    revisions = []
    for revision in group.revisions:
        revisions.append(_revision_payload(revision, profile, loops, (),
                                           None, side="a"))
    audio_bytes = sum(asset["bytes"] for row in revisions
                      for asset in row["audio"].values())
    return {
        "schema": "nmtreview-package/1",
        "generated": time.strftime("%Y-%m-%d"),
        "generator": "NES Music Toolkit, HMP-5.6",
        "profile": profile,
        "profile_note": PROFILE_NOTES[profile],
        "group_id": group.group_id,
        "title": group.title,
        "loops": loops,
        "revisions": revisions,
        "pairs": pairs,
        "pairings": len(pairs),
        "channel_roles": revisions_mod.channel_roles(
            group.revisions[0], group.revisions[1]),
        "audio_bytes": audio_bytes,
        "built_in_seconds": round(time.time() - started, 2),
        "provenance": (
            "Every sound in this package was rendered by Game Music Emu from "
            "the NSF the production compiler built from the composer's own "
            "source. Nothing is synthesised in the browser, and no audio was "
            "retimed or repitched."),
        "isolation_note": (
            "Isolated channel renders do not sum to the full mix: the NES "
            "mixer is non-linear. The full mixes are the reference playback "
            "and the isolated renders are an aid to hearing one voice. Each "
            "isolated channel is rendered for ONE pass even where the mixes "
            "carry more, because isolation is for hearing a voice and the "
            "loop seam needs the mix."),
        "audio_disclosure": (
            "HMP-AUDIO-002 remains open: a composition whose noise channel "
            "rests on its first row renders silent through this backend. "
            "Where that applies, the silence is the backend's, not the "
            "music's."),
    }


# ------------------------------------------------------------------ HTML
# One file, no external reference of any kind. The audio is decoded from
# base64 in the page itself rather than fetched from a data: URL, so the
# package works from a `file://` path with no network stack involved at all.
PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
 :root{--bg:#14161c;--panel:#1d2029;--line:#2c3140;--ink:#e6e8ee;
       --dim:#949bb0;--p1:#5ec8f2;--p2:#9b8cf2;--tri:#5ee2a0;--noi:#f2a65e;
       --warn:#f26a5e}
 *{box-sizing:border-box}
 body{margin:0;background:var(--bg);color:var(--ink);
   font:14px/1.5 ui-sans-serif,-apple-system,"Segoe UI",Helvetica,sans-serif}
 header{padding:14px 18px;border-bottom:1px solid var(--line);
   background:var(--panel)}
 h1{font-size:17px;margin:0 0 2px}
 h2{font-size:14px;margin:22px 0 6px;text-transform:uppercase;
   letter-spacing:.06em;color:var(--dim)}
 main{padding:16px 18px;max-width:1180px}
 .tag{color:var(--dim);font-size:12px}
 .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0}
 button,select,input{background:#222736;color:var(--ink);
   border:1px solid var(--line);border-radius:5px;padding:6px 10px;
   font:inherit;cursor:pointer}
 button:hover{border-color:var(--p1)}
 button.on{border-color:var(--p1);background:#223044}
 button[disabled]{opacity:.5;cursor:default}
 .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));
   gap:8px;margin:10px 0}
 .card{background:var(--panel);border:1px solid var(--line);border-radius:6px;
   padding:9px 11px}
 .card .k{color:var(--dim);font-size:11px;text-transform:uppercase}
 .card .v{font-size:16px;margin-top:2px}
 table{border-collapse:collapse;width:100%;font-size:13px;margin-top:6px}
 th,td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line);
   vertical-align:top}
 th{color:var(--dim);font-size:11px;text-transform:uppercase}
 .bargrid{display:grid;grid-template-columns:repeat(8,1fr);gap:4px}
 .barcell{display:flex;flex-direction:column;align-items:flex-start;
   background:#171a22;padding:5px 7px;text-align:left}
 .barcell.diff{border-color:var(--noi)}
 .barcell.diffaudible{background:#2a2016}
 .barcell.here{background:#1d2a34;border-color:#fff}
 .barcell .bn{font-size:11px;color:var(--dim)}
 .auth-declared{color:var(--tri)}
 .auth-inferred{color:var(--ink)}
 .auth-ambiguous{color:var(--noi)}
 .auth-unavailable{color:var(--dim)}
 .roll{background:#0f1116;border:1px solid var(--line);border-radius:6px;
   padding:8px;margin:8px 0;position:relative}
 .lane{position:relative;height:40px;margin-bottom:4px}
 .lane .name{position:absolute;left:0;top:11px;width:74px;color:var(--dim);
   font-size:11px}
 .lane .bars{position:absolute;left:80px;right:0;top:0;bottom:0;
   background:#131620;border-radius:3px}
 .n{position:absolute;height:7px;border-radius:2px;top:50%;
    transform:translateY(-50%)}
 .n.changed{height:13px;outline:2px solid var(--noi);z-index:3}
 .playhead{position:absolute;top:-3px;bottom:-3px;width:3px;background:#fff;
   box-shadow:0 0 6px 2px rgba(255,255,255,.5);border-radius:2px;z-index:4;
   pointer-events:none;display:none}
 .diffrow.on{background:#232a36}
 .badge{display:inline-block;border-radius:3px;padding:1px 6px;
   font-weight:600;font-size:12px}
 .badge.a{background:var(--p1);color:#10131a}
 .badge.b{background:var(--p2);color:#10131a;border:1px dashed #10131a}
 .panel{border:1px solid var(--line);border-radius:6px;padding:10px 12px;
   margin:8px 0}
 .bad{color:var(--warn)}
 .ok{color:var(--tri)}
 .warn{color:var(--noi)}
</style></head><body>
<header>
  <h1 id="title"></h1>
  <div class="tag" id="subtitle"></div>
</header>
<main>
  <div class="row" id="pick"></div>
  <div id="transport"></div>
  <div id="work"></div>
  <h2>Provenance</h2>
  <div id="provenance"></div>
</main>
<script type="application/json" id="payload">__DATA__</script>
<script>
// A PORTABLE REVIEW PACKAGE. Everything here is the data embedded above and
// the browser's own audio decoder. There is no network request, no external
// asset, no synthesis, and nothing from this page is written into the
// document as HTML: every value that came from a file is placed with
// textContent, because a composer's note is untrusted text (section I.4).
var DATA = JSON.parse(document.getElementById('payload').textContent);
var FPS = 60.0988;
var SWITCH_RAMP = 0.012;
var state = {ctx:null, buffers:{}, sources:{}, gains:{}, active:'a',
             playing:false, offset:0, startedAt:0, raf:0, prepared:false,
             a:0, b:1, channel:'mix', limit:null, sequence:null,
             blind:null, notes:[], switchMode:'immediate',
             difference:-1};

function el(tag, text, cls){
  var node = document.createElement(tag);
  if(text != null) node.textContent = String(text);
  if(cls) node.className = cls;
  return node;
}
function clear(node){ while(node.firstChild) node.removeChild(node.firstChild); }
function rev(i){ return DATA.revisions[i]; }
function sideIndex(side){ return side === 'a' ? state.a : state.b; }
function labelFor(side){
  if(state.blind) return state.blind.map.one === side ? 'Version 1'
                                                      : 'Version 2';
  return side.toUpperCase();
}
function pairFor(){
  var a = rev(state.a).revision_id, b = rev(state.b).revision_id;
  for(var i = 0; i < DATA.pairs.length; i++){
    var p = DATA.pairs[i];
    if((p.a === a && p.b === b) || (p.a === b && p.b === a)) return p;
  }
  return null;
}

// --- audio ------------------------------------------------------------
function bytesOf(base64){
  var binary = atob(base64);
  var out = new Uint8Array(binary.length);
  for(var i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i);
  return out.buffer;
}

function teardown(){
  if(state.raf) cancelAnimationFrame(state.raf);
  state.raf = 0;
  ['a','b'].forEach(function(side){
    var node = state.sources[side];
    if(node){ try{ node.onended = null; node.stop(); }catch(e){}
              try{ node.disconnect(); }catch(e){} }
    state.sources[side] = null;
  });
  state.playing = false;
}

function prepare(){
  teardown();
  if(state.ctx){ try{ state.ctx.close(); }catch(e){} }
  state.ctx = new (window.AudioContext || window.webkitAudioContext)();
  state.prepared = false;
  state.buffers = {};
  var note = document.getElementById('prepnote');
  if(note) note.textContent = 'decoding both candidates\u2026';
  var jobs = ['a','b'].map(function(side){
    var revision = rev(sideIndex(side));
    var asset = revision.audio[state.channel] || revision.audio.mix;
    return state.ctx.decodeAudioData(bytesOf(asset.data)).then(
      function(buffer){ state.buffers[side] = buffer; });
  });
  return Promise.all(jobs).then(function(){
    ['a','b'].forEach(function(side){
      var gain = state.ctx.createGain();
      gain.gain.value = (side === state.active) ? 1 : 0;
      gain.connect(state.ctx.destination);
      state.gains[side] = gain;
    });
    state.prepared = true;
    state.offset = 0;
    draw();
  });
}

function loopWindow(){
  var revision = rev(sideIndex(state.active));
  var cell = revision.grid.cells[(revision.loop_bar || 1) - 1];
  return {start: cell ? cell.first_frame / FPS : 0,
          end: revision.length_frames / FPS};
}

function position(){
  if(!state.prepared) return 0;
  if(!state.playing) return state.offset;
  return state.offset + (state.ctx.currentTime - state.startedAt);
}

function start(offset){
  if(!state.prepared) return;
  teardown();
  if(state.ctx.state === 'suspended') state.ctx.resume();
  var when = state.ctx.currentTime + 0.05;
  state.offset = Math.max(0, offset == null ? state.offset : offset);
  ['a','b'].forEach(function(side){
    var source = state.ctx.createBufferSource();
    source.buffer = state.buffers[side];
    source.connect(state.gains[side]);
    source.start(when, state.offset);   // the same when, the same offset
    state.sources[side] = source;
  });
  state.startedAt = when;
  state.playing = true;
  tick();
  draw();
}

function pause(){
  if(!state.playing) return;
  state.offset = position();
  teardown();
  draw();
}

function stop(){
  state.sequence = null; state.limit = null;
  state.offset = 0;
  teardown();
  draw();
}

function switchTo(side, mode){
  if(!state.prepared) return;
  var target = side || (state.active === 'a' ? 'b' : 'a');
  var when = state.ctx.currentTime;
  if(state.playing && mode && mode !== 'immediate'){
    var revision = rev(sideIndex(state.active));
    var beat = 60 / (revision.tempo_bpm || 120);
    var per = parseInt((revision.time_signature || '4/4').split('/')[0], 10)
              || 4;
    var unit = (mode === 'measure') ? beat * per : beat;
    var here = position();
    when += Math.max(0, Math.ceil((here + 0.001) / unit) * unit - here);
  }
  ['a','b'].forEach(function(which){
    var gain = state.gains[which].gain;
    gain.cancelScheduledValues(when);
    gain.setValueAtTime(gain.value, when);
    gain.linearRampToValueAtTime(which === target ? 1 : 0,
                                 when + SWITCH_RAMP);
  });
  state.active = target;
  draw();
}

function seek(seconds){
  var was = state.playing;
  state.offset = Math.max(0, seconds);
  if(was) start(state.offset); else { teardown(); draw(); }
}

function tick(){
  if(state.raf) cancelAnimationFrame(state.raf);
  var step = function(){
    if(!state.playing){ state.raf = 0; return; }
    paintPosition();
    checkLimit();
    state.raf = requestAnimationFrame(step);
  };
  state.raf = requestAnimationFrame(step);
}

function checkLimit(){
  if(!state.limit || position() < state.limit.to) return;
  var sequence = state.sequence;
  state.limit = null;
  pause();
  if(sequence && sequence.token === (state.sequence || {}).token){
    window.setTimeout(function(){ advance(sequence.token); },
                      sequence.gap * 1000);
  }
}

var seqToken = 0;
function audition(steps, gap){
  var token = ++seqToken;
  state.sequence = {token: token, steps: steps, index: -1,
                    gap: gap == null ? 0.4 : gap};
  advance(token);
}

function advance(token){
  if(!state.sequence || state.sequence.token !== token) return;
  var sequence = state.sequence;
  sequence.index += 1;
  if(sequence.index >= sequence.steps.length){
    state.limit = null; state.sequence = null; pause(); return;
  }
  var step = sequence.steps[sequence.index];
  switchTo(step.side, 'immediate');
  state.limit = {to: step.to};
  start(step.from);
}

function barAt(seconds, side){
  var revision = rev(sideIndex(side || state.active));
  // A position read in the scheduling margin is slightly negative; the bar
  // asked for is still the first one.
  var frame = Math.max(0, seconds) * FPS;
  var found = null;
  for(var i = 0; i < revision.grid.cells.length; i++){
    if(revision.grid.cells[i].first_frame <= frame)
      found = revision.grid.cells[i].bar; else break;
  }
  return found;
}

function frameOfBar(side, bar){
  var revision = rev(sideIndex(side));
  var cell = revision.grid.cells[bar - 1];
  return cell ? cell.first_frame : 0;
}

function paintPosition(){
  var seconds = position();
  var readout = document.getElementById('pos');
  if(readout){
    readout.textContent = state.blind
      ? seconds.toFixed(1) + 's'
      : (seconds.toFixed(2) + 's \u00b7 frame ' + Math.round(seconds*FPS) +
         (barAt(seconds) ? ' \u00b7 bar ' + barAt(seconds) : ''));
  }
  var slider = document.getElementById('seek');
  if(slider && document.activeElement !== slider){
    slider.value = Math.round(seconds * 1000);
  }
  ['a','b'].forEach(function(side){
    var here = barAt(seconds, side);
    var cells = document.querySelectorAll('.barcell[data-side="'+side+'"]');
    for(var i = 0; i < cells.length; i++){
      cells[i].classList.toggle('here',
        parseInt(cells[i].getAttribute('data-bar'), 10) === here);
    }
    // The roll's cursor, on the same clock as the grid's highlight.
    var revision = rev(sideIndex(side));
    var length = revision.roll.length_frames || 1;
    var frame = seconds * FPS;
    var folded = frame;
    if(frame >= length){
      var loopCell = revision.grid.cells[(revision.loop_bar || 1) - 1];
      var loopAt = loopCell ? loopCell.first_frame : 0;
      var span = Math.max(1, length - loopAt);
      folded = loopAt + ((frame - length) % span);
    }
    var heads = document.querySelectorAll('[data-head="'+side+'"]');
    for(var j = 0; j < heads.length; j++){
      heads[j].style.display = 'block';
      heads[j].style.left = Math.max(0, Math.min(100,
        100 * folded / length)) + '%';
    }
  });
}
</script>
<script>
// --- drawing ----------------------------------------------------------
function drawPicker(){
  var host = document.getElementById('pick');
  clear(host);
  if(state.blind){
    host.appendChild(el('span', 'blind listening', 'tag'));
    var leave = el('button', 'Leave blind mode');
    leave.onclick = function(){ state.blind = null; draw(); };
    host.appendChild(leave);
    return;
  }
  ['a','b'].forEach(function(side){
    host.appendChild(el('span', side.toUpperCase(), 'badge ' + side));
    var select = el('select');
    DATA.revisions.forEach(function(revision, index){
      var option = el('option', revision.label + ' \u2014 ' +
                      (revision.title || revision.source_name));
      option.value = String(index);
      if(index === sideIndex(side)) option.selected = true;
      select.appendChild(option);
    });
    select.onchange = function(){
      state[side] = parseInt(select.value, 10);
      prepare();
    };
    host.appendChild(select);
  });
  var channels = el('select');
  var names = ['mix'].concat(Object.keys(rev(state.a).audio)
                             .filter(function(k){ return k !== 'mix'; }));
  names.forEach(function(name){
    var option = el('option', name === 'mix' ? 'full mix' : name + ' only');
    option.value = name;
    if(name === state.channel) option.selected = true;
    channels.appendChild(option);
  });
  channels.onchange = function(){ state.channel = channels.value; prepare(); };
  host.appendChild(el('span', 'listening to', 'tag'));
  host.appendChild(channels);
  var blindButton = el('button', 'Blind test');
  blindButton.onclick = function(){
    state.blind = {map: Math.random() < 0.5 ? {one:'a',two:'b'}
                                            : {one:'b',two:'a'},
                   revealed:false, choice:null, passes:0, notes:''};
    draw();
  };
  host.appendChild(blindButton);
}

function drawTransport(){
  var host = document.getElementById('transport');
  clear(host);
  if(!state.prepared){
    host.appendChild(el('p', 'preparing audio\u2026', 'tag'))
        .setAttribute('id', 'prepnote');
    return;
  }
  var row = el('div', null, 'row');
  var play = el('button', state.playing ? '\u23f8 Pause' : '\u25b6 Play');
  play.id = 'playpause';
  play.onclick = function(){ state.playing ? pause() : start(state.offset); };
  row.appendChild(play);
  var stopButton = el('button', '\u25a0 Stop');
  stopButton.onclick = stop;
  row.appendChild(stopButton);
  var restart = el('button', '\u21ba Restart');
  restart.onclick = function(){ start(0); };
  row.appendChild(restart);
  row.appendChild(el('span', '|', 'tag'));
  ['a','b'].forEach(function(side){
    var button = el('button', labelFor(side),
                    state.active === side ? 'on' : '');
    button.onclick = function(){ switchTo(side, 'immediate'); };
    row.appendChild(button);
  });
  var swap = el('button', '\u21c4 Switch');
  swap.onclick = function(){ switchTo(null, state.switchMode); };
  row.appendChild(swap);
  row.appendChild(el('span', 'at', 'tag'));
  var when = el('select');
  [['immediate','immediately'],['beat','the next beat'],
   ['measure','the next measure']].forEach(function(pair){
    var option = el('option', pair[1]);
    option.value = pair[0];
    if(pair[0] === state.switchMode) option.selected = true;
    when.appendChild(option);
  });
  when.onchange = function(){ state.switchMode = when.value; };
  row.appendChild(when);
  row.appendChild(el('span', '', 'tag')).setAttribute('id', 'pos');
  host.appendChild(row);
  var seekRow = el('div', null, 'row');
  var slider = document.createElement('input');
  slider.type = 'range'; slider.id = 'seek'; slider.min = '0';
  slider.max = String(Math.round(loopWindow().end * 1000));
  slider.value = String(Math.round(position() * 1000));
  slider.style.flex = '1';
  slider.oninput = function(){ seek(parseInt(slider.value, 10) / 1000); };
  seekRow.appendChild(slider);
  host.appendChild(seekRow);
  var note = el('p', 'Both candidates are decoded once and played on one '
    + 'clock with one of them muted, so the position is the same in both and '
    + 'cannot drift. A ' + (SWITCH_RAMP*1000) + ' ms gain ramp at the '
    + 'crossover prevents a click; it is part of this player only.', 'tag');
  host.appendChild(note);
}
</script>
<script>
// WHICH BARS ARE MARKED DEPENDS ON WHICH PAIR IS SELECTED. The grids carry no
// marks of their own; these two functions derive them from the selected
// pair's differences every time the selection changes, so switching the pair
// moves the marks with it.
function markedBars(side){
  var pair = pairFor();
  var marks = {};
  if(!pair) return marks;
  var forward = pair.a === rev(sideIndex('a')).revision_id;
  var mine = (side === 'a') === forward ? 'bar_a' : 'bar_b';
  pair.differences.forEach(function(difference){
    var bar = difference[mine];
    if(bar == null) return;
    var entry = marks[bar] || (marks[bar] = {count: 0, audible: 0,
                                            categories: {}, channels: {},
                                            notes: []});
    entry.count += 1;
    if(difference.audible) entry.audible += 1;
    entry.categories[difference.category] = true;
    if(difference.channel) entry.channels[difference.channel] = true;
    entry.notes.push(difference);
  });
  return marks;
}

// WHICH NOTES ARE OUTLINED, EXACTLY. An earlier form of this function added a
// wildcard key per bar as well as the exact one, so every note in a bar that
// contained a difference was outlined -- eleven differences produced
// thirty-seven outlines, most of them on notes nobody had touched. An outline
// that is right about the bar and wrong about the note is worse than none: it
// tells a reader to listen for a change where there is not one.
//
// So the key is (channel, bar, beat) and nothing else, and WHICH SIDE carries
// the outline depends on the category:
//
//   added note      exists on one side only -- outline there, nothing opposite
//   removed note    the same, the other way round
//   everything else the note exists on both sides at the same offset, so both
//
// A difference with no beat -- a rhythmic-structure finding about a whole
// bar, an altered harmony, a loop or a section -- marks NO note. The grid
// cell already carries it, and there is no single note to point at.
function changedNotes(side){
  var pair = pairFor();
  var keys = {};
  if(!pair) return keys;
  var forward = pair.a === rev(sideIndex('a')).revision_id;
  // Which of the stored pair's sides this display side is.
  var stored = (side === 'a') === forward ? 'a' : 'b';
  var barField = stored === 'a' ? 'bar_a' : 'bar_b';
  pair.differences.forEach(function(difference){
    if(!difference.channel) return;
    if(difference.beat == null) return;          // no note to point at
    var bar = difference[barField];
    if(bar == null) return;
    // An addition exists only on the stored pair's B side; a removal only on
    // its A side. Reporting either on the side that does not have the note
    // would outline a note that is not there.
    if(difference.category === 'added note' && stored !== 'b') return;
    if(difference.category === 'removed note' && stored !== 'a') return;
    var key = difference.channel + '|' + bar + '|' + difference.beat;
    var mine = stored === 'a' ? difference.left : difference.right;
    var theirs = stored === 'a' ? difference.right : difference.left;
    var existing = keys[key];
    if(existing){
      // Two findings about one note -- a changed pitch and the changed bass
      // movement it also is -- share an outline and both are named.
      existing.categories.push(difference.category);
      return;
    }
    keys[key] = {
      categories: [difference.category],
      bar: bar,
      beat: difference.beat,
      channel: difference.channel,
      mine: mine,
      theirs: theirs,
    };
  });
  return keys;
}

function drawRoll(side){
  var revision = rev(sideIndex(side));
  var roll = revision.roll;
  var marks = changedNotes(side);
  var wrap = el('div', null, 'roll');
  var length = roll.length_frames || 1;
  var lanes = ['pulse1','pulse2','triangle','noise'];
  lanes.forEach(function(channel){
    var notes = roll.lanes[channel];
    if(!notes) return;
    var lane = el('div', null, 'lane');
    lane.appendChild(el('div', channel === 'pulse1' ? 'Pulse 1'
      : channel === 'pulse2' ? 'Pulse 2'
      : channel === 'triangle' ? 'Triangle' : 'Noise', 'name'));
    var bars = el('div', null, 'bars');
    var lowest = roll.lowest, highest = roll.highest;
    notes.forEach(function(note){
      var box = el('div', null, 'n');
      box.style.left = (100 * note.frame / length) + '%';
      box.style.width = Math.max(0.25, 100 * note.frames / length) + '%';
      box.style.background = channel === 'pulse1' ? 'var(--p1)'
        : channel === 'pulse2' ? 'var(--p2)'
        : channel === 'triangle' ? 'var(--tri)' : 'var(--noi)';
      if(channel === 'noise'){ box.style.top = '50%'; }
      else if(highest > lowest){
        box.style.top = (7 + 26 * (1 - (note.midi - lowest) /
                                   (highest - lowest))) + 'px';
        box.style.transform = 'none';
      }
      var hit = marks[channel + '|' + note.bar + '|' + note.beat];
      if(hit){
        box.classList.add('changed');
        // DIRECTION-AWARE: this side's value first, whichever candidate is
        // selected into this side.
        box.title = labelFor(side) + ' bar ' + note.bar + ' beat ' +
          note.beat + ': ' + hit.categories.join(', ') + ' \u2014 ' +
          hit.mine + ' \u2192 ' + hit.theirs +
          ' (' + labelFor(side === 'a' ? 'b' : 'a') + ')';
      } else {
        box.title = 'bar ' + note.bar + ' beat ' + note.beat +
          (note.midi != null ? ' \u00b7 MIDI ' + note.midi : '');
      }
      bars.appendChild(box);
    });
    var head = el('div', null, 'playhead');
    head.setAttribute('data-head', side);
    bars.appendChild(head);
    lane.appendChild(bars);
    wrap.appendChild(lane);
  });
  wrap.appendChild(el('div', 'changed notes are outlined; the line follows '
    + 'what is playing', 'tag'));
  return wrap;
}

function drawGrid(side){
  var revision = rev(sideIndex(side));
  var wrap = el('div');
  var marks = markedBars(side);
  var groups = [];
  var current = null;
  revision.grid.cells.forEach(function(cell){
    var key = cell.membership + '|' + (cell.section || '');
    if(!current || current.key !== key){
      current = {key: key, membership: cell.membership,
                 section: cell.section, cells: []};
      groups.push(current);
    }
    current.cells.push(cell);
  });
  groups.forEach(function(group){
    wrap.appendChild(el('div', (group.membership === 'introduction'
      ? 'INTRODUCTION' : 'REPEATING BODY') +
      (group.section ? ' \u00b7 section ' + group.section : ''), 'tag'));
    var grid = el('div', null, 'bargrid');
    group.cells.forEach(function(cell){
      var mark = marks[cell.bar];
      var button = el('button', null, 'barcell' +
        (mark ? ' diff' : '') + (mark && mark.audible ? ' diffaudible' : ''));
      button.setAttribute('data-side', side);
      button.setAttribute('data-bar', String(cell.bar));
      button.appendChild(el('span', (cell.bar < 10 ? '0' : '') + cell.bar +
        (mark ? ' \u25c6' : ''), 'bn'));
      button.appendChild(el('span', cell.chord || '\u2014',
        'auth-' + cell.authority));
      button.title = 'bar ' + cell.bar + ', ' + cell.membership + ', ' +
        (cell.chord ? cell.chord + ' (' + cell.authority + ')'
                    : 'no chord reading') +
        (mark ? String.fromCharCode(10) + mark.notes.map(function(d){
          return d.category + ': ' + d.left + ' \u2192 ' + d.right +
            (d.channel ? ' (' + d.channel + ')' : ''); }).join(
              String.fromCharCode(10)) : '');
      button.onclick = function(){
        switchTo(side, 'immediate');
        start(frameOfBar(side, cell.bar) / FPS);
      };
      grid.appendChild(button);
    });
    wrap.appendChild(grid);
  });
  return wrap;
}

function audibleDifferences(){
  var pair = pairFor();
  return pair ? pair.differences.filter(function(d){ return d.audible; }) : [];
}

function goToDifference(index){
  var rows = audibleDifferences();
  if(!rows.length) return;
  state.difference = ((index % rows.length) + rows.length) % rows.length;
  var difference = rows[state.difference];
  var forward = pairFor().a === rev(state.a).revision_id;
  var barA = forward ? difference.bar_a : difference.bar_b;
  var barB = forward ? difference.bar_b : difference.bar_a;
  var side = barA != null ? 'a' : 'b';
  var bar = barA != null ? barA : barB;
  var others = document.querySelectorAll('.diffrow');
  for(var i = 0; i < others.length; i++){
    others[i].classList.toggle('on',
      parseInt(others[i].getAttribute('data-diff'), 10) === state.difference);
  }
  if(bar != null){
    switchTo(side, 'immediate');
    start(frameOfBar(side, bar) / FPS);
  }
}

function hearDifference(difference){
  var forward = pairFor().a === rev(state.a).revision_id;
  var barA = forward ? difference.bar_a : difference.bar_b;
  var barB = forward ? difference.bar_b : difference.bar_a;
  var revisionA = rev(state.a), revisionB = rev(state.b);
  var pre = 2 * (60 / (revisionA.tempo_bpm || 120));
  var steps = [];
  if(barA != null){
    var startA = frameOfBar('a', barA) / FPS;
    var nextA = frameOfBar('a', Math.min(barA + 1, revisionA.bars)) / FPS;
    steps.push({side: 'a', from: Math.max(0, startA - pre),
                to: nextA + pre});
  }
  if(barB != null){
    var startB = frameOfBar('b', barB) / FPS;
    var nextB = frameOfBar('b', Math.min(barB + 1, revisionB.bars)) / FPS;
    steps.push({side: 'b', from: Math.max(0, startB - pre),
                to: nextB + pre});
  }
  if(steps.length) audition(steps, 0.4);
}

function drawDifferences(){
  var pair = pairFor();
  var wrap = el('div');
  if(!pair){
    wrap.appendChild(el('p', 'This pair was not compared when the package '
      + 'was built: the comparison is against the first candidate.', 'tag'));
    return wrap;
  }
  var rows = audibleDifferences();
  if(!rows.length){
    wrap.appendChild(el('p', 'No audible musical differences at this '
      + 'alignment.', 'ok'));
    return wrap;
  }
  var nav = el('div', null, 'row');
  var previous = el('button', '\u25c0 previous difference');
  previous.id = 'prevdiff';
  previous.onclick = function(){ goToDifference(state.difference - 1); };
  var next = el('button', 'next difference \u25b6');
  next.id = 'nextdiff';
  next.onclick = function(){ goToDifference(state.difference + 1); };
  nav.appendChild(previous);
  nav.appendChild(next);
  nav.appendChild(el('span', rows.length + ' audible difference(s) between '
    + labelFor('a') + ' and ' + labelFor('b') + ' \u00b7 keys , and .',
    'tag'));
  wrap.appendChild(nav);
  var table = el('table');
  var head = el('tr');
  ['Location','Channel','Category',
   (state.blind ? 'Version 1' : labelFor('a')),
   (state.blind ? 'Version 2' : labelFor('b')), ''].forEach(function(name){
    head.appendChild(el('th', name));
  });
  table.appendChild(head);
  var forward = pair.a === rev(state.a).revision_id;
  rows.forEach(function(difference, index){
    var tr = el('tr', null, 'diffrow' +
      (index === state.difference ? ' on' : ''));
    tr.setAttribute('data-diff', String(index));
    var barA = forward ? difference.bar_a : difference.bar_b;
    var barB = forward ? difference.bar_b : difference.bar_a;
    var where = (barA != null && barB != null && barA !== barB)
      ? ('bar ' + barA + ' / ' + barB)
      : ('bar ' + (barA != null ? barA : barB));
    if(difference.beat != null) where += ' beat ' + difference.beat;
    // THE NOTES THEMSELVES, both ways round. `left` and `right` are stated
    // for the pair as it was computed; when the selection is reversed the
    // columns are swapped so that the column headed with a candidate's label
    // always holds that candidate's note.
    var leftValue = forward ? difference.left : difference.right;
    var rightValue = forward ? difference.right : difference.left;
    [where, difference.channel || '\u2014', difference.category,
     leftValue + '', rightValue + ''].forEach(function(value){
      tr.appendChild(el('td', value));
    });
    var cell = el('td');
    var button = el('button', 'Hear it');
    button.onclick = function(){ state.difference = index;
                                 hearDifference(difference); };
    cell.appendChild(button);
    tr.appendChild(cell);
    table.appendChild(tr);
  });
  wrap.appendChild(table);
  (pair.source_modifications || []).filter(function(e){
    return e.heard_in_bars > 1; }).forEach(function(edit){
    wrap.appendChild(el('div', edit.side.toUpperCase() + ' line ' + edit.line +
      ' in pattern ' + edit.pattern + ' \u2014 heard in bars ' +
      edit.occurrences.join(', '), 'tag'));
  });
  wrap.appendChild(el('p', pair.note, 'tag'));
  return wrap;
}

function drawNotes(side){
  var revision = rev(sideIndex(side));
  var notes = revision.notes || {};
  var wrap = el('div', null, 'panel');
  if(!notes.present){
    wrap.appendChild(el('p', 'No revision notes accompany this candidate.',
                        'tag'));
    return wrap;
  }
  var head = el('div', null, 'row');
  head.appendChild(el('span', labelFor(side), 'badge ' + side));
  head.appendChild(el('span', 'revision ' + (notes.revision_id || ''), 'tag'));
  head.appendChild(el('span', notes.status || '', 'tag'));
  var fresh = notes.freshness || {};
  head.appendChild(el('span', fresh.state || '',
    fresh.state === 'current' ? 'ok' : 'warn'));
  wrap.appendChild(head);
  if(fresh.because) wrap.appendChild(el('div', fresh.because, 'tag'));
  if(fresh.identity_note)
    wrap.appendChild(el('div', fresh.identity_note, 'bad'));
  var reconciliation = notes.reconciliation || {};
  var table = el('table');
  var header = el('tr');
  ['Bar','Channel','The composer says','Intent','Found'].forEach(
    function(name){ header.appendChild(el('th', name)); });
  table.appendChild(header);
  (reconciliation.corroborated || []).forEach(function(entry){
    var tr = el('tr');
    [entry.bar, entry.channel || '\u2014', entry.description,
     entry.intent || ''].forEach(function(v){ tr.appendChild(el('td', v)); });
    tr.appendChild(el('td', entry.detected.length + ' difference(s) here',
                      'ok'));
    table.appendChild(tr);
  });
  (reconciliation.undetected || []).forEach(function(entry){
    var tr = el('tr');
    [entry.bar, entry.channel || '\u2014', entry.description,
     entry.intent || ''].forEach(function(v){ tr.appendChild(el('td', v)); });
    tr.appendChild(el('td', 'not found by the comparison', 'warn'));
    table.appendChild(tr);
  });
  wrap.appendChild(table);
  if(reconciliation.note) wrap.appendChild(el('p', reconciliation.note,
                                              'tag'));
  return wrap;
}

function drawBlind(){
  var wrap = el('div');
  var blind = state.blind;
  wrap.appendChild(el('p', 'Two versions, assigned at random. Filenames, '
    + 'titles, revision notes, status, verdicts and every measurement are '
    + 'hidden until you reveal. Neither is altered in tempo or pitch.',
    'tag'));
  var row = el('div', null, 'row');
  row.appendChild(el('span', 'I prefer', 'tag'));
  ['Version 1','Version 2','no meaningful preference',
   'another listening pass'].forEach(function(choice){
    var button = el('button', choice, blind.choice === choice ? 'on' : '');
    button.onclick = function(){ blind.choice = choice; draw(); };
    row.appendChild(button);
  });
  wrap.appendChild(row);
  var notesRow = el('div', null, 'row');
  var input = document.createElement('input');
  input.id = 'blindnotes';
  input.placeholder = 'listening notes, written before anything is revealed';
  input.value = blind.notes || '';
  input.style.flex = '1';
  input.onchange = function(){ blind.notes = input.value; };
  notesRow.appendChild(input);
  var reveal = el('button', 'Reveal identities');
  reveal.disabled = !blind.choice;
  reveal.onclick = function(){ blind.notes = input.value;
                               blind.revealed = true; draw(); };
  notesRow.appendChild(reveal);
  wrap.appendChild(notesRow);
  if(blind.revealed){
    var panel = el('div', null, 'panel');
    ['one','two'].forEach(function(label){
      var side = blind.map[label];
      var revision = rev(sideIndex(side));
      var line = el('div', null, 'row');
      line.appendChild(el('span', label === 'one' ? 'Version 1 was'
                                                  : 'Version 2 was', 'tag'));
      line.appendChild(el('span', side.toUpperCase(), 'badge ' + side));
      line.appendChild(el('span', revision.title || revision.source_name));
      panel.appendChild(line);
    });
    panel.appendChild(el('div', 'You preferred ' + blind.choice));
    if(blind.notes) panel.appendChild(el('div', 'Your notes: ' + blind.notes,
                                         'tag'));
    panel.appendChild(el('p', 'A preference is a preference. It is not an '
      + 'objective quality score, and nothing here converts it into one.',
      'tag'));
    var keep = el('button', 'Add this to my observations');
    keep.onclick = function(){
      state.notes.push({kind:'observation', bar:null,
        side: blind.choice === 'Version 1' ? blind.map.one
            : blind.choice === 'Version 2' ? blind.map.two : '',
        text: 'Blind listening: ' + blind.choice +
              (blind.notes ? ' \u2014 ' + blind.notes : '') +
              '. A preference, not a quality score.'});
      state.blind = null;
      draw();
    };
    panel.appendChild(keep);
    wrap.appendChild(panel);
  }
  return wrap;
}

function drawObservations(){
  var wrap = el('div');
  var row = el('div', null, 'row');
  var kind = el('select');
  ['observation','preferred passage','requested refinement',
   'undecided'].forEach(function(name){
    var option = el('option', name); option.value = name;
    kind.appendChild(option);
  });
  var bar = document.createElement('input');
  bar.type = 'number'; bar.min = '1'; bar.placeholder = 'bar';
  bar.style.width = '74px';
  var text = document.createElement('input');
  text.placeholder = 'what you heard, in your own words';
  text.style.flex = '1';
  var add = el('button', 'Add');
  add.onclick = function(){
    if(!text.value.trim()) return;
    state.notes.push({kind: kind.value,
                      bar: parseInt(bar.value, 10) || null,
                      side: state.active,
                      text: text.value.trim()});
    text.value = '';
    draw();
  };
  [kind, bar, text, add].forEach(function(node){ row.appendChild(node); });
  wrap.appendChild(row);
  if(state.notes.length){
    var table = el('table');
    var header = el('tr');
    ['Kind','Bar','Side','Note',''].forEach(function(name){
      header.appendChild(el('th', name)); });
    table.appendChild(header);
    state.notes.forEach(function(entry, index){
      var tr = el('tr');
      [entry.kind, entry.bar || '\u2014',
       state.blind ? '\u2014' : (entry.side || '').toUpperCase(),
       entry.text].forEach(function(v){ tr.appendChild(el('td', v)); });
      var cell = el('td');
      var remove = el('button', 'remove');
      remove.onclick = function(){ state.notes.splice(index, 1); draw(); };
      cell.appendChild(remove);
      tr.appendChild(cell);
      table.appendChild(tr);
    });
    wrap.appendChild(table);
  }
  var exportRow = el('div', null, 'row');
  var save = el('button', 'Export observations (JSON)');
  save.onclick = function(){
    var record = {
      schema_version: 1, kind: 'executive_review_record',
      group_id: DATA.group_id, recorded: new Date().toISOString().slice(0,10),
      package_generated: DATA.generated, profile: DATA.profile,
      revisions: DATA.revisions.map(function(r){
        return {label: r.label, title: r.title, asset_id: r.asset_id,
                source_name: r.source_name,
                source_sha256: r.identities.source_sha256}; }),
      compared: {a: rev(state.a).revision_id, b: rev(state.b).revision_id},
      entries: state.notes,
      note: 'An artistic judgement, recorded for return to the Music ' +
            'Composition Agent. Not an objective quality score; nothing ' +
            'combines passages or generates an arrangement from it.'
    };
    var blob = new Blob([JSON.stringify(record, null, 2)],
                        {type:'application/json'});
    var url = URL.createObjectURL(blob);
    var link = document.createElement('a');
    link.href = url;
    link.download = (DATA.group_id || 'review') + '_observations.json';
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(function(){ URL.revokeObjectURL(url); }, 10000);
  };
  exportRow.appendChild(save);
  wrap.appendChild(exportRow);
  return wrap;
}

function drawProvenance(){
  var host = document.getElementById('provenance');
  clear(host);
  if(state.blind){
    host.appendChild(el('p', 'hidden while blind listening is on', 'tag'));
    return;
  }
  var cards = el('div', null, 'cards');
  [['Profile', DATA.profile], ['Built', DATA.generated],
   ['Audio', (DATA.audio_bytes/1048576).toFixed(1) + ' MB'],
   ['Loops rendered', String(DATA.loops)]].forEach(function(pair){
    var card = el('div', null, 'card');
    card.appendChild(el('div', pair[0], 'k'));
    card.appendChild(el('div', pair[1], 'v'));
    cards.appendChild(card);
  });
  host.appendChild(cards);
  host.appendChild(el('p', DATA.profile_note, 'tag'));
  host.appendChild(el('p', DATA.provenance, 'tag'));
  host.appendChild(el('p', DATA.isolation_note, 'tag'));
  host.appendChild(el('p', DATA.audio_disclosure, 'tag'));
  var table = el('table');
  var header = el('tr');
  ['Candidate','Asset','Source SHA-256','Compiled SHA-256','Bytes',
   'Audio'].forEach(function(name){ header.appendChild(el('th', name)); });
  table.appendChild(header);
  DATA.revisions.forEach(function(revision){
    var tr = el('tr');
    [revision.label + ' \u2014 ' + revision.source_name,
     revision.asset_id,
     revision.identities.source_sha256.slice(0, 16) + '\u2026',
     revision.identities.compiled_sha256.slice(0, 16) + '\u2026',
     String(revision.identities.compiled_bytes),
     revision.audio.mix.codec].forEach(function(value){
      tr.appendChild(el('td', value));
    });
    table.appendChild(tr);
  });
  host.appendChild(table);
}

function draw(){
  document.getElementById('title').textContent =
    state.blind ? 'Blind listening' : (DATA.title || DATA.group_id);
  document.getElementById('subtitle').textContent = state.blind
    ? 'two versions, identities concealed'
    : (DATA.revisions.length + ' candidate(s) \u00b7 ' + DATA.group_id +
       ' \u00b7 ' + DATA.profile + ' profile \u00b7 audio rendered by the ' +
       'qualified emulator backend');
  drawPicker();
  drawTransport();
  var work = document.getElementById('work');
  clear(work);
  if(state.blind){
    work.appendChild(drawBlind());
    work.appendChild(el('h2', 'My observations'));
    work.appendChild(drawObservations());
    drawProvenance();
    paintPosition();
    return;
  }
  var pair = pairFor();
  if(pair){
    var cards = el('div', null, 'cards');
    [['Alignment', pair.alignment.mode + (pair.alignment.shift_bars
        ? ' ' + (pair.alignment.shift_bars > 0 ? '+' : '') +
          pair.alignment.shift_bars + ' bar(s)' : ''),
      'confidence ' + pair.alignment.confidence],
     ['Bars paired', pair.alignment.identical_bars + ' identical of ' +
        pair.alignment.pairs.length,
      pair.alignment.only_in_a.length + ' only in A \u00b7 ' +
        pair.alignment.only_in_b.length + ' only in B'],
     ['Musical differences',
      String(pair.differences.filter(function(d){ return d.audible; }).length),
      pair.totals.differences + ' including non-audible']
    ].forEach(function(row){
      var card = el('div', null, 'card');
      card.appendChild(el('div', row[0], 'k'));
      card.appendChild(el('div', row[1], 'v'));
      card.appendChild(el('div', row[2], 'tag'));
      cards.appendChild(card);
    });
    work.appendChild(cards);
    (pair.alignment.evidence || []).forEach(function(line){
      work.appendChild(el('div', '\u2013 ' + line, 'tag'));
    });
  }
  ['a','b'].forEach(function(side){
    var revision = rev(sideIndex(side));
    var heading = el('h2');
    heading.appendChild(el('span', side.toUpperCase(), 'badge ' + side));
    heading.appendChild(el('span', ' ' + (revision.title ||
                                          revision.source_name)));
    work.appendChild(heading);
    work.appendChild(drawGrid(side));
    work.appendChild(drawRoll(side));
  });
  work.appendChild(el('p', rev(state.a).grid.note, 'tag'));
  work.appendChild(el('h2', 'Musical differences'));
  work.appendChild(drawDifferences());
  work.appendChild(el('h2', 'Composer revision notes'));
  work.appendChild(drawNotes('a'));
  work.appendChild(drawNotes('b'));
  work.appendChild(el('h2', 'My observations'));
  work.appendChild(drawObservations());
  drawProvenance();
  paintPosition();
}

window.nmtPackage = function(){
  return {prepared: state.prepared, playing: state.playing,
          active: state.active, position: position(),
          a: rev(state.a).revision_id, b: rev(state.b).revision_id,
          channel: state.channel, bar: barAt(position()),
          limit: state.limit ? state.limit.to : null,
          sequence: state.sequence ? state.sequence.index : null,
          blind: state.blind ? {enabled: true, revealed: state.blind.revealed,
                                choice: state.blind.choice} : {enabled: false},
          observations: state.notes.length,
          pairings: DATA.pairs.length,
          pair: (function(){ var p = pairFor();
            return p ? {a: p.a, b: p.b,
                        audible: p.differences.filter(function(d){
                          return d.audible; }).length,
                        shift: p.alignment.shift_bars} : null; })(),
          difference: state.difference,
          markedBars: Object.keys(markedBars('a')).length,
          changedNotes: document.querySelectorAll('.n.changed').length,
          outlined: (function(){
            var out = {a: [], b: []};
            ['a','b'].forEach(function(side){
              var marks = changedNotes(side);
              Object.keys(marks).sort().forEach(function(key){
                out[side].push(key);
              });
            });
            return out;
          })(),
          heads: document.querySelectorAll('.playhead').length,
          liveSources: ['a','b'].filter(function(k){
            return !!state.sources[k]; }).length,
          gains: state.gains.a ? {a: state.gains.a.gain.value,
                                  b: state.gains.b.gain.value} : null};
};

// Keys, ignored while typing (section B.3's rule, which applies here too).
window.addEventListener('keydown', function(event){
  var typing = function(node){
    var tag = (node && node.tagName || '').toLowerCase();
    return tag === 'input' || tag === 'select' || tag === 'textarea' ||
           (node && node.isContentEditable);
  };
  if(typing(event.target) || typing(document.activeElement)) return;
  if(event.metaKey || event.ctrlKey || event.altKey) return;
  var key = event.key.toLowerCase();
  if(key === ' '){ event.preventDefault();
                   state.playing ? pause() : start(state.offset); }
  else if(key === 'x'){ switchTo(null, state.switchMode); }
  else if(key === 'a'){ switchTo('a', 'immediate'); }
  else if(key === 'b'){ switchTo('b', 'immediate'); }
  else if(key === 's'){ stop(); }
  else if(key === ','){ goToDifference(state.difference - 1); }
  else if(key === '.'){ goToDifference(state.difference + 1); }
});

window.addEventListener('beforeunload', function(){ teardown(); });
draw();
prepare();
</script>
</body></html>
"""


def render_html(data, title=None):
    """The package, as one self-contained document."""
    payload = json.dumps(data, separators=(",", ":"))
    # The one sequence that could end the JSON block early. Replacing it is
    # enough: nothing else in a JSON string can close a script element.
    payload = payload.replace("</", "<" + chr(92) + "/")
    heading = title or data.get("title") or data.get("group_id") or "Review"
    html = PAGE.replace("__DATA__", payload)
    return html.replace("__TITLE__", _escape(heading))


def _escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def write(sources, out, profile=STANDARD, loops=2, title=None, group_id=None,
          labels=None, mode=None):
    """Build and write one portable review package. Returns a report."""
    data = build(sources, profile=profile, loops=loops, title=title,
                 group_id=group_id, labels=labels, mode=mode)
    html = render_html(data, title=title)
    target = pathlib.Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    return {
        "path": target.as_posix(),
        "bytes": target.stat().st_size,
        "megabytes": round(target.stat().st_size / 1048576, 2),
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "profile": profile,
        "profile_note": PROFILE_NOTES[profile],
        "revisions": [{"label": r["label"], "source": r["source_name"],
                       "asset_id": r["asset_id"],
                       "audio": {k: {"codec": v["codec"], "bytes": v["bytes"]}
                                 for k, v in r["audio"].items()}}
                      for r in data["revisions"]],
        "pairs": [{"a": p["a"], "b": p["b"],
                   "audible": sum(1 for d in p["differences"] if d["audible"]),
                   "alignment": p["alignment"]["mode"],
                   "shift_bars": p["alignment"]["shift_bars"]}
                  for p in data["pairs"]],
        "audio_bytes": data["audio_bytes"],
        "built_in_seconds": data["built_in_seconds"],
        "offline": ("no external reference of any kind: the audio is decoded "
                    "from base64 in the page and there is no script, style, "
                    "font or image loaded from anywhere"),
    }
