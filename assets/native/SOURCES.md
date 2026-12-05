OCR: MaaXYZ/MaaCommonAssets commit dabcd4681ac990dc4361de26416d986abd80e4aa OCR/ppocr_v6/medium (MIT; upstream PaddleOCR PP-OCRv6, Apache-2.0).
Switched from OCR/ppocr_v4/zh_cn on 2026-10-26 after an offline replay of historical evidence frames
(.tmp/ocrbench-20261026); det/rec/keys sha256 c00c8d46…, 36517880…, b5f2bfe2….
Four StarRail menu icon templates: OneDragon-Anything/StarRailOneDragon commit 1ffd7e082c38bcdb559d2c0a194191ae21514ef0, GPL-3.0.
Copied as independent resource files; no imports from the old tool runtime.

2026-10-18 `image/zzz_normal_attack.png` is an independent resource copy of
`assets/template/battle/btn_normal_attack/raw.png` from the already pinned
ZenlessZoneZero-OneDragon `6c508b543dc0341b80f4d42f494553c726055e9c`
(GPL-3.0; bundled license under `licenses/`). It is used only as a white HUD
silhouette in the scoped 1920x1080 normal-attack region. It does not certify a
real battle or enable ordinary power execution by itself.

`image/zzz_battle_pause.png` is a local 50x42 crop at [72,54,122,96]
from authorized heating-test run `ab81220b6a634a1e907b8e8d33a6124a`
`zzz-battle-ready.png`. It is the opaque pause-button interior without account
identifiers. The battle guard combines it with health OCR and the attack icon;
a lost HUD releases the mouse before any bounded stable-HUD recovery.

`image/zzz_remiel_active.png` is a local 48x32 active-agent portrait crop
[165,52,213,84] from the same authorized battle-ready frame, used to reject
automatic agent changes after a death. `image/zzz_world_f_prompt.png` is a
25x23 crop [1441,1024,1466,1047] of the keyboard F prompt in
`f491fc233c134e1792f200d81fb9f3b1/attention.png`, the authorized daily-card
destination. Neither crop contains account identifiers; F input additionally
requires the unique intended NPC and positively identified street HUD.

`image/zzz_daily_go_arrow.png` is a local 60x63 crop [1040,842,1100,905]
from `e194d9deb63643248565a547e86ed122/attention.png`. It is the circular
daily-card destination arrow shown at full activity. Matching additionally
requires the unique same-card title/progress and the 400-activity page anchor.
The crop contains no account identifiers.

2026-10-20 `image/zzz_daily_reward_claimed.png`: local 37x34 crop
[732,278,769,312] from run `a3e51c35c977493faa2cfdedc429e742/attention.png`,
the green circle containing a check mark above the 100 activity reward.
It contains no account identifiers. Runtime requires the confirmed daily-page
title and 400 activity, all four unique 100/200/300/400 labels, and one >=.96
match in each label's bounded icon region, then repeats the completed-state
check before reporting all rewards already claimed. A green activity bar alone
or a missing task card never proves reward completion.

2026-10-20 `image/sr_email_phone_glyph.png`: local 36x26 crop
[1847,260,1883,286] from run `737deed8790c4ecd8104aa9f865cb03b/attention.png`.
This is the envelope outline in the verified StarRail phone menu; it excludes
account details and the unread badge. Runtime matches its white silhouette only
in the bounded right-side mail-icon region after confirming the phone menu,
then verifies the mailbox title before any claim. This supplements the upstream
reference whose surrounding background differs under the user's phone theme.

2026-10-16 independent native screen definitions: `screens.json` extracts only rectangles, exact labels and template references from the same pinned StarRailOneDragon checkout and ZenlessZoneZero-OneDragon commit 6c508b5. `screen-sources.json` records individual copied template SHA-256 values and upstream relative paths. GPL-3.0 license texts remain under `licenses/`. The upstream applications and their environments are never imported by the native engine.

StarRail normal-world silhouette, guide tabs, training gift/completed icons, battle-count +/- controls and nameless-honor tabs are independently copied from the pinned StarRailOneDragon assets above. Centered settlement inactive lock/discard button references were captured locally from the user's explicitly prepared 1920×1080 reward screen on 2026-10-16; no account identifiers appear in these 33×33 crops.

