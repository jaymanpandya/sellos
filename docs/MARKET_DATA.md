# Market data source adapters (SOS-P3-01)

Market data lives on the control site (SOS-SETUP-34, question 8). A source is wherever registration
records come from. One adapter interface lets SellOS work with whichever source is secured.

## The interface (`sellos/intel/adapters.py`)

* `fetch_batch(cursor=None)` returns a `Batch(records, next_cursor)`. `next_cursor` is None on the last batch.
* `map_fields(raw)` returns the canonical record, or raises `RecordError` (the record is rejected and
  counted, the run goes on). `SourceError` means the source cannot be read at all: the run fails.
* A new adapter subclasses `SourceAdapter`, sets `kind`, is registered with `adapters.register` and is
  added to the Adapter options of Market Source.

## Canonical shape

`source_record_id` and `registration_date` are required; `document_type`, `sro_office`, `district`,
`locality`, `property_description`, `survey_number`, `area_sqft`, `consideration_amount`,
`market_value` and `stamp_duty` are optional. Dates are `YYYY-MM-DD`, `DD-MM-YYYY` or `DD/MM/YYYY`;
rupee amounts may carry commas. No party names or other personal data are carried.

## The file adapter

A CSV (header row of canonical names, extra columns ignored) or a JSON list (or `{"records": [...]}`),
placed in the control site's private files folder and named in the Market Source. Read in batches of 500.

## Runs, schedule and alerts (`sellos/intel/runner.py`)

* A Market Source has an adapter, a file name, Enabled and a Frequency (Hourly, Daily, Weekly).
  `run_scheduled` runs hourly from the scheduler, on the control site only, and runs each enabled
  source whose next run has come.
* Each run is a Market Source Run: batches, records read, accepted and rejected, the first 20 rejected
  records with their reasons, and the error of a failed run.
* A run fails when the source cannot be read or when every record read was rejected. It alerts every
  enabled Platform Admin once, with an App Notification "Market data run failed".
* Accepted records go to the sink, as `(raw, mapped)` pairs: by default the raw transaction table below.
  `runner.set_sink(None)` makes a run count records and store none.

The adapters only read what they are given. They never solve a captcha or go round an access control.
The real source's adapter and its first batch are SOS-P3-01L. `FakeSource` (`sellos/intel/fake_source.py`)
feeds the tests.

## The raw transaction table (SOS-P3-02, `sellos/intel/raw_store.py`)

Every accepted record is stored as received in the Raw Transaction DocType on the control site: the
canonical fields as the source gave them (`raw_record`, JSON), the Market Source, the fetch time and a
SHA-256 hash of the record. Other columns of a file are dropped before hashing. A row is written once and
never changed or deleted, so cleaning (SOS-P3-03) can always be repeated from it.

* **No duplicates.** The duplicate check key is the hash of the source and the record's hash. Running the
  same file again adds nothing. A source's corrected record has a different hash, so it is stored beside
  the original.
* **Reading.** A company site never holds these rows. `sellos.intel.api.list_raw_transactions` (Platform
  Admin, control site only, pages of at most 200) is the one way to read them.

## The normaliser (SOS-P3-03, `sellos/intel/normaliser.py`, `marathi.py`, `normalise_store.py`)

`normaliser.normalise(record)` cleans one raw record, with no database. `normalise_store.normalise_pending`
runs it over the raw table on the control site and writes the results; the raw row is never touched.

* **English, original kept.** Marathi text is translated from a glossary (document types, property words,
  well known Pune and Mumbai places) and any other Devanagari word is transliterated by rule. The original
  text and area are kept in the Normalised Transaction's `original_fields`, and in the raw row.
* **Dates** become YYYY-MM-DD (day first; Devanagari digits and Marathi month names understood). A date out
  of range (before 1980 or more than a year ahead) is unreadable.
* **Money** (consideration, market value, stamp duty) becomes rupees: commas, Rs, the rupee sign, `/-`,
  lakh, crore and the Marathi words are understood. `-`, `NA` and `nil` mean no figure.
* **Area** becomes carpet square feet, with the rule in `area_rule`: sq ft or sq m as given (carpet), built
  up divided by 1.2, super built up divided by 1.4, and land units (guntha, acre, hectare, are) converted
  with no carpet adjustment. The two ratios are constants in the module.
* **Review list.** A record with any unreadable date, amount or area gets no Normalised Transaction and one
  Normaliser Review entry (status Open, the fields and why). A later run that can read it writes the clean
  record and marks the entry Resolved. `normalise_pending(force=True)` repeats the cleaning for every record.
