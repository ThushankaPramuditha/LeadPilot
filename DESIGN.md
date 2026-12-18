# DESIGN.md

Design system for the Team Rocket lead generation platform (web app).

The look is taken from the company website, [weareteamrocket.com](https://weareteamrocket.com/), and adapted for a data-heavy SaaS dashboard: same colors, fonts, cards and buttons, but calmer, with more white space and fewer decorations.

> **For AI coding agents:** read this file before building or changing any UI. Use only the tokens and components defined here. Use **shadcn/ui** components styled with these tokens; do not add another component library. If a screen needs something not covered here, follow the closest existing pattern and keep it simple.

---

## 1. Design principles

1. **Simple first.** One main action per screen. White space over borders. No decoration inside working screens.
2. **Data is the hero.** Tables, numbers and statuses must be easy to scan. Big numbers for key metrics, small muted labels.
3. **Brand in the frame, not in the content.** Brand blue, navy and yellow appear in the sidebar, buttons, highlights and stat cards. Content areas stay white and neutral.
4. **Yellow means "look here".** Use Rocket Yellow sparingly: interested leads, key metrics, the one thing that needs attention.
5. **Consistent and predictable.** Same card, same button, same table everywhere.
6. **Accessible.** WCAG AA contrast, visible focus, keyboard-friendly.

---

## 2. Colors

Colors were sampled from the live website (hero, buttons, icon tiles, cards and text). Confirm exact values against the website's Elementor global colors if available.

### 2.1 Brand palette

| Token | Hex | Where it comes from | Use in the app |
| --- | --- | --- | --- |
| `--rocket-blue` | `#1A4AB8` | Hero and stats section background | Primary buttons, active nav item, links, focus ring, charts series 1 |
| `--rocket-blue-hover` | `#153D99` | Darker shade of rocket blue | Primary button hover |
| `--rocket-sky` | `#28AFE9` | Logo, icon tiles, "Book a Discovery Call" button, section label squares | Icon tiles, section label square, info accents, charts series 2. **Not for text on white** (low contrast) |
| `--rocket-yellow` | `#FFDD2D` | Highlight buttons, stat numbers, icon tiles on dark cards | Highlights: "Interested" status, key metric accent, attention badges. Always with dark text |
| `--rocket-navy` | `#072638` | Dark feature cards | Sidebar background, dark highlight cards, tooltips |
| `--rocket-ink` | `#032E37` | Section headings | Headings and primary text |
| `--rocket-black` | `#121212` | Numbered process tiles ("01") | Step number tiles in onboarding |

### 2.2 Neutrals

| Token | Hex | Use |
| --- | --- | --- |
| `--background` | `#FFFFFF` | Page and card background |
| `--surface-muted` | `#F4F8FB` | App canvas behind cards, table header, hover rows |
| `--surface-ice` | `#F1FAFF` | Selected rows, info panels (website nav bar color) |
| `--border` | `#E3E8EC` | Card borders, table dividers, inputs |
| `--text-primary` | `#032E37` | Headings, table primary text |
| `--text-body` | `#4A4F52` | Body text |
| `--text-muted` | `#5B696C` | Labels, helper text, timestamps (website label grey `#6F7D80`, darkened to pass contrast) |
| `--text-on-dark` | `#FFFFFF` | Text on navy and blue |
| `--text-on-dark-muted` | `#B8C4CC` | Secondary text on navy |

### 2.3 Status and feedback colors

| Token | Hex | Use |
| --- | --- | --- |
| `--success` | `#15803D` | Success messages, "Interested" icon, positive deltas (on white) |
| `--success-bright` | `#63FC6E` | Only on navy backgrounds (website "New" badge style) |
| `--warning` | `#B45309` | Warnings, "Not now", budget near limit |
| `--danger` | `#DC2626` | Errors, "Rejected", failed pushes, destructive buttons |
| `--info` | `#1A4AB8` | Info messages (same as rocket blue) |

### 2.4 Contrast rules

- White text is allowed on `--rocket-blue`, `--rocket-navy`, `--rocket-black`, `--danger`, `--success`.
- On `--rocket-yellow` and `--rocket-sky` use **dark text** (`--rocket-ink`), never white.
- Body text on white is `--text-body` or darker. `--text-muted` only for small secondary labels.

---

## 3. Typography

Fonts are identified visually from the website. Confirm the exact families in the site's Elementor typography settings.

| Role | Font | Notes |
| --- | --- | --- |
| Headings, numbers, buttons | **Inter** | Website headings use a clean grotesk; Inter is the match. Weights 500 and 600 |
| Body text, tables, forms | **Poppins** | Website body text. Weights 400 and 600 (for bold inline text) |
| Section labels, IDs, code | **Roboto Mono** | Website uses an uppercase monospace label ("SERVICES", "OUR PROCESS") |

Load with `next/font/google` (`Inter`, `Poppins`, `Roboto_Mono`), `display: "swap"`.

### 3.1 Type scale

| Token | Size / line height | Weight | Font | Use |
| --- | --- | --- | --- | --- |
| `display` | 36 / 44 px | 600 | Inter | Big metric numbers on the dashboard |
| `h1` | 28 / 36 px | 600 | Inter | Page title (one per page) |
| `h2` | 20 / 28 px | 600 | Inter | Card titles, section titles |
| `h3` | 16 / 24 px | 600 | Inter | Sub-sections, dialog titles |
| `body` | 14 / 22 px | 400 | Poppins | Default text, table cells |
| `body-lg` | 16 / 26 px | 400 | Poppins | Onboarding and empty-state text |
| `small` | 12 / 18 px | 400 | Poppins | Helper text, timestamps |
| `label` | 12 / 16 px, letter-spacing 0.06em, uppercase | 500 | Roboto Mono | Section labels, table column headers |

Rules: sentence case for titles and buttons. Bold inside body text only for key numbers or terms (website style), never whole sentences.

---

## 4. Spacing, radius and elevation

- **Spacing scale (px):** 4, 8, 12, 16, 24, 32, 48, 64. Card padding 24. Page padding 32 (desktop), 16 (mobile). Gap between cards 24.
- **Radius:**
  - `--radius-sm` 6px: inputs, small badges
  - `--radius-md` 8px: icon tiles, buttons (non-pill), dropdowns
  - `--radius-lg` 12px: cards, dialogs, tables (website card radius)
  - `--radius-full` 9999px: pill buttons, status badges, avatars
- **Elevation:** flat by default. Cards use a 1px `--border`, no shadow. Only popovers, dropdowns and dialogs get a shadow: `0 8px 24px rgba(3, 46, 55, 0.10)`.

---

## 5. Brand elements

### 5.1 Section label (from the website)

A small `--rocket-sky` square (10×10 px, radius 2px) followed by an uppercase Roboto Mono label in `--text-muted`. Use above page titles or card groups, for example `■ LEADS`, `■ REVIEW QUEUE`.

### 5.2 Icon tile (from the website)

A 40×40 px square, radius 8px, `--rocket-sky` background, white outline icon (20 px). On navy cards, use a `--rocket-yellow` tile with an `--rocket-ink` icon. Use for card headers, empty states and integration cards.

### 5.3 Pill button with arrow (from the website)

Pill-shaped button with the label on the left and a white circle on the right containing an arrow-up-right icon. Use **only for the single most important call to action** on a page (for example "Launch campaign", "Connect HeyReach"). Everyday buttons use the standard button (section 6.1).

### 5.4 Decoration

The website uses space imagery (planet, stars, rocket trail) on blue backgrounds. In the app use it **only** on the sign-in page and the onboarding welcome step. Never inside dashboards, tables or forms.

---

## 6. Components (shadcn/ui + tokens)

### 6.1 Buttons

| Variant | Style | Use |
| --- | --- | --- |
| Primary | `--rocket-blue` background, white text, radius 8, height 40 | Main action in a form or dialog |
| Secondary | White background, `--border` border, `--text-primary` text | Cancel, secondary actions |
| Ghost | No background, `--text-body`, hover `--surface-muted` | Table row actions, toolbar |
| Highlight | `--rocket-yellow` background, `--rocket-ink` text, pill + arrow circle | One hero CTA per page (section 5.3) |
| Destructive | `--danger` background, white text | Delete, reject, disconnect (always with a confirm dialog) |

Sizes: sm 32 px, md 40 px (default), lg 48 px. Icon-only buttons need an `aria-label`.

### 6.2 Cards

- **Default card:** white, 1px `--border`, radius 12, padding 24. Header row: optional icon tile, `h2` title, optional right-aligned action.
- **Stat card:** label (`small`, muted) on top, value (`display`, Inter 600, `--text-primary`), optional delta below (green up, red down). Matches the website's big-number stats.
- **Highlight stat card:** `--rocket-navy` background, white label, value in `--rocket-yellow`. Use for **one** headline metric per dashboard (for example "Interested leads this month").
- **Feature card (dark):** `--rocket-navy` background, radius 12, yellow or sky icon tile, white title, `--text-on-dark-muted` body. For integrations and plan info.

### 6.3 Status badges

Pill, 12 px text, 4×10 px padding. Soft background + dark text of the same family. Statuses match the lead lifecycle in `ARCHITECTURE.md` §6.1.

| Lead status | Background | Text |
| --- | --- | --- |
| New | `#EEF1F3` | `#4A4F52` |
| Verified | `#E6F6FD` | `#0B6A92` |
| Qualified | `#E6F6FD` | `#0B6A92` |
| Researched | `#E8EEFA` | `#1A4AB8` |
| Approved | `#E8EEFA` | `#1A4AB8` |
| In sequence | `#1A4AB8` | `#FFFFFF` |
| Replied | `#FFF7CC` | `#6B5900` |
| Interested | `#FFDD2D` | `#032E37` |
| Not now | `#FEF3E2` | `#92400E` |
| Closed | `#EEF1F3` | `#5B696C` |
| Rejected | `#FDECEC` | `#B91C1C` |

Channel badges: LinkedIn and Email use outline pills (`--border`, `--text-body`) with a small icon.

### 6.4 Tables (most important component)

- Container: card style (white, border, radius 12), no outer padding; table fills the card.
- Header row: `--surface-muted` background, `label` style (mono, uppercase, muted), height 40.
- Rows: height 52, `body` text, 1px `--border` divider, hover `--surface-muted`, selected `--surface-ice`.
- First column: lead name (`--text-primary`, 500) with title and company below in `small` muted text.
- Numbers right-aligned with tabular figures (`font-variant-numeric: tabular-nums`).
- Toolbar above the table: search input left, filters (status, score, source, channel) as dropdown buttons, primary action right.
- Pagination bottom-right; "Showing 1–50 of 1,240" bottom-left in `small` muted.
- Empty state inside the table: icon tile, one-line title, one-line hint, one action.

### 6.5 Forms

- Label above input, `body` 500, `--text-primary`. Helper text below in `small` muted. Error text below in `small` `--danger`.
- Inputs: height 40, radius 6, 1px `--border`, focus ring 2px `--rocket-blue` at 30% opacity plus border `--rocket-blue`.
- One column by default; two columns only for short paired fields (first/last name).
- Secrets (API keys): password-style input with show/hide, never pre-filled after saving; show "Connected" status instead.

### 6.6 Other components

- **Tabs:** underline style, active tab `--rocket-blue` text with 2px blue underline.
- **Dialogs:** radius 12, max width 560, title `h3`, actions bottom-right (secondary then primary).
- **Toasts:** bottom-right, white card with left icon in status color.
- **Tooltips:** `--rocket-navy` background, white `small` text.
- **Progress / steps (onboarding):** numbered tiles in `--rocket-black` with white numbers (website "01–04" style); completed steps turn `--rocket-blue` with a check icon.
- **Skeleton loaders** for tables and cards instead of spinners.

### 6.7 Icons

Lucide icons (shadcn default), outline style, 1.5px stroke. Sizes 16 (inline), 20 (buttons, tiles), 24 (empty states).

### 6.8 Charts

- Series colors in order: `--rocket-blue`, `--rocket-sky`, `--rocket-yellow`, `--rocket-navy`, `#9AA7AE`.
- Grid lines `--border`, axis labels `small` muted, no 3D, no gradients.
- Highlight only one series; others can use lighter tints.

---

## 7. Layout

### 7.1 App shell

```
┌──────────────┬──────────────────────────────────────────────┐
│  SIDEBAR     │  TOP BAR: page title · search · client · user │
│  (navy)      ├──────────────────────────────────────────────┤
│  Logo        │                                              │
│  Dashboard   │  CONTENT (canvas --surface-muted)            │
│  Leads       │  max width 1280, padding 32                  │
│  Review      │  cards on white                              │
│  Replies     │                                              │
│  Reports     │                                              │
│  ─────────   │                                              │
│  Settings    │                                              │
└──────────────┴──────────────────────────────────────────────┘
```

- **Sidebar:** width 240 (collapsible to 72), `--rocket-navy` background, logo at top, nav items white at 70% opacity; active item full white with a `--rocket-sky` 3px left bar and `rgba(255,255,255,0.08)` background. Review queue shows a yellow count badge when items wait.
- **Top bar:** white, height 64, bottom `--border`. Page title (`h1` can move here on dense pages), global search, client workspace switcher (for agency users later), user menu.
- **Content:** `--surface-muted` canvas, white cards on top.
- **Responsive:** below 1024 px the sidebar becomes a drawer; tables scroll horizontally with the name column pinned.

### 7.2 Page template

1. Section label (`■ LEADS`)
2. Page title (`h1`) + one-line description (muted) + primary action on the right
3. Stat cards row (if relevant): 3–4 cards, equal width
4. Main card (usually a table)

---

## 8. Screen guidelines (MVP)

| Screen | Layout |
| --- | --- |
| **Sign in** | Split screen: left half `--rocket-blue` with logo, one-line tagline and light space decoration; right half white with the sign-in form |
| **Onboarding wizard** | Centered card (max 720). Numbered step tiles at top (Website → Profile → Connect tools → Campaigns → Mode). Website step shows the AI-drafted ICP for editing. Highlight pill button for the final "Launch" |
| **Dashboard** | Row 1: highlight stat card (interested leads) + 3 stat cards (leads sourced, contacted, reply rate). Row 2: line chart of replies over time (2/3 width) + pipeline by status (1/3). Row 3: latest interested leads table (5 rows) |
| **Leads** | Toolbar + table (name/company, status badge, ICP score, source, channels, last activity). Clicking a row opens a right-side sheet with tabs: Overview · Research brief · Messages · Activity |
| **Review queue** | Two-panel layout: list of message sets on the left; on the right, the lead summary, QA issues (as warning callouts), editable message fields grouped by channel with character counts, and Approve / Reject / Save actions |
| **Replies** | Table of replies with classification badge, channel, snippet and time; row opens the full thread with the option to correct the classification |
| **Reports** | Interested-leads table with export CSV button (secondary) |
| **Settings → Integrations** | Grid of feature cards (HeyReach, Instantly, Apollo, email verification) with icon tile, status ("Connected" green dot / "Not connected"), and Connect / Manage button |

---

## 9. Voice and microcopy

- Plain, short, active: "Connect Instantly", "Approve 12 messages", "3 leads need review".
- Numbers first: "24 interested leads this month".
- Explain errors with a fix: "HeyReach key is invalid. Check the key in HeyReach → Integrations and paste it again."
- No jargon in the UI where a plain word works ("leads waiting for approval", not "message sets in researched state").

---

## 10. Accessibility

- Contrast: all text meets WCAG AA (4.5:1 body, 3:1 large text). Follow section 2.4.
- Visible focus ring on every interactive element (2px `--rocket-blue`, 2px offset).
- Status is never shown by color alone: badges always contain text.
- All icon-only buttons have `aria-label`; tables use proper `<th scope>`.
- Respect `prefers-reduced-motion`; animations ≤ 200 ms, fade/slide only.

---

## 11. Implementation (Tailwind v4 + shadcn/ui)

Put tokens in `apps/web/app/globals.css` and map them to shadcn's variables:

```css
@import "tailwindcss";

:root {
  /* Brand */
  --rocket-blue: #1A4AB8;
  --rocket-blue-hover: #153D99;
  --rocket-sky: #28AFE9;
  --rocket-yellow: #FFDD2D;
  --rocket-navy: #072638;
  --rocket-ink: #032E37;
  --rocket-black: #121212;

  /* Neutrals */
  --surface-muted: #F4F8FB;
  --surface-ice: #F1FAFF;
  --text-body: #4A4F52;
  --text-muted: #5B696C;

  /* Feedback */
  --success: #15803D;
  --warning: #B45309;
  --danger: #DC2626;

  /* shadcn/ui mapping */
  --background: #FFFFFF;
  --foreground: var(--rocket-ink);
  --card: #FFFFFF;
  --card-foreground: var(--rocket-ink);
  --popover: #FFFFFF;
  --popover-foreground: var(--rocket-ink);
  --primary: var(--rocket-blue);
  --primary-foreground: #FFFFFF;
  --secondary: var(--surface-muted);
  --secondary-foreground: var(--rocket-ink);
  --muted: var(--surface-muted);
  --muted-foreground: var(--text-muted);
  --accent: var(--surface-ice);
  --accent-foreground: var(--rocket-ink);
  --destructive: var(--danger);
  --border: #E3E8EC;
  --input: #E3E8EC;
  --ring: var(--rocket-blue);
  --radius: 0.75rem; /* 12px cards; shadcn derives sm/md from this */

  --sidebar: var(--rocket-navy);
  --sidebar-foreground: #FFFFFF;
  --sidebar-primary: var(--rocket-sky);
  --sidebar-primary-foreground: var(--rocket-ink);

  --chart-1: var(--rocket-blue);
  --chart-2: var(--rocket-sky);
  --chart-3: var(--rocket-yellow);
  --chart-4: var(--rocket-navy);
  --chart-5: #9AA7AE;
}

@theme inline {
  --color-rocket-blue: var(--rocket-blue);
  --color-rocket-sky: var(--rocket-sky);
  --color-rocket-yellow: var(--rocket-yellow);
  --color-rocket-navy: var(--rocket-navy);
  --color-rocket-ink: var(--rocket-ink);
  --color-surface-muted: var(--surface-muted);
  --color-surface-ice: var(--surface-ice);
  --font-heading: var(--font-inter);
  --font-sans: var(--font-poppins);
  --font-mono: var(--font-roboto-mono);
}
```

Fonts in `apps/web/app/layout.tsx`:

```tsx
import { Inter, Poppins, Roboto_Mono } from "next/font/google";

const inter = Inter({ subsets: ["latin"], weight: ["500", "600"], variable: "--font-inter", display: "swap" });
const poppins = Poppins({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-poppins", display: "swap" });
const robotoMono = Roboto_Mono({ subsets: ["latin"], weight: ["500"], variable: "--font-roboto-mono", display: "swap" });

// <html className={`${inter.variable} ${poppins.variable} ${robotoMono.variable}`}>
// <body className="font-sans text-[14px] text-[var(--text-body)]">
```

Headings use `font-heading`; tables and forms use the default `font-sans`; section labels and column headers use `font-mono uppercase tracking-wider text-xs`.

### 11.1 Rules for AI coding agents

- Use shadcn/ui components (`Button`, `Card`, `Table`, `Badge`, `Dialog`, `Sheet`, `Tabs`, `Input`, `Select`, `Tooltip`, `Sonner` toasts) themed by the tokens above.
- Never hard-code hex values in components; use tokens or Tailwind classes mapped to them.
- Don't add new colors, fonts, shadows or radii without updating this file.
- Keep one highlight (yellow) element and one pill-arrow CTA per page at most.
- Build reusable components in `apps/web/components/` (`StatCard`, `StatusBadge`, `SectionLabel`, `IconTile`, `PageHeader`, `DataTable`, `EmptyState`) and reuse them; don't restyle per page.
- Check every new screen at 1440, 1024 and 390 px widths.
- Logo files come from the company; don't recreate the logo in code.
