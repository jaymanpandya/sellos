# SellOS launch checklist for Jayman

Written by Claude Code on 4 December 2026 from TASKS.md at that date. Go live is 1 January 2027. The Dec 20 items are
due 16 days from today and the Jan 1 items 28 days from today.

How to read it: every row is a task with status Waiting, so the build loop will never pick it. Each one needs a person.
When a task is done, mark it with `scripts/set-task-status.sh <ID> Complete`. Rows are ordered by date, then by how many
other tasks wait behind them (the "Unblocks" count includes everything downstream, even tasks that are not due yet).

Three things in TASKS.md that you should know before you start:

1. The build queue is not empty. SOS-P6-08 (listing scraper) and SOS-P1-14 (backups) are Not Started, tier Jan 1, with
   every dependency Complete, so the loop will pick them. SOS-P6-10 (Facebook capture) follows the scraper,
   SOS-P6-12 follows SOS-P1-14, and SOS-FIX-LISTS follows SOS-P6-12.
2. Four Waiting rows below depend on a task with Launch Later, which the loop never builds, so they cannot be finished as
   written: SOS-P7-12L (needs SOS-P7-12), SOS-P6-02A (needs SOS-P6-02), SOS-P6-06A (needs SOS-P6-06 and SOS-N15) and
   SOS-P6-13 (needs SOS-P6-07). Billing is Later on purpose, so for launch you can mark them Not Needed, or move the
   Later task up. The decision is yours.
3. SOS-P7-12L is the real alert email test, and its parent SOS-P7-12 (the email queue) is Later. Digests and mandate
   alerts by email (SOS-P7-11, SOS-P7-14, both Complete) rely on production mail, so SOS-P0-13 matters even if
   SOS-P7-12L is dropped.

## Part A. Waiting tasks, one row each

### Needed by Dec 20

