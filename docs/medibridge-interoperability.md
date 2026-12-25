# Possible interoperability with MediBridge (synthetic data)

Status: **discovery only. Nothing is implemented or tested, and no certification or conformance to any standard is claimed.** MediBridge's committed source and
documentation were read, read-only, on 2026-12-25 at its `main` commit `37f1da6` (dated 2026-12-10). Nothing was run, called or changed there. Statements about
MediBridge below describe that commit; anything about its running behaviour is as its own documents report it. No real healthcare system or data is involved.

This adds the MediBridge view to [interoperability-assessment.md](interoperability-assessment.md), which holds the table-by-table FHIR mapping, the resource maturity
levels (read from hl7.org on 2026-12-23), the HL7 v2 reading and the file-based contract. Those are not repeated here.

## What MediBridge implements
| Area | Found in the code |
|---|---|
| HL7 v2 | `POST /hl7/adt` over HTTP (no MLLP): `ADT^A04` and `ADT^A08` only, version exactly 2.5, with acknowledgments. It registers and updates **patients**. Duplicates are detected by sending application, facility and control id |
| FHIR R4 | read and search of `Patient`, `Practitioner`, `PractitionerRole`, plus a public `CapabilityStatement`. JSON only, no writes, no other resources |
| Records | patients and identifiers, providers, appointments, users, audit log, HL7 message tracking |
| Authentication | a person's username and password for a short-lived bearer token; roles admin, clinician, scheduler, viewer. **No machine or service credential** |
| Outbound | none found: no HTTP client, webhook or message sender in the application code |
| Audit | audit events for REST writes, and for patients created or changed through HL7. Its `docs/interoperability.md` says HL7 writes create no audit event; the code at this commit (`hl7_service.py`) does, so that document is out of date |
| Validation claims | its documentation states that no HL7 or FHIR validator has been run and claims no conformance |
| State of development | its roadmap declares feature development frozen on 2026-12-10 |

**Not present:** any medication, pharmacy, order, inventory, supplier, location or facility resource or table. The only facility-like values are the sender fields of
an incoming HL7 message, which are free strings chosen by the sender.

## Is there an operational boundary today?
**No.** Everything MediBridge holds or serves that carries content is about patients, providers or appointments, none of which may enter PharmaCortex. Nothing it has
describes stock, supply or a pharmacy location, and it sends nothing.

| Candidate exchange | Possible today? |
|---|---|
| Synthetic operational events | No producer: MediBridge emits no events |
| Inventory information | No such data |
| Location references | No location resource; HL7 sender strings are not a location register |
| Nonclinical status | Only `GET /health`, `GET /ready` and the public `GET /fhir/metadata` |
| Integration metadata | `GET /hl7/messages` lists sender, type and time of processed patient messages. Administrator only, derived from patient traffic, and its documentation says sender names may be sensitive. **Do not use it** |

A status check of the three public endpoints would be technically possible and of little value: it would say that a demonstration server answers, nothing about
pharmacy operations. It is not recommended.

## What would have to change first
A real exchange needs MediBridge to gain new, nonclinical capability, which its freeze excludes today: a location register, supply or inventory records with
documented units, a way to export or serve them, and a machine credential limited to reading them. Until the maintainer lifts the freeze and decides that MediBridge
should hold such data, the file-based contract in the assessment, fed by the synthetic generator, is the honest way to exercise an import in PharmaCortex.

The rest of this document is the design that would apply **if** a synthetic producer existed. No MediBridge component it names exists.

## Data boundaries
| May cross | Must not cross |
|---|---|
| medication and location reference data; supplier reference data | anything about a patient, prescriber, prescription, encounter, dose or administration |
| on-hand and lot snapshots (quantity, expiry, as-of time) | user accounts, credentials, audit contents |
| purchase order and receipt records | free-text notes |
| daily demand totals per location and medication (by documented CSV, see the assessment) | recommendations or risk estimates flowing back as instructions |