* **Golden file.** `sellos/intel/golden_normaliser.json` has 100 synthetic records (92 readable, 8 not) and
  the gate needs at least 95 percent of fields correct. The check on real data is SOS-P3-13.

## LegiScore (decided by Jayman, 24 November 2026; SOS-P3-14 to SOS-P3-17)

The registration data source is LegiScore (https://legiscore.in/docs, base `https://legiscore.in/api/v1`,
Bearer key). It is a per property or per project lookup service, not a bulk feed. SOS-N12 (a request to
the Department) is Not Needed.

* **Panel (SOS-P3-14).** The Platform Admin enters the API key (stored encrypted, shown masked, never in
  code, logs, fixtures or chat), reads the credit balance (`GET /api/v1/search/credits`), sets a monthly
  credit budget and a per run cap, and confirms before any spend.
* **Index II (SOS-P3-15).** `index2_property` for Maharashtra, per building from its CTS numbers, one year
  at a time. District, tahsil and village are resolved by name through the lookups and never enumerated;
  Mumbai uses the Mumbai tab with `area_name`. One raw row per registered document, each result PDF a
  private file. A timed out year is "not searched" and a search at the 25 PDF cap is "truncated", never zero.
* **RERA (SOS-P3-16).** `rera_check` (not `rera_single`, which is replaced) per Project with a RERA number,
  on a schedule Jayman sets. The summary PDF and the latest sold and booked inventory disclosure PDF are
  private files, and each run takes a dated snapshot of the parsed figures.
* **Review (SOS-P3-17).** Extracted figures wait in a review queue. Nothing feeds the Property Matcher or a
  published view before approval. The reader (the normaliser or Sarvam Vision) is chosen after
  SOS-P3-17L's check on real PDFs; SOS-P3-03's normaliser parses text and reads no PDF.
* **Calls.** Every submit sends an `Idempotency-Key`. A search is polled every 5 to 10 seconds for up to
  20 minutes; there is no callback endpoint. No test and no loop run calls LegiScore: tests use saved
  responses in `sellos/intel/fixtures/legiscore/`.
* **Who sees what.** Parties' names stay on the control site (SOS-P3-12). Company sites and the Property
  Matcher get building level and project level figures only.
