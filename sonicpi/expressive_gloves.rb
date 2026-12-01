# expressive_gloves.rb — the two synth gloves as a playable instrument.
# Needs expressive_bridge.py running. Press Stop before Run.
#
#   Moving         a singing voice per hand swells in and out (left hand low, right hand high)
#   Palm up/down   the voice opens and brightens, or closes and darkens
#   Raising hand   everything that hand plays moves up an octave (lowering: down)
#   Twisting wrist bell runs ripple up or down the chord, faster the faster you twist
#   Smooth flick   a long, singing note
#   Jerky flick    a sharp, plucked spark
#   Flick up/down  walks up or down through the chord
#   Both together  the whole chord blooms, with a bell on top
#   Coming to rest a soft sigh, a chord tone that fades out

use_debug false   # less logging = more time for music

CHORDS = (ring chord(:D4, :major), chord(:G4, :major),
          chord(:B3, :minor), chord(:A3, :major))

live_loop :progression, auto_cue: false do
  set :chord, CHORDS.tick
  sleep 8
end


# ---------------------------------------------------------------------
# 1. Singing voices: one per hand, shaped continuously by the movement
# ---------------------------------------------------------------------
define :voice_listener do |gid, voice, voice_index, octave|
  live_loop "glove#{gid}".to_sym, auto_cue: false,
    init: { amp: -1.0, cut: -1.0, note: -1, tw: 9.0, reg: 9, en: -1.0 } do |st|
    use_real_time
    energy, roll, twist, grit, reg = sync "/osc*/glove/#{gid}"

    notes = get[:chord] || chord(:D4, :major)
    target_note = notes[voice_index] + octave + 12 * reg
    target_amp = (energy ** 1.3) * 0.9
    target_cut = 60 + (roll + 1) * 26          # palm down 60 ... palm up 112

    amp_s, cut_s, note_s = st[:amp], st[:cut], st[:note]
    if (target_amp - amp_s).abs > 0.02 || (target_cut - cut_s).abs > 2 || target_note != note_s
      control voice, amp: target_amp, cutoff: target_cut, note: target_note
      amp_s, cut_s, note_s = target_amp, target_cut, target_note
    end

    # Share what the other loops need, but only when it has changed
    tw_s, reg_s, en_s = st[:tw], st[:reg], st[:en]
    if (twist - tw_s).abs > 0.05 || reg != reg_s || (energy - en_s).abs > 0.05
      set "twist#{gid}".to_sym, twist
      set "reg#{gid}".to_sym, reg
      set "energy#{gid}".to_sym, energy
      tw_s, reg_s, en_s = twist, reg, energy
    end

    { amp: amp_s, cut: cut_s, note: note_s, tw: tw_s, reg: reg_s, en: en_s }
  end
end

with_fx :reverb, room: 0.85, mix: 0.55 do
  with_fx :echo, phase: 0.375, decay: 3, mix: 0.18 do
    left = synth :blade, note: :d3, sustain: 100000, amp: 0, pan: -0.55,
      amp_slide: 0.25, cutoff: 70, cutoff_slide: 0.3, note_slide: 1.2,
      vibrato_rate: 5, vibrato_depth: 0.12
    right = synth :blade, note: :fs4, sustain: 100000, amp: 0, pan: 0.55,
      amp_slide: 0.25, cutoff: 70, cutoff_slide: 0.3, note_slide: 1.2,
      vibrato_rate: 5.5, vibrato_depth: 0.12

    voice_listener 1, left, 0, -12     # left hand: the root, an octave down
    voice_listener 2, right, 1, 0      # right hand: the third
  end
end


# ---------------------------------------------------------------------
# 2. Twist the wrist: bell runs up or down the chord
# ---------------------------------------------------------------------
define :twist_runs do |gid, pan|
  live_loop "runs#{gid}".to_sym, auto_cue: false do
    tw = get["twist#{gid}".to_sym] || 0.0
    if tw.abs > 0.25
      reg = get["reg#{gid}".to_sym] || 0
      en = get["energy#{gid}".to_sym] || 0.0
      notes = (get[:chord] || chord(:D4, :major)).to_a
      run = (notes + notes.map { |n| n + 12 }).ring
      step = tw > 0 ? 1 : -1
      synth :pretty_bell, note: run.tick("run#{gid}".to_sym, step: step) + 12 * reg,
        amp: 0.12 + 0.3 * tw.abs + 0.15 * en, release: 0.7, pan: pan
      sleep 0.3 - 0.22 * tw.abs                # faster twist, faster run
    else
      sleep 0.05
    end
  end
end

with_fx :reverb, room: 0.7, mix: 0.45 do
  twist_runs 1, -0.6
  twist_runs 2, 0.6
end


# ---------------------------------------------------------------------
# 3. Flicks: smooth ones sing, jerky ones spark, both together bloom
# ---------------------------------------------------------------------
with_fx :reverb, mix: 0.6, room: 0.8 do
  live_loop :flicks, auto_cue: false do
    use_real_time
    id, strength, direction, grit, reg = sync "/osc*/flick"
    notes = get[:chord] || chord(:D4, :major)
    pan = id == 1 ? -0.5 : 0.5

    set :t1, vt if id == 1
    set :t2, vt if id == 2
    other = (id == 1) ? (get[:t2] || -10) : (get[:t1] || -10)

    if vt - other < 0.3
      # Both hands together: the whole chord blooms, with a bell on top
      synth :hollow, notes: notes, attack: 0.05, release: 5, amp: 1.2
      synth :hollow, notes: notes.map { |n| n - 12 }, attack: 0.3, release: 6, amp: 0.6
      synth :pretty_bell, note: notes[0] + 24, release: 3, amp: 0.4
    else
      base = id == 1 ? 0 : 12
      note = notes.tick("flick#{id}".to_sym, step: direction) + base + 12 * reg
      if grit > 0.45
        # Jerky: a sharp, plucked spark
        synth :pluck, note: note, amp: 0.6 + strength, release: 0.5, pan: pan
        synth :fm, note: note + 12, amp: 0.25 * strength, divisor: 3, depth: 2,
          attack: 0.001, release: 0.25, pan: pan
      else
        # Smooth: a long, singing note
        synth :hollow, note: note, attack: 0.15, release: 3, amp: strength * 2, pan: pan
        synth :pretty_bell, note: note + 12, release: 2, amp: 0.15 * strength, pan: pan
      end
    end
  end
end


# ---------------------------------------------------------------------
# 4. Coming to rest: a soft sigh
# ---------------------------------------------------------------------
with_fx :reverb, room: 0.95, mix: 0.7 do
  live_loop :stillness, auto_cue: false do
    use_real_time
    id = sync("/osc*/still")[0]
    notes = get[:chord] || chord(:D4, :major)
    synth :hollow, note: notes[id == 1 ? 0 : 2] - 12 * (id == 1 ? 1 : 0),
      attack: 1.2, release: 4, amp: 0.5, pan: id == 1 ? -0.4 : 0.4
  end
end
