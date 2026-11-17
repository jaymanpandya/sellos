# SellOS UI style (from PAMAA)

SellOS looks like PAMAA ERP. Source read, read only: `~/iespl-bench/apps/pamaa_erp/frontend/` (`src/tokens.js`, `tailwind.config.js`, `src/index.css`, `src/components/*.vue`). The values live in `frontend/src/theme/pamaa-tokens.js` (SOS-UI-1); SOS-UI-2 wires them in. New screens use these tokens and components, never colours, spacing or fonts of their own.

Screenshots are in `docs/ui-style/`. **Status of screenshots:** only the sign in page is captured so far. The other patterns need a signed in PAMAA session, which was not available when this was written. See "Screenshots still to take" at the end.

## Foundations

| Item | Value |
|---|---|
| Font | Inter (fallbacks InterVar, system-ui, Segoe UI). PAMAA sets the root size to 17px; sign in inputs are 14px |
| Page background | `#F4F5F7`, with a faint indigo, teal and green wash in the corners |
| Text | `#1D222B` (ink), `#3F4A5C` (body, labels), `#525F78` (muted: table headings, breadcrumb, small print) |
| Borders | `#DDE2EC` cards and top bar, `#EBEEF4` table rows, `#8A96AD` input borders |
| Brand | indigo `#323CE9`, second stop `#5962ED`, soft fill `#F0F1FE`; brand gradient `135deg #323CE9 to #4650EC` |
| Card | white, 14px radius, 1px `#DDE2EC` border, shadow `0 1px 2px rgba(17,24,39,.04), 0 6px 20px -8px rgba(17,24,39,.10)` |
| Radius | 14px cards, 8px inputs (sign in), 10px buttons, menu rows and brand tile, full for pills |
| Controls | inputs about 34px high at 14px on the sign in page; buttons and menu rows in the app are at least 44px (touch) |
| Motion | 120, 180 or 250ms, ease `cubic-bezier(0.16, 1, 0.3, 1)`; off when the device asks for reduced motion |

Status colours (text, fill, border). A badge always carries a word and an icon, never colour alone.

| Tone | Used for | Ink | Fill | Border |
|---|---|---|---|---|
| success | on track, done | `#08724E` | `#ECFAF5` | `#9FE5CD` |
| warn | at risk | `#8A4B00` | `#FEF8ED` | `#F5D48A` |
| danger | late, error | `#BE3910` | `#FEF0EC` | `#F8B5A1` |
| neutral | not started | `#3F4A5C` | `#F0F3F9` | `#D5DBE6` |
| info | in progress | `#1E248B` | `#F3F4FF` | `#ABB1F6` |

Type scale: page title 24px/600; section heading 13px, uppercase, 0.06em tracking, 600, muted; body, inputs, cells 14px; labels and small print 13px; table heading 12px uppercase.
Spacing is a 4px grid: cards pad 16px (20px from tablet up), card gap 16px, form column gap 20px and row gap 16px, page padding 16px (24px from tablet up).

## Patterns

### Sign in
Centered white card on the page background: 14px radius, 1px border, two layer shadow, a 3px indigo accent bar along the top edge. Inside: a square brand tile (44px, 12px radius, indigo gradient, the company initial in white, glow shadow) with the name in 18px/600 letter spaced 0.08em and the legal name in muted 14px; then "Sign in" and a muted line; labelled 8px radius inputs 34px high with a red `*` for required; a full width indigo gradient button; a muted help line.
Screenshot: `docs/ui-style/signin.png`.

### Shell
Page is `min-h-screen`; on a computer the sidebar is fixed left (240px) and the content is padded 240px. On phone and tablet the sidebar becomes a bottom bar (56px items, icon over a short word) plus a More drawer. `main` pads 16px / 24px (top 20px). The colour of the current area is set on the shell and drives chips, card top edges and the bottom bar.

