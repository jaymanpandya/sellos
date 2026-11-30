# Group one as built (SOS-P6-16)

Flows 1 to 5 of `README.md` are authored as data in `sellos/whatsapp/bots/flows/*.json` (a name, a description, the templates the flow sends, and its graph). `sellos/whatsapp/bots/loader.py` puts them in the flow engine (`install()`): each becomes a Flow with a Published version, and a changed file becomes a new Published version with the old one Retired. Running it again changes nothing. There is no bot code: the loader only reads files. The builder (SOS-WA-4 on) opens the same data.

`install()` is not run on migrate: publishing a flow starts answering every new WhatsApp lead, so a Company Admin or Jayman runs it (SOS-WA-8 offers the starters in the builder).

| File | Flow | Starts on | Hands on to |
| --- | --- | --- | --- |
| `01_welcome_and_consent.json` | Welcome and consent | a new lead from WhatsApp | Buy: flow 2. Invest: flow 4. Sell, rent, partner, other: a person (flows 9 and 10 are SOS-P6-17, which changes these two options) |
| `01b_preferences.json` | Preferences | the word Preferences, when no question is open (a waiting question takes the message as its answer) | |
| `02_lead_qualification.json` | Lead qualification and routing | the Buy tap (`choice_buy`) | Investment: flow 4. Outside India: flow 3. Visit: flow 5 |
| `03_nri_buyer_intake.json` | NRI buyer intake | the tap `res_abroad` | a person for tax, legal or valuation questions |
| `04_investor_path.json` | Investor path | the taps `choice_invest`, `purpose_invest` | Visit: flow 5. A person for a promise or a tax question |
| `05_site_visit_booking.json` | Site visit booking and reminders | the tap `visit_yes` | a person to reschedule or for another time |

## How the flows meet the engine

* **Consent.** The button "I agree" is a phrase the channel already records as an opt in (`conversations.OPT_IN_PHRASES`), so a Consent Record is made by the channel before the flow goes on. Every task and handoff note a flow makes ends with `Consent: <status>.` (the lead's consent status is readable by a flow), so the advisor sees the warning. Nothing in a flow stops a call, an SMS or a task on consent. STOP is the engine's (SOS-WA-2).
* **Answers on the lead.** A question with `save_to` writes to the lead through its own validation (purpose, budget_to, configuration, preferred localities, timeline, possession, property type). The rest of the brief (funding, who decides, yield, horizon, NRI details) is appended to the lead's notes, as the designs say until fields exist.
* **Score.** Hot (timeline Immediate or Within 3 months, and own funds or a home loan), cold (timeline over 6 months, or funding not sure), otherwise warm. The score and its reason are in the notes and in the advisor's task, the stage moves to Qualified (hot, warm) or Nurture (cold).
* **Handoff.** Every question opts in to `on_no_answer: handoff`: a person who writes "talk to a person" (and similar words), or who gives two answers the question cannot use, gets one fixed sentence and the conversation goes to a person instead of a third try. An engine change of this task (`rules.asks_for_human`, `runner._take_answer`).
* **One flow hands on to another.** A tap that finishes a run (a choice whose next step ends) also starts the flow whose trigger is that tap (`triggers.on_inbound`). A choice typed in words counts as the tap.

## Not built, and why

These stay in the Gaps of each design. A flow cannot do them with the engine as it is.

* **Source codes** in the first message, **two roles on one number**, a first message from a number that already has a lead (flow 1 starts on a new lead only), **topics and call time preferences as fields** (Preferences go in the notes).
* **Routing by language, ticket size and advisor load**, a **score field**, an **alert within minutes** (the hot buyer gets a call task due at once, inside the calling hours), and a **suggested first reply**: the assignment rules of the company assign at intake.
* **NRI fields** (time zone, contact hours, home currency, funding route, NRI flag, Mumbai representative) are in the notes; the Client's country of residence is not written. Time zone conversion and slots from an advisor's calendar do not exist, so the call slots are four fixed windows "in your time" and the advisor confirms a time. No senior advisor role: the priority task goes to the assigned advisor.
* **Inventory options for the investor.** No step searches Project, Unit or Price List, so the flow makes the advisor's task to prepare up to three options with their price date and assumptions. A Shortlist is not written.
* **Visit slots** are three fixed times (tomorrow, in two days, in three days, 11 am), with no calendar. **Reminders** are one, the day before for a visit two or three days away; "two hours before" and the reminders of a visit made elsewhere need a scheduler on Site Visit time. **Confirm, reschedule and cancel** make a task for the agent; no step sets a Site Visit's confirmation or cancels it. **No show recovery** (B15) needs the visit's outcome, which a flow cannot read. **Location pin, parking note and who will meet them** are not fields.
* **The templates** (`welcome_and_consent`, `visit_reminder`, `visit_confirmation`, `visit_missed`) are registered as Pending approval. Until each is Approved by Meta, a send outside the 24 hour window is refused by the channel.