| Task | Name | Who | What you must do or supply | Steps or command | How you will know it worked | Unblocks |
|---|---|---|---|---|---|---|
| SOS-P0-04 | Provision DigitalOcean | AMP Labs | Decide and write down the droplet sizes and monthly budget (the task names only the Bangalore region), give AMP Labs access to the DigitalOcean team, approve the spend. | 1) Send AMP Labs the sizes, budget and an invite to the DigitalOcean team. 2) AMP Labs builds staging and production droplets, firewall, MariaDB, Redis and a Spaces bucket, with SSH keys. 3) Ask for the port scan output: `nmap -Pn <server ip>`. 4) Ask them to reboot each server. | Port scan lists only the agreed ports. After a reboot MariaDB and Redis are running again. A backup file appears in the Spaces bucket the next morning. | 19 tasks. Everything on a server. Start first. |
| SOS-P0-06D | Install the bench on staging and production | AMP Labs | Nothing to supply beyond SOS-P0-04. Ask for proof. | AMP Labs runs `deploy/install-bench.sh --dry-run`, reads the plan, then `deploy/install-bench.sh --bench-dir ~/sellos-bench` on staging and production, creates two test sites on different subdomains and puts different content in each. | Each hostname shows only its own content. `bench version` shows the Frappe 16 version pinned in the script. | 15 tasks. Every live test of Plivo, voice, WhatsApp and the Pandya site. |
| SOS-P2-02L | Live test the Plivo adapter and webhook | You | Plivo account keys for India (auth id and token) and a real Indian phone. Needs SOS-P0-06D so Plivo can reach a public HTTPS address on staging. | 1) On the staging site sign in as Company Admin and open Company, Telephony (`/sellos/company/telephony`). 2) Enter the keys and press Test connection. 3) Place one call through the adapter to your phone. 4) Open the Call Log and the Plivo console. 5) Write every difference from the fake provider as an SOS-FIX task. | Test connection says success and shows no key. The phone rings. The Call Log row updates after the call and holds a recording link. | 5 tasks, including SOS-P2-13 and SOS-P5-07L. |
| SOS-N21BL | Run the Sarvam and Claude Haiku 5.5 comparison | You | Your Sarvam key, plus the other provider keys the script reads (Deepgram, ElevenLabs, Anthropic), the Sarvam chat model name, and the audio files the harness expects. | 1) Store each key in the Keychain without printing it, for example `security add-generic-password -s sellos_sarvam_key -a "$USER" -w` (it prompts). Names: `sellos_sarvam_key`, `sellos_deepgram_key`, `sellos_elevenlabs_key`, `sellos_anthropic_key`. 2) Write the model name on one line in `~/iespl-baseline/bakeoff/sarvam-llm-model.txt`. 3) Check `~/iespl-baseline/bakeoff/audio/*.wav`, `reference.tsv` and `llm-models.txt` exist. 4) In a terminal run `scripts/bakeoff.sh --live`. 5) Fill in `docs/bakeoff/voice-llm-rating-sheet.md`. 6) Write the chosen voice model in the SOS-N21 note. 7) `scripts/set-task-status.sh SOS-N21BL Complete`. | The run writes `voice-llm-results.md` with latencies, your rating sheet is complete, and the SOS-N21 note names one model. | 3 tasks. SOS-P5-07L cannot start without it. |
| SOS-P2-13 | Make and check test calls | You | Two real Indian phones and the Plivo statement for the test period. Needs SOS-P2-02L and SOS-P0-06D. | 1) Click to call from the app between your two phones. 2) Call the 022 number from a third phone and hang up before it is answered (the missed call). 3) Open the Call Log: the missed call should have made a Consent Record. 4) Compare the logged cost of each call with the Plivo statement. 5) Play each recording. | Click to call connects both phones. The missed call creates its Consent Record. Logged cost is within 2 percent of the Plivo statement. Every recording plays. | 3 tasks, including SOS-P2-14 (first caller and baseline). |
| SOS-P0-08D | Prove the deployment scripts on staging | AMP Labs | Create a release tag and choose who deploys. | 1) Tag a release, for example `git tag v1.0.0-rc1` on 1.0 and push the tag. 2) AMP Labs sets `SELLOS_STAGING_HOST` and runs `deploy/deploy.sh v1.0.0-rc1`, then `deploy/promote.sh v1.0.0-rc1`. 3) With two sites on staging they force a migration failure on one. 4) They follow the rollback steps in `docs/DEPLOYMENT.md` once. | The deploy stops at the failed site, prints `FAILED <site>: <reason>`, and leaves later sites untouched. The rollback leaves every site migrating cleanly. | 2 tasks. SOS-P1-14D, SOS-P6-12D. |
| SOS-P0-13 | Set up outgoing email in production | AMP Labs | Choose a transactional mail provider and approve its cost. Give AMP Labs access to the DNS zone for SPF and DKIM. | 1) AMP Labs creates the account and adds SPF and DKIM records on the sending domain. 2) They enter the SMTP or API settings on a company site (Company, Integrations, Email, `/sellos/company/integrations`). 3) Press Test connection and send a test message to a Gmail and an Outlook address. | The message arrives in the inbox, not spam, and the headers show `spf=pass` and `dkim=pass`. | 2 tasks. SOS-P1-11 and SOS-P7-12L. Also the digests and mandate alerts by email. |
| SOS-P5-07L | Live test the voice agent | You | Keys for the chosen speech, voice and language providers, your own Indian phones, and time: 50 supervised AI calls before 20 December. Needs SOS-N21BL, SOS-P2-02L and SOS-P0-06D. | 1) Enter the provider keys on the Voice agent settings of the staging site. 2) Call your own phones 50 times from the agent, using only the purposes allowed on the 022 number (site visit confirmation, follow up for an existing client). 3) For each call check the AI disclosure line comes first, ask for a human during the line and mid reply, and read the transcript. 4) Write the median and slowest response time. 5) Make an SOS-FIX task for each difference from the fakes. | 50 calls logged. Every transcript reviewed and written down. Disclosure first every time. Handover to a real phone works both times. Median time to first audio is recorded against the one second target. | 2 tasks. SOS-P5-08 (the pilot) and SOS-P5-09A. |
| SOS-P0-05D | Run the wildcard DNS and certificate setup on the real domain | AMP Labs | A DigitalOcean API token with DNS write on `interactivesoftwares.com`. Hand it to AMP Labs through a password manager, never chat. | 1) AMP Labs creates `/etc/sellos/do-token.env` (mode 0600, one line `SELLOS_DO_TOKEN=...`). 2) `deploy/wildcard_dns.py --ip <production ip> --email <ops email> --dry-run`, read it. 3) Run it again with the token in the environment and without `--dry-run`. | `dig +short test1.sellos.interactivesoftwares.com` returns the server. `curl -sI https://test1.sellos.interactivesoftwares.com` and the same for `test2` show a valid certificate. `systemctl list-timers` lists the renewal timer. | 1 task, SOS-P1-11. |
| SOS-P1-11 | Create the Pandya Realtors site | AMP Labs, Claude Code | Pandya branding (logo, colours, company name), the list of users with email and role. Needs SOS-P0-05D, SOS-P0-06D, SOS-P0-13. | 1) Platform Admin on the control site creates the Pandya tenant. 2) The provisioning worker makes the site and Company Admin. 3) Company Admin adds users and applies the branding. 4) You sign in as each role. | Site opens over HTTPS at its subdomain. Admin and agent users exist. Branding shows. Each role sees its own screens. | Nothing in the task list, but it is go live itself. |