Acceptance is by **allowlist**: only the resources and elements named in the contract are accepted. Anything else, including narrative, notes, extensions,
contained resources and patient references (such as `SupplyDelivery.patient`), rejects the whole file. Nothing is stripped and accepted.

## Applicable standards
| Need | Candidate | Note |
|---|---|---|
| Item, location, supplier identity | FHIR `Medication` or `InventoryItem`, `Location`, `Organization`, each with `Identifier.system` + `value` | `InventoryItem` is R5 and immature |
| Units | UCUM codes in `Quantity` where one exists | PharmaCortex counts unitless "units". UCUM has no standard code for a tablet or a pack beyond annotations such as `{tablet}`, so count units need an agreed convention per item |
| Orders and receipts | `SupplyRequest`, `SupplyDelivery` | low maturity; read only |
| Stock snapshots | `InventoryReport` (R5 only), or the CSV contract | |
| Errors | `OperationOutcome` | only if a FHIR API is offered |
| HL7 v2 alternative | inventory item master `MFN^M16`; `INU^U05` belongs to laboratory automation | see the assessment's limits on what was read |

## Identifier mapping
* Never match on names. Each external identifier is the pair (system, value) and maps to exactly one internal identifier through a maintained table with validity dates.
* Synthetic systems use an obviously invented namespace such as `https://example.org/synthetic/medibridge/medication`. Do not invent values in real code systems (NDC, RxNorm, GTIN).
* An unknown, retired or ambiguous mapping rejects the **file**; all offending records are listed for a person. No automatic creation of medications or locations.
* Pack size and unit conversion are explicit in the mapping; a missing factor rejects the file.

## Validation
In order, failing the whole file at the first stage that fails: size and encoding; declared contract and FHIR version; schema; only allowlisted resources and elements; all
identifiers mapped; units known; quantities whole and not negative; dates in order and not after the file's as-of time; no conflict with records already accepted.
Missing days stay missing, never zero. A partial snapshot is marked partial and must not read as "everything else is zero".

## Authentication and integrity
* File import first: an operator command, so no network surface. The producer publishes a manifest with each file's SHA-256; the importer checks it. A hash shows the
  file is unchanged, **not who produced it**; if origin matters, sign the manifest.
* If a network API is ever wanted: SMART Backend Services (OAuth 2.0 client credentials with a signed JWT from a registered key, narrow `system/` scopes, no refresh
  tokens; see <https://hl7.org/fhir/smart-app-launch/backend-services.html>) over TLS, separate from user sign-in, with size and rate limits and a threat-model update.

## Error handling
All or nothing in one transaction. A rejection reports stage, record position and reason, without echoing values. The same file again is a no-op; the same identifier
with different content is held for a person. No automatic retry of a rejected file.

**A feed that stops is not detected today.** Screens would go on showing the old data date, but nothing flags it: the staleness rules compare records with the newest
data date, not with the clock. An import would need to record its last success, an expected interval, and a refresh of the running application's loaded snapshot.

## Auditability
Every attempt records source, manifest hash, contract version, actor, time and counts, accepted or rejected, without payload contents. Each stored row should be
traceable to the import that produced it; **the schema has no such column today**, so this needs a migration before any import.

## What would have to be built
Import lineage, a replay record and the identifier mapping each need new tables. The only importer today **replaces all data**, including recommendations, so an
incremental import is new work. Marking a snapshot as partial has no column either.

## Limitations
* Based on reading one commit; MediBridge was not run, and its tests were not executed.
* PharmaCortex has no standard drug codes, units, lot numbers or partial deliveries, so a faithful exchange needs schema work first.
* No FHIR validator has been run.

## Recommended next step
Do not build an integration. Decide whether MediBridge should ever hold supply data. If not, drop this item and, if an import is wanted for its own sake, implement the
file-based contract with synthetic files.

## Questions for the maintainer
1. Should MediBridge gain supply or location data at all, given its feature freeze? 2. If not, is a file import from the synthetic generator worth building on its own?
3. Who would own the identifier mapping?
