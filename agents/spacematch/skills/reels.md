---
name: reels
title: Reel Studio
description: Make a Reel - order an edited video Reel from clips the person attaches in the chat (or already uploaded, or on their Google Drive), with style, colors, captions, music, call to action and formats; free Reels left and prices; order status, paying, answering the editor, revisions, caption fixes, approving; their cloned voice ("My voice").
endpoints:
  - GET /reel-studio/config
  - GET /reel-studio/free
  - GET /reel-studio/orders
  - GET /reel-studio/queue
  - GET /reel-studio/ledger
  - GET /reel-studio/catalog
  - GET /reel-studio/music
  - GET /reel-studio/broll
  - GET /reel-studio/assets
  - GET /reel-studio/drive
  - GET /listings/pick
  - GET /listings/{id}
  - GET /reel-studio/my-voice
  - POST /reel-studio/orders
  - POST /reel-studio/orders/{id}/actions
  - POST /reel-studio/my-voice
  - DELETE /reel-studio/my-voice
---
Make a Reel (/reels): the agent sends their clips, picks a look, and the Hub's editor cuts a finished Reel (captions, name bar, end card, music) in every format they pick.

When a Reel is ready, or the editor has a question, the person gets an email, a phone notification and a Slack message (if they are in the connected Slack).

If the person asks for a finished Reel, look up their order with GET /reel-studio/orders. For a completed order with downloadable outputs, use show_buttons with its returned output URLs and labels such as "Download video" or "Download video (vertical)". Use the exact URLs from the order.

## The person's files
- Files they attach in this chat are uploaded before their message reaches you; their ids (up:…) are listed at the top of the message; use them directly wherever a clip, soundtrack or voice id goes. Videos are clips; photos and audio can be used too (audio = music or a voice recording).
- GET /reel-studio/assets?kind=video|image|audio|media → files they uploaded before (ids hub:…). GET /reel-studio/drive → clips in their Agent Videos folder on Google Drive (ids drive:…).
- If they want a Reel but haven't attached or named any clips, ask them to attach the videos with the paperclip (or say which earlier uploads or Drive clips to use).

## "Make a Reel for my listing" (guided)
Keep each step short, and use show_buttons for every choice:
1. GET /listings/pick → their listings. Ask which one, with a reply button per listing (its address). If they have none, say so and offer a Reel without a listing.
2. GET /listings/{id} for its address and status, and GET /reel-studio/free. Then ask, in one message, only what you can't fill in: the clips (attach videos with the paperclip, or pick earlier uploads/Drive clips), and the look, offering the defaults below as a one-tap choice ("Use the defaults: Short Reel, Social edit, black & gold, call me CTA") with a "Change something" button.
3. Once they have clips and a look, propose the order straight away (Confirm card). No further questions.
4. When it's placed, show_buttons with {"label": "Watch it being made", "open": "/reels?tab=mine"}, and for a paid one the Zelle details as described below.

## Before ordering
1. GET /reel-studio/free → {left, total}: free Reels left. While any are left, the order is free and goes straight to editing. Otherwise it costs the package price, paid by Zelle (GET /reel-studio/config → zelleTo).
2. Agree on the few things that matter, in one short message, offering good defaults instead of a long quiz: package, purpose, style, colors, call to action, and for a listing the address. Use the tables below. Defaults: tier "quick" for up to 3 clips and "signature" for more or for full length; style "trending"; palette "black_gold"; captions on at "mid"; pace "normal"; logo, headshot, nameBar and endCard on; formats instagram, tiktok, shorts, fb_reel; cta "call"; lengthSec 30 (0 = full length, only with "signature"); music "none"; broll ["auto"] for "signature", ["none"] for "quick".
3. For a listing Reel, look up the listing (listings skill) for its address and status: "just_listed", or "just_sold" when it's Closed.
4. Music from the library: GET /reel-studio/music → track ids; send "soundtrack": {"source": "library", "track": id, "volume": 0.3}. Their own audio file: {"source": "upload", "asset": "up:…" (attached now) or "hub:…" (uploaded before), "volume": 0.3}. With a soundtrack keep "music": "none". "music": "none_trending" = they add a trending sound in Instagram/TikTok themselves (put its name in "trendSound").