### Needed by Jan 1

| Task | Name | Who | What you must do or supply | Steps or command | How you will know it worked | Unblocks |
|---|---|---|---|---|---|---|
| SOS-P1-14D | Nightly backups to Spaces and a restore proven on staging | AMP Labs | Spaces access key and secret given to AMP Labs through a password manager. Needs SOS-P1-14 built first (it is Not Started and the loop will build it). | 1) After SOS-P1-14 is Complete, AMP Labs schedules its backup command on production with cron or a systemd timer. 2) They run its restore command to bring a Pandya test site up on staging. 3) Compare record counts of the original and the restored site. | One backup per site in Spaces each night, 30 days kept. The restored site has the same counts. | 3 tasks. SOS-P0-12, SOS-P6-12D. |
| SOS-P2-14 | Onboard the first caller and start the baseline | You | Pick the first caller and give them 4 weeks. Needs SOS-P2-13. | 1) Create the caller's agent user. 2) Train on the caller queue and the script. 3) The caller works from the queue and reads each lead's consent warning. 4) Pull the weekly baseline report from Reports, Calls (`/sellos/reports/calls`) once a week. | Four weekly reports exist. Note: four weeks from 1 January ends on 29 January, so the pilot decision lands in February. | 2 tasks. SOS-P5-08, SOS-P5-09A. |
| SOS-N23V | Complete Meta business verification | You | Your Meta business account, the company's legal documents (registration certificate, GST, address proof, website domain). This takes days to weeks, so start now even though it is tiered Jan 1. | 1) Open business.facebook.com, Business settings, Security centre, Start verification. 2) Upload the documents and verify the domain. 3) Answer the confirmation call or email. | The security centre shows the business as Verified. | 1 task, SOS-P6-11L. Also the WhatsApp go live (see Part C). |
| SOS-P3-01L | Ingest the first real batch from the chosen source | You | LegiScore API key, the ready reckoner rates file, and written answers from LegiScore on four questions: store results permanently, use in derived analytics, show derived figures to several companies, and upstream terms. | 1) Sign in as Platform Admin on the control site, open Market data (`/sellos/control/market-data`). 2) Paste the key in the Market data source panel. 3) Run the first small batch (docs/LEGISCORE.md suggests 20 buildings, up to 3,000 credits). 4) Note the balance before and after. 5) Load the ready reckoner file. | Records appear in the raw transaction table. Credit price per year of Index II and per RERA check is recorded from the panel balance. LegiScore's written reply is on file. | 1 task, SOS-P3-13. |
| SOS-P3-04A | Supply and verify the corridor micro markets and buildings | You | The Bandra to Andheri micro market boundaries and the seed list of buildings, in the file format of SOS-P3-04. | 1) On the Pandya site open Buildings (`/sellos/inventory/buildings`). 2) Use Load a list for the micro markets, then for the buildings. 3) Review each system built building (name, CTS, RERA, micro market) and Confirm or Correct. 4) Confirm twenty. | Micro Markets card is above zero, Confirmed shows 20 or more, each correction is in the building's change history. In the demo today all three counts are zero. | 1 task, SOS-P3-13. |
| SOS-P5-08 | Run the AI pilot | You | 400 AI calls over about four weeks, limited to site visit confirmations and follow ups for existing clients. Needs SOS-P5-07L and SOS-P2-14. | Review transcripts weekly and keep the weekly review log. Any complaint stops the pilot. | 400 calls done or a recorded reason for stopping. Zero complaints. Not possible before late January. | 1 task, SOS-P5-09A. |
| SOS-P5-10 | Commission a security review | AMP Labs | Choose the reviewer and approve the cost. | Brief the reviewer to cover API methods, roles, company isolation, file uploads, webhooks and secrets. They rate findings, you fix all highs and add a regression test for each. | A written report. Every high finding has a regression test. | 1 task, SOS-P6-14 (parked). Recommended before real customer data goes live all the same. |
| SOS-P6-02A | Approve the plan limits and prices | You | A decision. Needs SOS-P6-02, which is Launch Later. | Read the proposal in SOS-P6-02, approve or change the limits and prices in writing. | The data file holds your values. | 1 task. Not needed to go live (not selling yet). |
| SOS-P6-06A | The accountant approves sample invoices | Accountant | Needs SOS-N15 and SOS-P6-06, both Launch Later. | Accountant confirms the GST fields and approves sample invoices. | Written approval of an Indian invoice, an overseas invoice and a credit note. | 1 task. Not needed to go live. |
| SOS-P6-12D | Restore, upgrade and load tests on staging | AMP Labs, You | Needs SOS-P6-12 built (Not Started), SOS-P0-08D and SOS-P1-14D. | Run the scripts of SOS-P6-12: full restore, rolling upgrade across 20 test sites, load test with 50 users. | One site restored within 1 hour. No data lost in the upgrade. 95 percent of list screens under 1 second. | 1 task, SOS-P6-14 (parked). |
| SOS-P6-13 | Prepare legal terms and the support process | You, Counsel | Needs SOS-P6-07, Launch Later. The terms and privacy policy and data processing text, a support channel and a status page. | Counsel writes the texts, you enter them in the Legal and Support section (SOS-P6-18, Later). | Counsel's written approval. A live status page. | 1 task, SOS-P6-14 (parked). Needed only when an outside agency joins. |
| SOS-P0-12 | Set up monitoring and alerts | AMP Labs | Name the people who get alerts (email and a phone number for each). Needs SOS-P1-14D. | AMP Labs sets an uptime check per site hostname, alerts on errors, disk over 80 percent and a failed backup. | Stop a service on staging and an alert reaches a named person within 5 minutes. | Nothing downstream. Required for a safe go live. |
| SOS-P1-10 | Connect the Pandya website forms | AMP Labs | Access to the WordPress site, the Lead intake key (Campaign forms page, `/sellos/campaign-forms`), and the default consent wording from SOS-N22 (Complete). | Point each form handler at the intake endpoint with the key in the header, show the consent wording beside each form, keep the website's own copy of the lead, retry and alert on failure. | Submit a form on the website and see the lead in SellOS within a minute. | Nothing downstream. This is how Pandya's enquiries arrive. |
| SOS-P3-10L | Live test the agent assistant with the real language model | You | Anthropic key. | On the Pandya site save the key in Integrations, AI model (`/sellos/company/integrations`), then ask the scripted question set and one unknown building question at `/sellos/inventory/assistant`. | Every answer cites its records. An unknown building gets a refusal and no number. Party names stay hidden. | None. |
| SOS-P3-13 | Load and verify five years of data | You | Export files, LegiScore credits (about 45,000 for the corridor by docs/LEGISCORE.md, a rupee price is not stated yet), verified buildings. Needs SOS-P3-01L and SOS-P3-04A. | Load in overnight batches. Check 50 records against Index II. | An audit report listing the sample, accuracy and discrepancies. | None. |
| SOS-P3-17L | Check the PDF reader on a real Index II abstract and a real disclosure | You | One real Index II abstract PDF, one real sold and booked inventory disclosure PDF, Sarvam key. | Run both through the normaliser and Sarvam Vision, compare figures with the page, record in `docs/MARKET_DATA.md`. | A recorded result per reader per file, and a chosen reader, or manual entry stays. | None. |
| SOS-P4-09 | Switch the website to read listings from SellOS | AMP Labs | WordPress access and a Listings read key. | Build the theme or plugin snippet that renders from the listings endpoint, keeps the last good copy, and removes an unpublished listing within 15 minutes. | Toggle a listing and see it appear and vanish on the site. Simulate an outage and see the last good copy. | None. |
| SOS-P5-09A | Record the AI go or no go decision | You | Needs SOS-P5-08. | Run the comparison report of SOS-P5-09 against the baseline and write the decision with reasons. | Recorded decision. | None. Falls after go live. |
| SOS-P6-08L | Run one scraper adapter against a real portal | You | Needs SOS-P6-08 built first. | Run one adapter on one micro market, compare the review queue with the portal's pages, record misses. | A recorded comparison, and any captcha or block noted. | None. |
| SOS-P6-09 | Review each portal's terms | You, Counsel | A note only, not a gate. | Read each portal's terms and record a decision per source. | A decision log. | None. |
| SOS-P6-10L | Live test the Facebook capture assist | You | Your own Facebook sign in. Needs SOS-P6-10 built first. | Save 20 real group posts with the assist and check each. | Each saved in two taps and a draft appears in the review queue. | None. |
| SOS-P6-11L | Live test WhatsApp on a real number | You | A real test number, Meta Cloud API token, phone number ID, app secret, verify token. Needs SOS-N23V and SOS-P0-06D. | 1) Enter them on Integrations, WhatsApp, press Test connection. 2) Paste the Webhook URL shown there into Meta (the staging URL, not the demo). 3) From your phone: write in, opt in, send STOP, write again. 4) Hand a conversation to a human. | Inbound message makes a lead. Opt in makes a Consent Record. STOP is recorded as Opted out, gets one confirmation reply and an advisor task, suppresses unprompted sends, and a later message from you still gets a reply. | None. |
| SOS-P7-12L | Send a real alert email from a company site | AMP Labs | Needs SOS-P7-12 (Later) and SOS-P0-13. | See the Later note at the top. | Message headers. | None. |

