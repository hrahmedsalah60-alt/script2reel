# Voice and asset licensing before you publish

The engine's licence and the voice model's licence are two different things. An
open-source engine does not make its default voice safe to monetise, and a voice
that sounds synthetic still carries the terms of whoever trained it.

## Questions to answer for every voice you use

1. What licence is the model released under, and does it allow commercial use,
   including on monetised video platforms?
2. Does the licence require attribution, and where?
3. Was the training data consented? A model trained on a scraped dataset of
   actors is a risk you inherit, even if the model weights are "free".
4. Does the platform want AI narration disclosed? YouTube, for example, asks you
   to label realistic synthetic content in the video details.

## What this repo does and does not do

- It never calls a paid API and never ships a voice model.
- It does not make a voice publishable. That is a decision you have to record.
- The `none` engine exists partly so you can build and time an episode with no
  licensing question attached at all.

## Practical defaults

- **Publishing nothing yet, just reviewing a cut?** Any engine is fine.
- **Publishing, licence unclear?** Use a voice whose licence you can point to, or
  record your own. A 30 second sample of your own voice is enough for most
  engines that support cloning, and you own it.
- **Keep a note per episode** of the voice model, its version, its licence and
  where you downloaded it. When a model changes licence, you will want that note.

## Images and clips

The same rule applies to everything the pipeline cuts: every still and clip in
the timeline needs a licence that covers monetised video. Generated images carry
the terms of the generator that made them; stock carries the stock licence. Put
the source in the scene `notes:` field so the record travels with the script.
