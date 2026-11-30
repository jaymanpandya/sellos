# Group two as built (SOS-P6-17)

Flows 6 to 10 of `README.md` are authored as data in `sellos/whatsapp/bots/flows/*.json`, next to group one, and `sellos/whatsapp/bots/loader.py` puts them in the flow engine (`install()`): each becomes a Flow with a Published version. There is no bot code. With group one, all ten flows are Published. The builder opens the same data.

| File | Flow | Starts on | Hands on to |
| --- | --- | --- | --- |
| `06_post_visit_feedback.json` | Post visit feedback | the lead moving to Site visit done; asks after 3 hours | Not for me, with agreement: stage Nurture (flow 7). A person on request |
| `07_cold_lead_nurture.json` | Cold lead nurture and reactivation | the lead moving to Nurture | Notes after 7, 21 and 35 days. Left in Nurture, or paused: ends. Three unanswered notes: Closed lost, reason "No longer looking" |
| `07b_nurture_revive.json` | Nurture revive | the words "Show me options" from a lead in Nurture | Stage Contacted and a call task |
| `07c_nurture_pause.json` | Nurture pause | the words "Not now" from a lead in Nurture | Writes "Nurture paused" in the notes, which every later check reads |
| `08_human_handoff.json` | Human handoff | words about a discount, an offer, a payment, a refund, a dispute, a complaint, tax, legal or valuation | The AI step sorts the message; each kind gets a fixed reply, an advisor task with the reason and a handoff |
| `09_seller_intake.json` | Seller intake | the Sell choice of flow 1 | Notes, a task and an optional valuation Site Visit |
| `10_partner_registration_and_status.json` | Partner and referrer registration and status | the Partner choice of flow 1 | A task for the advisor, a person to become a partner |

Flow 1 now ends on Sell and Partner so flows 9 and 10 start from the tap. Request for a person and two unusable answers are the engine's rule in every flow (`rules.asks_for_human`, SOS-P6-16).

## How the flows meet the engine

* **Consent.** Every send goes through the consent function (`conversations.send`), which links a Consent Check to the message. Nurture notes and every advisor task end with `Consent: <status>.`, so the status and its warning are recorded where the advisor looks. Nothing in a flow stops a call or an SMS.
* **STOP is the engine's.** A STOP ends the runs, sends the one confirmation, makes the advisor task and records Opted out. A time wait that ends after a STOP sends nothing (the nurture sequence, the feedback message), and a reply to the person's own message still goes. Tested for flows 6, 7, 8, 9 and 10.
* **Outside the 24 hour window** the feedback and nurture messages fall back to the templates `visit_feedback`, `market_note` and `new_launch`, registered as Pending approval until Meta approves them.
* **One engine change.** The update lead step takes an optional `lost_reason` with its stage, so a flow can move a lead to a Lost stage (the move needs a reason).

## Not built, and why

These stay in the Gaps of each design.

* **Visit outcome and delay.** The feedback flow starts on the lead reaching Site visit done, not on the visit's own outcome, and the Site Visit's outcome is not written. Objections go in the notes, not tags. No anger detection in flow 6: the handoff flow's words catch an angry message.
* **Nurture content.** No inventory search, so the hooks are a market note and a new launch note, not a named matching unit. No weekly cap across messages, quiet hours or a "quiet since" detection: the cadence is the waits. A pause lasts until a person edits the notes. A reply other than the two phrases goes to the advisor through the usual flows.
* **Handoff.** No business hours, duty or senior advisor, manager alert target, Return to bot or inbox claim. Anger makes a task for the assigned advisor.
* **Seller intake.** The engine has no step that makes a Property or a seller pipeline lead, so the answers go in the lead's notes and a valuation Site Visit is booked. No masking of a pasted PAN, no secure upload link, no price question handled mid intake.
* **Partner flow.** The engine has no step that calls the partner registration method (SOS-P7-02), and a sender cannot be identified as a registered partner. The flow takes the client's details and the "client agreed" answer into a task for the advisor, who registers through the partner screen. It says protection starts on approval and never that the client is protected. Status is answered by a person. No status push, no duplicate sentence, no 20 per hour limit in chat.