### Scheduled by Claude in chat (not yours)

| Task | When | What |
|---|---|---|
| SOS-REG-A | about 24 November | Overdue. Not yet run, status still Waiting. |
| SOS-REG-B | about 12 December | Clickthrough regression report at `docs/regression/reg-b.md`. |
| SOS-REG-C | about 18 December | Report at `docs/regression/reg-c.md`. |
| SOS-REG-L | about 29 December | Launch regression, depends on every task not Not Needed, Parked or Later. It will wait on the Waiting rows above. |

### Parked and Not Needed (nothing to do now)

SOS-N14 (Razorpay and Stripe accounts), SOS-P6-03L, SOS-P6-15L and SOS-P6-14 are Parked because you are not selling yet.
SOS-N08 (SMS header) is Parked with the Tata DLT route. SOS-N02 to SOS-N07, SOS-N09 to SOS-N13, SOS-N16 to SOS-N18,
SOS-P2-12, SOS-P4-10 and SOS-REG-0 to SOS-REG-6 are Not Needed.

## Part B. The MUST features, opened in the demo

Signed in as the Pandya BOM Company Admin on `http://sellos_tenant_demobom.localhost:8006` on 4 December 2026. A screen
counts as opened only if I loaded it and read it. I did not press any Test connection button, send any message or
enter any key.

