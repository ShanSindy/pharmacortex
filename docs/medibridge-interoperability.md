# Possible interoperability with MediBridge (synthetic data)

Status: **discovery only. Nothing is implemented or tested, and no certification or conformance to any standard is claimed.** MediBridge's repository, interfaces and
data were not inspected, so everything about its side is an open question. No real healthcare system or data is involved.

This adds the MediBridge view to [interoperability-assessment.md](interoperability-assessment.md), which holds the table-by-table FHIR mapping, the resource maturity
levels (read from hl7.org on 2026-12-23), the HL7 v2 reading and the file-based contract. Those are not repeated here.

## Assumed roles, to be confirmed
MediBridge would produce synthetic operational records; PharmaCortex would consume them and analyse. Data flows **one way**. PharmaCortex never creates, changes or
sends an order, and returns nothing that another system could act on automatically.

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
* No producer, contract or sample from MediBridge has been seen.
* PharmaCortex has no standard drug codes, units, lot numbers or partial deliveries, so a faithful exchange needs schema work first.
* No FHIR validator has been run.

## Questions for the maintainer
1. What is MediBridge meant to send, and in what form? 2. FHIR R4 or R5? 3. Who owns the identifier mapping? 4. Is a file exchange enough?
