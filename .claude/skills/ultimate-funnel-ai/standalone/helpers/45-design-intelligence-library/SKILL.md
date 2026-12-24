# Skill 45, the part the ad pictures need

This is not the whole design library. It is what the campaign engine runs before one picture is ordered:

- `scripts/diu_validator.py prompt-band` checks the finished picture prompt against the band for its kind and
  the chosen model's own limit. It refuses; it never writes a prompt.
- `library/facebook-ad-designs/_RULES.md` and `library/_system/NEGATIVE-PROMPTING-SOP.md` say how an ad picture
  should look and what to keep out of it. Read both before a prompt is written.

The style cards, the photo-shoot rules and the deck analysis stay in the onboarding copy. A request for them is
answered with "that part of the design library is not in claude-nine by itself".