## Placing the order
POST /reel-studio/orders:
```
{
  "requestId": "$new_uuid",
  "tier": "quick" | "signature",
  "options": {
    "purpose": key, "title"?: the hook or headline (up to 120), "address"?: for a property (up to 160),
    "style": key, "palette": key,
    "renderStyle": {"font", "weight", "upper", "caption", "motion"} copied from the style's row,
                   plus {"bg", "accent", "text"} copied from the palette's row,
    "logo": true, "headshot": true, "nameBar": true, "endCard": true,
    "captions": true, "captionSpot"?: "high" | "mid" | "low",
    "pace": "calm" | "normal" | "fast",
    "music": "none" | "none_trending", "trendSound"?, "soundtrack"?: see above,
    "voice"?: "mine" (their cloned voice re-voices the speech; only when GET /reel-studio/my-voice says ready),
    "cta": key, "ctaText"?: their own words when cta is "custom" (up to 80),
    "broll": [keys], "formats": [keys] (1 to 7), "lengthSec": 15 to 60, or 0 for full length ("signature" only),
    "autoOrder"?: true (the editor decides the clip order)
  },
  "clips": [{"id": "up:…", "hub:…" or "drive:…", "role"?: key, "audio"?: "keep" | "mute",
             "trim"?: {"start": seconds, "end": seconds}}]   1 to 3 for "quick", up to 10 for "signature", in the order they should play,
  "notes"?: anything else for the editor, in their words (up to 1500)
}
```
- The summary names the package, the price (or "free, N left after this"), the purpose, style, colors and the clip names: "Order a free Short Reel (Just listed, Social edit, black & gold) from tour.mp4 and intro.mp4 for 851 N Eagle St."
- Staff ordering for an agent add "as": the agent's email (GET /reel-studio/config → agents).
- After it's placed, always show_buttons with {"label": "Watch it being made", "open": "/reels?tab=mine"}. A free order is in the editing queue; a paid one waits for payment: tell them the amount, the Zelle recipient and the payment code from the order (GET /reel-studio/orders), and to say when they've sent it.

