# LeadPilot

**LeadPilot finds the right people to contact, writes to them like a person would, and tells you when someone is interested.**

It runs B2B outreach on LinkedIn and email. You describe what you sell and who you sell to; LeadPilot finds matching leads, researches each one, writes personal messages, sends them through the tools you already use, and sorts the replies. You stay in control of what goes out.

---

## How it works

1. **Tell it about your business.** Enter your website and LeadPilot drafts your profile: what you offer, your ideal customer, the problems you solve and your brand voice. You review and adjust it.
2. **It finds leads.** New leads come from Apollo every day, up to a daily limit you set, or from a spreadsheet you upload. Duplicates and people you never want to contact (customers, competitors, a do-not-contact list) are filtered out.
3. **It checks and scores them.** Email addresses are verified before anything is sent, and each lead gets a 0–100 score for how well it fits your ideal customer. Only leads above your minimum score move on.
4. **It researches each lead.** LeadPilot reads up on the company and the person: what they sell, recent news, hiring, what they post about. Every fact links to where it was found.
5. **It writes the messages.** A LinkedIn connection note and follow-ups, and a short email sequence, written in your voice and built on the research.
6. **It checks its own work.** Every message is checked for length, missing names, banned phrases and claims the research doesn't support. Messages that fail are rewritten once; anything still wrong waits for you.
7. **You approve, or let it run.** You choose between two modes:
   - **Copilot:** you read, edit and approve every lead's messages before they are sent.
   - **Autopilot:** messages that pass every check are sent without waiting.
8. **It sends through your tools.** LinkedIn messages go out through HeyReach and emails through Instantly, with email following a few days after LinkedIn. Until those are connected, you can download a spreadsheet and send it yourself.
9. **It handles the replies.** When someone replies on one channel, the other channel stops so they aren't contacted twice. Each reply is sorted into one of these:

   | Reply | What happens |
   | --- | --- |
   | Interested | The lead is marked interested and you get an alert by email and Slack |
   | Not now | A follow-up date is set |
   | Out of office, referral | It waits for you to look at |
   | Not interested | The lead is closed |
   | Unsubscribe | The lead is closed and never contacted again, on any channel |

   When LeadPilot isn't sure how to read a reply, it asks you instead of guessing.

---

## What you see

- **Dashboard:** interested leads this month, leads found and contacted, reply rate, replies week by week, where every lead is in the pipeline, what's waiting for you, and spend against your budget.
- **Leads:** every lead with its status, score and channels. Open one to see its details, research, messages and history.
- **Review:** the leads waiting for your approval, with their messages side by side, the issues the checks found, and Approve, Edit or Reject.
- **Sending:** what is ready to go on each channel, and spreadsheet downloads until your tools are connected.
- **Replies:** replies to check, all replies, and your interested leads with a spreadsheet export.
- **Onboarding:** your profile, connected tools, chosen campaigns and approval mode, step by step.

---

## What you need

| Tool | What it's for | Needed? |
| --- | --- | --- |
| Apollo | Finding new leads | Optional: you can upload spreadsheets instead |
| MillionVerifier | Checking email addresses before sending | Recommended |
| HeyReach | Sending on LinkedIn | To send automatically on LinkedIn |
| Instantly | Sending email | To send automatically by email |
| Slack | Alerts about interested replies | Optional: alerts also go by email |

You connect each tool by pasting its key on the Onboarding page. Keys are checked when you add them, stored encrypted, and never shown again.

---

## Cost and safety

- **You set a monthly budget.** LeadPilot warns your admins at 80% and stops paid steps when the budget is reached, until the next month.
- **Rough costs per lead:** about $0.20 for research, about $0.05 for writing and checking, and about one Apollo credit for each new person found.
- **Your data stays yours.** Each company's leads, messages and replies are kept separate from every other company's. Alerts never include the text of a reply.
- **Nobody is contacted twice by mistake.** A reply on one channel stops the other, unsubscribes apply everywhere, and leads you send by hand are recorded so they are never sent again.

---

## Status

LeadPilot's first version is built and tested end to end with simulated tools. The next step is a pilot with live HeyReach and Instantly campaigns.

---

## For developers

- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md): setup, running the pipeline by hand, operations and the pilot run
- [docs/WEBSITE_VISITORS.md](docs/WEBSITE_VISITORS.md): website visitor tracking (Snitcher script, webhook, test)
- [ARCHITECTURE.md](ARCHITECTURE.md): how the system is built
- [DESIGN.md](DESIGN.md): the visual design system