| Feature | URL (under `/sellos`) | What I saw and what works | What needs a real key or real data |
|---|---|---|---|
| Integrations screen | `/company/integrations` | Opens. Seven cards: WhatsApp (shows keys saved, ending SAPP and cret, status Not tested, webhook URL shown), Meta Lead Ads (Not set), Email (Not set), DocuSeal (Not set), LegiScore (Not set), AI model (Not set, default claude-haiku-5-5), Plivo and voice (Set, link to Telephony). Each has Test connection and Save. | Every Test connection needs a real key. Email and Meta Lead Ads and DocuSeal and LegiScore keys are not set in the demo. |
| WhatsApp bots, flow list | `/crm/flows` | Opens. One flow in the list, "Primary Validation", status Draft, no published version. Buttons for Starter workflows, Run log, New flow. | Nothing answers anyone until a flow is published and a real number is connected. |
| Ten starter bots | `/crm/flows/starters` | Opens and lists all ten starters (welcome and consent, qualification and routing, NRI buyer, investor, site visit booking, post visit feedback, cold lead nurture, human handoff, seller intake, partner and referrer), each with a Use this starter button. I did not press it. | Sending needs a real WhatsApp number and approved templates. |
| Visual flow builder | `/crm/flows/FLOW-03836` | Opens. Shows the step palette (Send a message, template, Ask a question, Branch, Wait, Update the lead, Create a task, Book a site visit, Follow up, Assign, Hand off, Ask the AI, End), zoom controls, and a trigger panel with keyword settings. I did not drag, save or publish. | Ask the AI needs the AI model key. Running needs a connected number. |
| Campaign forms | `/campaign-forms` | Opens. Shows the Lead intake key section with Make a new key (it warns the old key stops), New campaign form, and "No campaign forms yet". I did not create a form. | A form on a real website needs the WordPress embed (SOS-P1-10 and SOS-P4-12 live side). |
| Mandate expiry | `/crm/mandates/ending` | Opens and works with seeded data: 2 expired mandates (Simran Chadha, 16 Apr 2026, ended 232 days ago; Navdeep Ahluwalia, 7 Jul 2026, ended 150 days ago), agent filter, status Expired. Nothing is in the next 30 days. | The 30, 15 and 7 day alerts by email need production mail (SOS-P0-13). |
| Mandate and agent digest | none | There is no screen for it. I searched the web app source and found no digest page, and the Company settings page shows only note types. The digest is a scheduled job that sends email (code in the backend, DocType Digest Preference). So I could not open it, and I cannot tell you the send time setting or the per user on and off switch are reachable by a Company Admin in the web app. | Email needs SOS-P0-13. |
| Micro market master | `/inventory/buildings` | Opens, with Needs review 0, Confirmed 0, Micro markets 0, Add building, Add micro market, Load a list. The demo has no buildings or micro markets, so I saw empty states only. | Needs the real Bandra to Andheri file (SOS-P3-04A). |
| Valuation and comparables | `/inventory/projects/PRJ-00003/market` | The project page has a Market profile link and the page opens, but says "No market data yet: none of this project's buildings is linked to market data". So I saw no valuation range and no comparables, only the empty state. I did not open a listing's comparables panel. | Needs buildings linked to loaded transactions (SOS-P3-01L, SOS-P3-04A, SOS-P3-13). |
| Market assistant | `/inventory/assistant` | Opens with the question box. I did not ask a question. | Needs the Anthropic key (SOS-P3-10L) and market records. |
| Market data panel | `/control/market-data` | Not opened as asked. As a Company Admin it correctly answers "No access", because it is for the Platform Admin on the control site. | Needs the LegiScore key and the Platform Admin sign in. |
| LegiScore adapters | none | No screen of their own. The key is entered in the LegiScore card on Integrations (opened) and the Market data panel (not opened). | All real use needs the key (SOS-P3-01L). |
| Listing scraper | none | Does not exist yet. SOS-P6-08 is Not Started, so there is no screen to open. | Real portal run is SOS-P6-08L. |
| Facebook capture | none | Does not exist yet. SOS-P6-10 is Not Started, so there is no screen to open. | Real posts are SOS-P6-10L. |