* **Open questions** (recorded by SOS-P3-01L with LegiScore's written answers): permanent storage, use in
  derived analytics and matching, showing derived figures to several customer companies, and the terms of
  its upstream sources.

* **Limits and cost** (27 November 2026): `docs/LEGISCORE.md` has the rate limits, credit prices, timeouts, the
  balance call and a worked cost for the Bandra to Andheri corridor. There is no bulk or area listing: buildings
  come from reviewed seed lists (SOS-P3-04) and are enriched one at a time.

## The building and micro market master (SOS-P3-04, `sellos/intel/markets.py`, `buildings.py`, `platform_master.py`)

Decided by Jayman, 27 November 2026. Micro markets are data, never code, and SellOS is sold across India, the UAE and
Australia (only India's data adapter is built for 1 January).

* **Two layers.** The control site holds a platform master of buildings (Platform Building, curated by the Platform
  Admin, seeded from the corridor sample with `load_platform_master`). Each company site holds its own Micro Markets
  and Buildings, a building optionally linked to a platform building by its `platform_building` id. A company's micro
  market only groups its own buildings, so it can rename, split, merge and archive without touching another company or the
  platform master. A building that is not on the master has no market data until it is linked.
* **Micro Market.** Name, country, city or region, an optional GeoJSON boundary (`geo.py` checks it), status Active or
  Archived and a history. Two active markets of one country never share a name. A rename, a boundary change, a split,
  a merge, an archive and a restore each add a history line. Nothing is deleted.
* **Split and merge.** A split archives the old market, makes two new ones (each remembers `split_from`) and moves every
  building to one of them. A merge moves a market's buildings into the other and archives it (`merged_into`). Each building
  keeps a list of the micro markets it belonged to, with from and until times and the reason (Added, Moved, Corrected, Split,
  Merged). An archive is refused while buildings remain.
* **From a file.** `load_micro_markets` reads `{"markets": [{name, country, parent, boundary}]}` and updates a market of the
  same name and country instead of doubling it. `sellos/intel/fixtures/corridor_bandra_andheri.json` is a sample for the tests and
  Pandya's first set, with rough boundary boxes and made up buildings. It is not a rule; the real boundaries and buildings are
  SOS-P3-04A. Nothing loads by itself, so the Ahmedabad demo company holds nothing real.
* **Building.** Name, micro market, optional project and country. India: CTS numbers (several), village, tahsil, district and
  RERA number. Optional, stored and shown only: UAE community and DLD number, Australian lot and plan. Which identifiers show
  follows the country (`fixtures/identifier_profiles.json`, data, not code).
* **Seed list.** `load_building_seed_list` takes a CSV with a header (name, RERA, CTS, village, tahsil, district, micro market)
  or one name a line, and makes buildings that Need review. The same list twice adds nothing. It never calls LegiScore.
* **Review.** The Buildings screen lists the buildings with name, CTS, RERA and micro market. A Company Admin or Agent corrects
  a field (a Building Correction keeps the field, old and new value, who and when) or confirms the building. Only Confirmed
  buildings are returned by `buildings.confirmed_buildings`, which is what the Property Matcher and the roll ups use.

## Nightly figures (SOS-P3-07)

`sellos.intel.nightly.run_nightly`, hooked to the daily scheduler on the control site, computes the rate per
square foot of every normalised record (Transaction Rate), then for each platform building the median, mean, lowest
and highest rate of its sales over rolling 3, 6 and 12 months and over all time, with the trend against the
previous window of the same length (Building Rate Stat). Only records the matcher matched to a building and the
outlier check cleared count; every other record keeps its rate and says why it was left out. The maths is in
`sellos.intel.rates`. A run is a Market Job Run. It is repeatable (a second run for the same date changes
nothing), and it fails, and alerts every enabled Platform Admin (event "Market job failed"), on an error or when it
takes longer than the 2 hour window.

## Comparables and profiles (SOS-P3-08)

`sellos.intel.comparables_api.get_comparables` and `get_market_profile` (Company Admin, Sales Manager, Agent) answer for a
building, a project or a micro market; the screens are the building profile (`/inventory/buildings/<name>/market`, from the row
menu of the Buildings screen) and the project profile (`/inventory/projects/<name>/market`, from the project page).

* **Comparables.** A registration the matcher tied to a platform building and the outlier check cleared, with its rate per
  square foot (SOS-P3-07), where the document type is a sale. `intel/fixtures/sale_kinds.json` says which are: an agreement
  for sale is Primary, a sale deed is Resale; a gift, mortgage or lease is not a comparable. Filters: carpet area
  (`min_area`, `max_area`), floor (`min_floor`, `max_floor`, read from the property description; a record with no readable
  floor is left out when a floor filter is given), date (`from_date`, `to_date`) and type (`sale_kind`, `document_type`).
  Unknown filters are refused. A page is at most 100 rows. No party's name is read or returned.
* **Profile.** Five periods of twelve months ending today: sale count, median rate, total consideration and the change on the
  older period; the five year change; resale against primary (median rates, five years); the market rate (median of the last
  twelve months, or of five years when there is no sale in twelve) against the ready reckoner rate for the locality of the
  platform building (`area_name`), as a percent. The maths is in `sellos/intel/profiles.py`.
* **Every figure links to its records.** Each figure carries `link`, the filters that return exactly the sales behind it
  (the screen shows them in the comparables list), and the reckoner figure names its rate record and the file it came from.
* **Ready reckoner.** `sellos.intel.reckoner.load_ready_reckoner(file_name)` (Platform Admin, control site only, POST) reads a
  CSV or JSON file from the control site's private files folder through the file adapter (`ReckonerFileAdapter` is a
  `FileAdapter` with its own columns: `locality`, `property_type`, `rate`, `unit` sqft or sqm, `effective_from`). A rate per
  square metre is stored per square foot. Each row is a Ready Reckoner Rate; loading a file again changes nothing, a new
  year's rate is a new row, and the rate in force on a date is the latest one on or before it. `intel/fixtures/ready_reckoner_sample.csv`
  is the sample the tests use; the real file is Jayman's.
* **Where the rows are read.** `comparables.read_sales` reads the market data tables of the site it runs on, and is the only
  place that does. The feed that carries the control site's building level figures to a company site (a role checked API,
  SOS-SETUP-34 question 8) is not built by this task, so on a company site the tables are empty until it is, and every profile
  says "No market data yet" or "No registered sales yet". When the feed arrives, only `read_sales` changes.

## Valuation range (SOS-P3-09)

`sellos.intel.comparables_api.get_valuation(kind, name, area_sqft, sale_kind, as_of)` (Company Admin, Sales Manager, Agent) gives a low,
middle and high price for a property of that carpet area in a building, project or micro market the user may read, and the card
"Valuation range" on the market profile shows it. The method is in `sellos/intel/valuation.py` and is returned with every answer:

* The comparables are the sales (SOS-P3-08) of the last 24 months up to the valuation date whose carpet area is within 25 percent of the
  property's, and of the chosen kind (Primary or Resale) when one is chosen.
* With fewer than 5 the answer is a refusal (`refused` is 1, `reason` says how many were found); no range is invented.
* Otherwise the rates per square foot give the range: low is the 25th percentile, middle the median and high the 75th percentile
  (linear interpolation), each times the carpet area and rounded to a rupee. The answer lists the comparables used.
* **Back test.** `valuation.back_test` values each of 50 known sales (the synthetic golden file `intel/fixtures/valuation_golden.json`,
  two buildings, written for this check) from the earlier sales of its own building, with the same `estimate` function, and reports the
  error of the middle figure against the price. A sale with fewer than 5 earlier comparables is refused and not scored. The limit is a
  median error of 10 percent (SOS-SETUP-34, question 9); the synthetic file gives about 4 percent. The check on real data is SOS-P3-13.

## Comparables on listings and mandates, and the data licence switch (SOS-P4-07)

`sellos.intel.comparables_api.get_attached_comparables(doctype, name)` (Company Admin, Sales Manager, Agent) answers for a Listing or a
Mandate the signed in user may read, and `sellos/intel/attached.py` does the work. The screens are the "Comparables and valuation" row
action of the Listings screen (a drawer) and the card of the same name on the Overview tab of the mandate page.

* **Where the data is read.** A listing of a unit reads its project (the project's buildings) with the unit's carpet area; a listing of a
  property reads the company building of the same name as the property's `building_name`, with its carpet area. A mandate reads the
  property of its seller lead the same way. When neither names a building or project on this site the answer says so and shows nothing.
* **What comes back.** The comparables (the first 10, with `total`), each with its record id (`record`, the Transaction Rate), the
  registration document number and `building_link`, the building the screen opens (its market profile, where each figure links to its
  records); and the valuation range of SOS-P3-09 for the property's area, with its method, or its refusal when fewer than 5 sales exist.
* **The licence switch.** `Market Data Settings.comparables_allowed` (a single record, field "Show comparables") is On unless it is saved
  Off, and only the Platform Admin may change it. When Off, `get_attached_comparables` answers only `{"licensed": 0}`, the Listings
  overview says `comparables_licensed: 0` so the row action is not drawn, the mandate card is not drawn, and `get_comparables`,
  `get_market_profile` and `get_valuation` are refused. Nothing else is stored or changed.

## The agent assistant (SOS-P3-10, `sellos/intel/assistant.py`, `assistant_tools.py`, `assistant_model.py`)

`sellos.intel.assistant.ask_assistant(question)` (Company Admin, Sales Manager, Agent) answers a market question in plain language. The
screen is **Market assistant** at `/inventory/assistant`, opened from the Buildings screen ("Ask the assistant").

* **Only through query tools.** The model may call `find_building`, `building_profile`, `recent_sales` and `valuation_range`, which read
  the same market data, under the same role and record checks, as the comparables API. A model that answers without calling a tool is
  overruled with a fixed refusal.
* **Every answer cites records.** The records are those the tools returned (the building, with the link to its market profile, and the
  Transaction Rate of each sale named), not the model's own words.
* **No guessing.** When no tool read a figure (an unknown building, a building not linked to market data, too few sales for a range, or only
  `find_building` ran) the answer is the tools' own refusal and the model's text is dropped, so a figure it invented never reaches the screen.
* **Party names.** The `party_names` tool is offered to a Company Admin only and goes through `get_party_names` (SOS-P3-12), which logs the
  view. No other tool returns a name. The logged answer of a question that showed names is withheld.
* **Logged.** Every question writes an Assistant Question row (who, when, the question, the answer, whether it was refused and why, the tools
  run, the records cited, the model). A Company Admin may read the rows; nobody deletes one.
* **The model.** One adapter (`assistant_model.py`): `AnthropicModel` for the live run, `FakeModel` (scripted tool calls) for the tests, and
  `PlannedFakeModel` for the browser specs on a site that allows tests (Assistant model "fake"). The model is the setting **Assistant model**
  (Voice Agent Settings, saved with `save_voice_agent_settings(assistant_model=...)`) and the key is the encrypted Anthropic key of the
  same settings, or the environment variable `ANTHROPIC_API_KEY`: one Anthropic account for the assistant and the voice agent. The real
  adapter refuses to build under the test runner. The run with the real model is SOS-P3-10L.
* **The data licence.** When the switch of SOS-P4-07 is Off, the assistant is refused.