`catalog/starrail-pieces.json` maps exact piece names to sets/slots from the existing pinned StarRailRes snapshot, under the bundled AGPL-3.0 license. `scripts/import-relic-pieces.py` verifies the source SHA-256 before rebuilding; no user's rules are modified. HSR-Scanner was read as an additional research reference; no scanner code, inventory operations, environment or model is used by the implementation.

2026-10-18 `image/sr_reward_lock_disabled_by_discard.png`: local 33×33 crop at (439,339) of the user's explicitly prepared settlement, run `e007456a08b448269b4207ade082b6b6/attention.png`, after the game confirmed the saved-rule discard. The lock control is disabled when discard is active; runtime requires both this exact disabled appearance and a positively active discard icon. No account identifiers are included.

2026-10-18 StarRail auto-battle references: `sr_battle_auto_off.png` (80×44), `sr_battle_auto_on.png` (80×44) and `sr_battle_pause_marker.png` (32×35), from the user's explicitly prepared auto-off battle and run `0e2735610a424ef48446ab3590023bc4/auto-battle-after-click.png`. The observed active icon is gold; the independent pause marker anchors the battle HUD. Crops/rectangles are recorded in `starrail-battle.json`; no UID or account details are included. Raw captures remain only in untracked data/native-calibration/20261018-auto and the run directory. Acquisition of references alone does not enable battle preflight.

2026-10-18 `sr_batch_plus_v46.png` (74×41) is a local crop at [1804,868,1878,909] from `363e50c992d744a6a4dfaeb7df3251d9/attention.png`. The current cavern count-plus differs from the pinned upstream image; runtime requires a unique .95 template match in the scoped control area, plus count/cost readback. No account information is retained.

`sr_batch_plus_v46_idle.png` uses the same crop rectangle from `89ca75af5c3e451f9b06963330f09da7/attention.png`, recording the non-hover appearance. Runtime accepts either exact .95 reference, merges overlapping matches of the same button, and rejects distinct targets; it does not lower the matching threshold.
# StarRail positive lock pair (2026-10-21)

`image/sr_reward_locked.png` and `image/sr_reward_discard_disabled_by_lock.png`
are 33x33 crops at (439,339) and (439,391) from the user's actual settlement
`data/native-runs/0d348d2312714d969499a357ac971ffe/attention.png`, after locking
the rule-matching headpiece. They contain only UI symbols, no account identifier.
Recognize only the pair together at >=.98 template scores with neutral pixels
>=.95; unknown or incomplete pairs remain unreliable/protected. This is not
evidence that independent equipment assist has been live verified.


## Survival index badge-safe crop (2026-10-22)

`image/sr_survival_index_lower.png` is the existing upstream-derived sr_survival_index.png cropped to x5:63/y25:65. It excludes the upper-right new badge, uses >=.90 (was .97 until 2026-10-28; a friend's badged tab read .958) in the guide tab strip only, and requires the guide title before and survival-index title after clicking. Real diagnostic: d73495d097034863a6ee302d96a7f088/attention.png, original full match .8203 vs cropped .9890; this offline comparison alone does not prove live navigation. Original source attribution remains applicable.

`image/sr_daily_training_lower.png` is the existing sr_daily_training.png cropped the same way (x5:63/y25:65), excluding the red badge. Guide tab strip only, >=.90, after the guide title and before the daily-training title check. 2026-10-28 replay of 1399 guide-area frames (native, 1600 and 1366 simulated): tabs >=.937, all other positions <=.49.

## Nameless Honor badge-safe tab crops (2026-10-22)

`sr_pass_tab_{1,2}_lower.png` crop the existing upstream tab assets at x8:62/y30:60 to exclude red notification badges. Fallback requires the actual Nameless Honor title, exact top tab strip, >=.97 match and destination page-title verification. Real reward-tab diagnostic 07c3eba336ea4d588866c28933a660a0/attention.png: full .849924 vs crop .981074. Task-tab crop is fixture-verified only until an actual inactive task tab is encountered.

## ZZZ positive locked disc (2026-10-22)

`zzz_disc_locked.png` is the 49x50 UI-symbol crop (702,835)-(751,885) of the user's actual rule-matching disc after the platform sent lock, from `data/native-runs/c258effeec9e4e9ca5f572dda78a690c/attention.png`. Contains no account text. A >=.95 positive icon match must accompany the exact scoped unlock label >=.95; neither alone proves lock. The original run stopped because its reader only calibrated the unlocked state; this crop alone is not live verification of resumed filtering or assist.