Also opened and working with seeded data: Home, Inventory (12 projects, 796 units) and Listings (50 published).

## Part C. What go live needs that no task covers

The proposed tasks are added to TASKS.md under "Proposed by Claude Code on 4 December 2026" with status Not Started and
Launch Later, so the loop cannot pick them. To approve one, change its Launch line to the tier shown in its "Proposed
launch tier" line. To drop one, delete its block. Points are my estimate.

| Order | ID | Title | Owner | Points | Proposed tier |
|---|---|---|---|---|---|
| 1 | SOS-GL-1 | Write the go live runbook and the production readiness check | Claude Code | 3 | Dec 20 |
| 2 | SOS-GL-2 | Start Meta WhatsApp go live: display name, number, templates, permanent token | You | 3 | Dec 20 |
| 3 | SOS-GL-3 | Prepare the WhatsApp template submission pack | Claude Code | 2 | Dec 20 |
| 4 | SOS-GL-4 | Run the production services: workers, scheduler, voice agent, restarts, logs | AMP Labs | 3 | Dec 20 |
| 5 | SOS-GL-5 | Supply the current CRM export and answer the migration questions | You | 1 | Dec 20 |
| 6 | SOS-GL-6 | Build the CRM migration with a dry run report | Claude Code | 5 | Dec 20 |
| 7 | SOS-GL-7 | Domain for the Pandya company and the website: DNS, SSL, CORS | AMP Labs, You | 2 | Dec 20 |
| 8 | SOS-GL-8 | Error reporting without personal data | Claude Code, AMP Labs | 3 | Jan 1 |
| 9 | SOS-GL-9 | Offsite encrypted backup copy and a restore drill you watch | AMP Labs, You | 2 | Jan 1 |
| 10 | SOS-GL-10 | Write the user guides and in app help for each role | Claude Code | 3 | Jan 1 |
| 11 | SOS-GL-11 | Staging rehearsal of the migration, then the production cutover | AMP Labs, You | 3 | Jan 1 |
| 12 | SOS-GL-12 | Train the Pandya team and run the first two weeks of support | You | 3 | Jan 1 |
| 13 | SOS-GL-13 | Incident and on call runbook | You, AMP Labs | 1 | Jan 1 |
| 14 | SOS-GL-14 | Data protection basics for Pandya: notice, retention and breach steps | You, Counsel | 2 | Jan 1 |
| 15 | SOS-GL-15 | Go or no go meeting and the cutover day plan with rollback | You | 2 | Jan 1 |

Total 38 points. The order is the dependency order: runbook first, then servers and services, then the domain, then the
migration, then the rehearsal and training, then the go or no go.
