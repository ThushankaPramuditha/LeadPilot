# Website visitors: setup guide

Find out which companies visit your website and turn them into leads.

Snitcher spots the companies that visit your site and tells LeadPilot. LeadPilot then:

- adds a **"Visited your website (/pricing)"** chip to any leads you already have at that company;
- finds up to **2 people** at a new company who match your ideal customer (job titles and seniority) and adds them as leads. It skips companies it already looked at in the last 30 days. The new leads go through the usual checks, research and writing.

The visit is shown to your team only. Messages never mention it.

**Setup has three parts:** install the tracking script on the website, connect Snitcher to LeadPilot, and send a test. Allow about 30 minutes.

---

## Before you start

- **A Snitcher plan that sends webhooks.** Snitcher's **Scale** plan or higher sends them automatically. The Starter plan lists webhooks as "Manual", which may not work.
- **Access to your website's settings** (WordPress, Webflow, Google Tag Manager, …), or someone who has it.
- **A LeadPilot superadmin** to set the webhook secret (part 2).

---

## Part 1: Install the tracking script

### 1. Copy the script from Snitcher

In Snitcher, go to **Settings → Tracker → Installation Instructions** and copy the script.

Copy it exactly as it is. It contains your own `profileId`, so don't edit it or use one from another account.

### 2. Add it to every page, inside `<head>`

Paste it just before the closing `</head>` tag. Choose your platform:

| Platform | Where to paste it |
|---|---|
| **Google Tag Manager** (easiest if you use it) | New tag → **Custom HTML** → paste → trigger **All Pages** → Save → **Submit / Publish** the container |
| **WordPress** | Install the **Insert Headers and Footers** plugin → Settings → Insert Headers and Footers → **Scripts in Header** → Save. Avoid editing `header.php`, because a theme update overwrites it. |
| **Webflow** | Project Settings → Custom Code → **Head Code** → Save → **Publish** the site |
| **Shopify** | Online Store → Themes → Actions → Edit Code → `theme.liquid` → paste before `</head>` → Save |
| **Wix** | Settings → Custom Code → **+ Add Custom Code** → place in **Head**, on **All Pages** → Apply → Publish |
| **Squarespace** | Settings → Advanced → Code Injection → **Header** → Save |
| **HubSpot CMS** | Settings → Website → Pages → Templates → **Site Header HTML** → Publish |
| **Plain HTML / other CMS** | In the site's shared header template, before `</head>` → publish |

If the site has a Content Security Policy, allow `https://cdn.snitcher.com` in `script-src`, and both `https://radar.snitcher.com` and `https://cdn.snitcher.com` in `connect-src`.

### 3. Cookie consent (UK and EU visitors)

Snitcher sets cookies. Most of our visitors are in the UK and EU, so the script must wait for consent.

1. In the script's settings, add `"waitForConsent": true` next to `"profileId"`. Without it, Snitcher treats every visitor as having agreed.
2. If your consent banner is **Cookiebot, CookieYes, OneTrust or Transcend**, Snitcher connects to it automatically. Load the banner's script **before** Snitcher's.
3. With any other banner, call `Snitcher.giveCookieConsent()` when the visitor accepts and `Snitcher.denyCookieConsent()` when they decline. Your web developer will know where.

Also check your privacy policy mentions visitor identification. Ask whoever handles GDPR if you're unsure.

### 4. Check it works

1. Clear the site's cache (CMS, CDN) and open your website.
2. Press **F12** and open the **Network** tab. Reload the page and look for requests to `radar.snitcher.com` or `cdn.snitcher.com`.
3. Or, in the **Console** tab, type `Snitcher` and press Enter. You should see an object, not `undefined`.
4. Companies start showing in the Snitcher dashboard within a few minutes of real visits.

---

## Part 2: Connect Snitcher to LeadPilot

### 5. Set the secret in LeadPilot (superadmin)

1. In LeadPilot go to **Admin → Clients → (your company) → Sending**.
2. On the **Snitcher** row, click **Set secret** and paste a long random secret (16+ characters, for example from a password manager). Save.
3. Under **Webhooks for this client**, copy the **Snitcher** URL. It looks like `https://<your LeadPilot address>/webhooks/snitcher/<client id>`.

Keep the secret private. Anyone who has it can send fake visits.

> The webhook URL must be reachable from the internet. On a developer's computer it goes through a temporary tunnel, and that address changes whenever the tunnel restarts. Use the live LeadPilot address for real use.

### 6. Create the webhook in Snitcher

1. In Snitcher: **Settings → Integrations → Webhooks → Create Webhook**.
2. **Name:** `LeadPilot`. **Endpoint URL:** the URL from step 5. **Secret:** the same secret as step 5.
3. Save and activate it.

### 7. Send new companies to the webhook

Snitcher sends webhooks through **Automations**.

1. Create an Automation with the trigger **New company**. **Company returns** also works if you want repeat visits too.
2. Optionally limit it to a **segment**, for example companies in your target countries or above a certain size. That keeps LeadPilot from spending lead search credits on companies you'd never sell to.
3. As the action, choose the **LeadPilot** webhook. Save and turn it on.

Snitcher's docs don't give the exact menu path for Automations. If you can't find it, ask Snitcher support.

---

## Part 3: Test

### 8. Send a test

In Snitcher, edit the webhook → **Send Test** → choose an event type → check the result in **View Logs**:

| Result | Meaning |
|---|---|
| `200` `{"status":"accepted"}` | Working: LeadPilot will look at the company. |
| `200` `{"status":"ignored"}` | Connected and signed correctly, but this event type isn't a visit (for example a contact reveal). That's fine. |
| `401` | The secret in Snitcher and LeadPilot don't match, or no secret is set in LeadPilot. Set them again (steps 5–6). |
| `503` | LeadPilot's background worker is down. Snitcher retries automatically (after 1 min, 5 min, 30 min, 2 h). |
| No response / timeout | The URL is wrong or not reachable from the internet (see the note in step 5). |

After a real visit, the company's people appear on the **Leads** page within a few minutes, with the **Visited your website** chip.

---

## Costs

- **Snitcher:** your plan (Scale from $199/month, billed yearly).
- **LeadPilot:** about **2 lead search credits per new company** (up to 2 people). Companies already looked at in the last 30 days cost nothing, and neither does tagging existing leads. Spending counts toward the monthly budget; when the budget is reached, new companies are only tagged, not searched.

## Good to know

- **Your own team's visits** can show up as your company. Snitcher's docs don't describe how to exclude your office. Ask Snitcher support, or put your own company in a segment your Automation excludes.
- **Internet providers and tiny companies** sometimes get identified as visitors. A segment filter on company size (step 7) keeps them out.
- **Only company-level visits are used.** Snitcher's person-level "contact reveal" events are ignored.