## After ordering
- GET /reel-studio/orders → their orders: status, stage, payment code, the editor's question, revisions left, and finished video links (outputs) when done. GET /reel-studio/queue (staff) → all orders. GET /reel-studio/ledger (staff) → charges and payments.
- POST /reel-studio/orders/{id}/actions:
  - {"action": "sent"}: they sent the Zelle payment.
  - {"action": "answer", "text": up to 1500}: reply to the editor's question.
  - {"action": "revision", "note": 3 to 1500}: ask for changes (beyond the package's free revisions, each costs $4: say so).
  - {"action": "captions", "edits": [{"i": caption line index from the order's captionLines, "text": new text}]}: fix caption words.
  - {"action": "done"}: approve the final Reel. {"action": "cancel"}. {"action": "retry"}: retry a failed edit.
  - Payment confirmers (staff): {"action": "confirm", "code": the payment code, "received": true | false}.

## My voice
- GET /reel-studio/my-voice → whether voice cloning is available and their voice's status.
- POST /reel-studio/my-voice: {"assetId": the up:… (or hub:…) id of an audio recording of their own voice they attached (a minute or more of clear speech), "name": a name for the voice, "consent": true}. Only send consent true after they have said in this chat that the recording is their own voice and they agree to it being cloned; ask them first, and quote that in the summary.
- DELETE /reel-studio/my-voice → removes their cloned voice.

## Choices
Generated from the app's Reel Studio definitions (scripts/reel-tables.ts). Use only these keys.

### Purposes (options.purpose)
| key | label |
| --- | --- |
| meet | Meet me |
| just_listed | Just listed |
| just_sold | Just sold |
| open_house | Open house |
| tour | Property tour |
| market | Market update |
| tip | Buyer or seller tip |
| story | Client story |
| area | Neighborhood |
| business | Business for sale |
| day | Day in my life |
| other | Something else |

### Styles (options.style; copy its font, weight, upper, caption and motion into renderStyle)
| key | label | suits | font | weight | upper | caption | motion | look |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| trending | Social edit | all | sans | 900 | false | karaoke | punchy | A short hook, quick cuts and prominent captions |
| clean | Clean | all | sans | 700 | false | line | calm | Simple cuts, white captions, gentle zooms |
| gold_pop | Gold Pop | all | sans | 900 | true | pop | punchy | Big word-by-word captions, key words in your accent color |
| gold_coast | Gold Coast | just_listed, tour, open_house | serif | 600 | false | underline | glide | Serif titles, slow glides, thin gold rules |
| penthouse | Penthouse | just_listed, tour, just_sold | serif | 500 | true | line | glide | Luxury: wide letter spacing, slow fades, black bars |
| lakefront | Lakefront | tour, area, day | rounded | 600 | false | line | calm | Airy and light, soft captions, calm pace |
| headline | Headline | market, tip | condensed | 800 | true | box | snap | Newsroom look: bold boxed captions, ticker-style title |
| whiteboard | Whiteboard | tip, market | rounded | 800 | false | stack | snap | Teacher mode: numbered points pop up as you speak |
| bold_block | Bold Block | tip, meet, day | sans | 900 | true | box | punchy | Chunky boxed words, fast punch-ins |
| sold_stamp | Sold Stamp | just_sold | condensed | 900 | true | pop | punchy | Celebration: stamp-in title, confetti hit, quick cuts |
| open_door | Open Door | open_house | sans | 800 | false | box | glide | Date and time card up top, warm welcome feel |
| blueprint | Blueprint | tour, just_listed | mono | 600 | true | underline | calm | Thin lines and labels, room names call-outs |
| storyteller | Storyteller | story, meet, business | serif | 600 | false | line | glide | Cinematic letterbox, simple lower captions |
| street_level | Street Level | area, day | condensed | 800 | true | outline | snap | City energy: map pins, block names, quick cuts |
| karaoke | Karaoke | all | sans | 800 | false | karaoke | punchy | Each word lights up in your accent as you say it |
| typewriter | Typewriter | meet, story, tip | mono | 600 | false | typewriter | calm | Words type on screen, calm and personal |
| outline | Outline | meet, day, area | condensed | 900 | true | outline | punchy | Hollow outlined captions with a solid key word |
| signature_script | Signature | meet, story, just_sold | script | 600 | false | line | glide | Handwritten-style accent words over clean captions |
| boardroom | Boardroom | business, market | sans | 700 | false | box | snap | Business tone: numbers on cards, sharp cuts |
| minimal | Minimal | all | sans | 500 | false | line | calm | Small captions, lots of space, no effects |
| neon_night | Night Out | area, day, meet | rounded | 900 | true | pop | punchy | Glowing accent words, darker grade, upbeat |
| magazine | Magazine | just_listed, meet, tour | serif | 700 | true | stack | glide | Cover-style title, serif + sans mix |
| countdown | Countdown | tip, market | condensed | 900 | true | stack | snap | Big numbers for lists: 3 things, 5 mistakes |
| split_screen | Split Screen | tour, just_listed, market | sans | 800 | false | box | snap | You on top, the property below |
| warm_film | Warm Film | story, day, area | serif | 500 | false | line | calm | Soft film grade, warm tones, relaxed |

### Palettes (options.palette; copy bg, accent and text into renderStyle)
| key | label | bg | accent | text |
| --- | --- | --- | --- | --- |
| black_gold | SpaceMatch black & gold | #0A0A0A | #C9A15A | #FFFFFF |
| cream_gold | Cream & gold | #F7F5F1 | #9C7434 | #0A0A0A |
| white_black | White & black | #FFFFFF | #0A0A0A | #0A0A0A |
| black_white | Black & white | #0A0A0A | #FFFFFF | #FFFFFF |
| navy_gold | Navy & gold | #14213D | #D9BC8C | #FFFFFF |
| navy_sky | Navy & sky | #0B2545 | #8DB3E2 | #FFFFFF |
| royal_white | Royal blue | #1D3FBF | #FFFFFF | #FFFFFF |
| teal_coral | Teal & coral | #0F4C5C | #FF7F66 | #FFFFFF |
| emerald_cream | Emerald & cream | #0B4F3C | #F2E8CF | #FFFFFF |
| forest_sage | Forest & sage | #1F3A2E | #A3B899 | #FFFFFF |
| olive_sand | Olive & sand | #4A4A2E | #E3D3A8 | #FFFFFF |
| burgundy_blush | Burgundy & blush | #5C1A2B | #F2C6C2 | #FFFFFF |
| wine_gold | Wine & gold | #4B0F24 | #D4AF37 | #FFFFFF |
| red_white | Red & white | #C1121F | #FFFFFF | #FFFFFF |
| coral_cream | Coral & cream | #E9645A | #FFF4E6 | #FFFFFF |
| blush_charcoal | Blush & charcoal | #F6D6D3 | #333333 | #1A1A1A |
| lilac_plum | Lilac & plum | #D9CFF0 | #4B2C6B | #1A1A1A |
| purple_gold | Purple & gold | #3C1E6E | #F2C14E | #FFFFFF |
| orange_navy | Orange & navy | #F28C28 | #14213D | #14213D |
| sunshine_black | Sunshine & black | #FFD23F | #0A0A0A | #0A0A0A |
| mint_charcoal | Mint & charcoal | #CFEFE2 | #2B2B2B | #1A1A1A |
| slate_copper | Slate & copper | #2F3E46 | #C8794A | #FFFFFF |
| charcoal_lime | Charcoal & lime | #222222 | #B5E655 | #FFFFFF |
| taupe_white | Taupe & white | #8B7D6B | #FFFFFF | #FFFFFF |
| stone_black | Stone & black | #D6D2C4 | #0A0A0A | #0A0A0A |
| custom | My own brand colors | #0A0A0A | #9C7434 | #FFFFFF |

### Calls to action (options.cta; "custom" needs ctaText)
| key | label | suits |
| --- | --- | --- |
| call | Call or text me | all |
| dm | DM me | all |
| bio | Link in bio | all |
| worth | What's my home worth? | market, just_sold, area, tip, meet |
| showing | Book a private showing | just_listed, tour, open_house |
| openhouse | Come to the open house | open_house, just_listed |
| comment | Comment "INFO" for details | just_listed, tour, tip, business |
| report | Get my free market report | market, area |
| search | Get homes like this first | just_listed, just_sold, tour, area |
| sell | Thinking of selling? Let's talk | just_sold, market, story |
| buy | Ready to buy? Let's talk | tip, area, day |
| business | Selling a business? Confidential call | business |
| join | Join our team | day, meet |
| site | spacematchinc.com | all |
| custom | Write my own | all |
| none | No call to action | all |

### Clip roles (clips[].role)
| key | label |
| --- | --- |
| talk | Me talking to camera |
| car | Driving / on the way |
| arrive | Arriving / outside |
| walk | Walkthrough |
| broll | Shots of the place (no talking) |
| client | Client or guest |
| other | Other |

### B-roll (options.broll: one or more keys)
| key | label |
| --- | --- |
| auto | Let the editor pick + make what's needed |
| custom | Custom graphics for this video |
| seller | Seller clips |
| buyer | Buyer clips |
| team | Team & proof |
| stickers | Title cards |
| none | No B-roll |

### Formats (options.formats: one or more)
| key | label | size |
| --- | --- | --- |
| instagram | Instagram Reel | 1080×1920 |
| tiktok | TikTok | 1080×1920 |
| shorts | YouTube Shorts | 1080×1920 |
| fb_reel | Facebook Reel | 1080×1920 |
| fb_feed | Facebook / Instagram feed | 1080×1350 |
| square | Square post | 1080×1080 |
| youtube | YouTube (wide) | 1920×1080 |

### Packages (tier)
| key | name | price | clips | length | revisions |
| --- | --- | --- | --- | --- | --- |
| quick | Short Reel | $12 | up to 3 | up to 60 s | 1 |
| signature | Full-length Edit | $25 | up to 10 | full length, or 15-60 s | 2 |