### Sidebar
White at 80% with blur, 1px right border. Top: 61px brand row, a 36px tile (10px radius) with the initial and the word mark. Below: sections, each with an uppercase muted 13px heading, a 24px round chip in the area colour and a collapse chevron. Items are 44px rows, 14px, body colour, hover `#F4F5F7`. The open item has the indigo gradient fill, white bold text and the button shadow; the highlight slides between items.

### Header (top bar)
Sticky, 61px, white at 85% with blur, 1px bottom border, 16/24px side padding. Left: breadcrumb in muted 14px with the current screen bold ink. Right: search, help, network badge, then the person button (36px round initials chip on `#F0F1FE`, name from tablet up) that opens a 256px menu card (14px radius, lift shadow). Page headers inside a screen use the card pattern with the 13px uppercase heading.

### Tables
Inside a card. Heading row: 12px, uppercase, 0.06em, 600, muted, 1px `#DDE2EC` underline, no fill. Cells 14px, padding 10px by 6px, 1px `#EBEEF4` row lines, middle aligned. Clickable rows hover `#F0F1FE`. Rows come in with a 30ms stagger. When the table is wider than its card it scrolls inside the card. On a phone each row becomes a card with the column name over each value.

### Forms
Sections are cards with a 13px uppercase muted heading, an optional 14px body note, and a grid (one column on a phone, two or three from tablet up) with 20px column and 16px row gaps. Label above the field: 14px body colour, red `*` when required. Input: white, 1px `#8A96AD` border, 14px, 8px radius, focus border brand with a 2px brand ring at 40% and 1px offset. Help text 12px muted; error text 12px `#B42318`. Read only values show label in muted 12px over the value in ink, and "Not filled in" in muted.

### Buttons
Default: white, 1px brand border at 35%, brand text, 14px/500, 10px radius, 18px side padding, hover `#F0F1FE`. Main action of a screen: brand gradient fill, white text, button shadow `0 1px 2px rgba(30,36,139,.25), 0 4px 12px -4px rgba(50,60,233,.4)`, hover brightens. They press down (scale 0.98), have a 2px brand focus ring, and disabled is 50% opacity. Links are brand coloured, underlined with a 40% brand underline.

### Status badges
Pill: 1px border, 12px/500 text, padding 10px by 2px, a 14px icon then the word, in the tone's ink, fill and border. A late red badge flashes softly.

### Empty states
Dashed 1px brand 25% border, 14px radius, gradient `#FAFBFD` to `#EEF1F8`, centered: a 44px round chip with an icon in the area colour, a bold title, a muted 14px line (max 448px wide), and an optional action below.

### Error states
Load error: warn fill `#FEF8ED`, border `#F5D48A`, text `#5C3D00`, a 20px triangle icon in warn ink, the message and a "Try again" link, `role="alert"`. Field errors are the red 12px line under the field.

### Toasts
Bottom right (bottom centre on a phone, above the bottom bar), max 384px, white, 14px radius, tone coloured border, lift shadow, an icon (an animated check for success), ink text, a 44px close button. Gone after 3.5 seconds. Tones: success, warn, danger, info.

## Differences to decide in SOS-UI-2
* The sign in page uses 8px inputs about 34px high; the rest of PAMAA uses 10px and a 44px minimum. This guide keeps both: 34px and 8px for sign in and dense forms, 44px for buttons and menu rows. Say if SellOS should use only one.
* SellOS's current `theme/tokens.js` (green brand, Syne and DM Sans) is replaced by these tokens in SOS-UI-2. The company brand colour setting stays; it overrides `brand` and `brand2`.
* PAMAA sizes rem from a 17px root. The tokens file uses pixels so SellOS can keep its own root size.

## Screenshots still to take
Needed with a signed in PAMAA session at a 1440 by 800 window, saved in `docs/ui-style/`: `shell.png` (home, with sidebar and header), `sidebar.png`, `header.png` (with the person menu open), `table.png` (a list screen), `form.png` (a record page), `buttons.png`, `badges.png`, `empty.png`, `error.png`, `toast.png`. Then link each one in its section above.
