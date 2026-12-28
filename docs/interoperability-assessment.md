# Interoperability assessment (synthetic HL7 / FHIR)

Status: **architecture proposal only. Nothing here is implemented, and no conformance to any HL7 standard or profile is claimed or has been tested.** No external system, hospital or vendor environment is involved, and no real data.

## Recommendation
Do not add an interface now. PharmaCortex is a decision-support application that reads its own snapshot; message transport, translation, routing and replay belong in a dedicated integration engine, and building them here would duplicate one. If integration is wanted, the next step is a small **inbound, file-based, synthetic** contract (below), started only once there is a named producer to test it against.

## What the data model holds, and candidate FHIR resources

| PharmaCortex table | Candidate resource | Notes and gaps |
|---|---|---|
| `purchase_orders` (order part) | SupplyRequest | PharmaCortex must only ever **read** orders; it never creates or submits one. |
| `purchase_orders` (receipt part) | SupplyDelivery | One receipt date and quantity per order: partial deliveries are not modelled. |
| `inventory_balance`, `lots` | InventoryReport (R5) | Not available in R4. Lots have no lot number, only quantity and expiry. |
| `medications` | InventoryItem (R5) or Medication | Identifiers are synthetic (`MED-001`); there are no standard drug codes and no units of measure. A real exchange needs both, and a maintained mapping. |
| `demand_daily` | none chosen | Daily aggregated demand is analytic data. Forcing it into a clinical resource would invent semantics; a documented CSV contract is preferable. |
| `audit_log`, ingestion lineage | Provenance | Records which source and process produced a stored row. |

## Version and maturity (read from hl7.org on 2026-12-23)
| Resource | R4 | R5 |
|---|---|---|
| SupplyRequest | maturity 1, Trial Use | maturity 1 |
| SupplyDelivery | maturity 1, Trial Use | maturity 1 |
| Provenance | maturity 3, Trial Use | maturity 4 |
| MessageHeader | maturity 4, Trial Use | maturity 4 |
| InventoryReport | does not exist | maturity 0, Trial Use |
| InventoryItem | not in the resource index | maturity 0, Draft |

Sources: <https://hl7.org/fhir/R4/resourcelist.html>, <https://hl7.org/fhir/R5/resourcelist.html>, <https://hl7.org/fhir/R5/inventoryreport.html>, <https://hl7.org/fhir/R5/inventoryitem.html>. The inventory resources are too immature to build a stable contract on, and they are absent from R4. HL7 v2 is covered separately below, only as far as it could be checked.

## HL7 v2: a bounded look
Three different things are often lumped together, and only the last is close to what PharmaCortex holds.

| Concern | What it carries | Relevance here |
|---|---|---|
| Medication identity | item master data: codes, units, packaging | Needed by any exchange; PharmaCortex has synthetic identifiers only. |
| Clinical medication messages | orders, encoding, dispensing and administration for patients | **Out of scope.** PharmaCortex holds no patient data and must not. |
| Inventory and materials transactions | stock levels, item updates, supply | The only candidate area. |

What was read (2026-12-23), from <https://hl7.eu/refactored/index.html> and the chapters linked there. The index describes HL7 v2+, the successor of v2.x, and marks itself a working draft, so none of this is a citation of a balloted v2.x release:

* Chapter 13 (laboratory automation, <https://hl7.eu/refactored/ch13.html>) defines `INU^U05` (inventory update) and `INR^U06` (inventory request) for automated equipment. Its context is laboratory automation, not pharmacy stock.
* Chapter 17 (materials management, <https://hl7.eu/refactored/ch17.html>) defines inventory item master events `M15` and `M16`, with message structures published in the master files chapter. These are item master (master file) messages. The chapter does define on-hand date, quantity and unit fields (IIM-11 to IIM-13, and ILT-8 to ILT-10 with lot and expiry in ILT-2 and ILT-3), described as point-in-time values that are not continuously updated. It defines no message for sending demand or usage, running balances or purchase orders, as far as it was read: the last part of the page was seen only in summary, and chapter 8, which publishes the M15 and M16 structures, was not read.
* The pharmacy chapter could not be retrieved, so no pharmacy message type is named or assessed here.

**Conclusion:** on-hand snapshots could be carried as fields of an item master message, but nothing read offers a message for daily demand or purchase orders, which PharmaCortex needs, the reading is partial, and no system that would produce these messages has been named. No v2 implementation is justified. This could change after the pharmacy and materials specifications are read in full from a released version.

## Proposed contract, if it is built
* **Shape:** a FHIR R4 `collection` Bundle of synthetic SupplyRequest and SupplyDelivery resources, or a versioned CSV for demand and balances, read from a file by a command-line import. No listening endpoint, no outbound calls.
* **Version pinning:** the contract declares its own version and the FHIR version; anything else is rejected, not guessed.
* **Validation:** strict schema, unknown medication, location or supplier rejected, the existing database constraints as the last line, and the whole file in one transaction (all or nothing).
* **Duplicates:** an import ledger keyed on source system plus bundle identifier and content hash. Same key and hash is a no-op; same key with a different hash is rejected for a person to look at. For messaging, R4 asks reliable receivers to check `Bundle.id` and `MessageHeader.id` against previously received messages (<https://hl7.org/fhir/R4/messaging.html>). REST conditional create is marked trial use; its behaviour must be confirmed from the specification text before relying on it (<https://hl7.org/fhir/R4/http.html>).
* **Missing data:** an absent day stays absent, never zero, as elsewhere in the application.
* **Provenance and audit:** source, file hash, contract version, actor and counts in the audit log for every attempt, accepted or rejected, without payload contents.
* **Authorisation:** import is an operator command using the database application role; if it ever becomes an endpoint it needs a separate service identity, size limits and rate limits, and a threat-model update first.
* **Failure recovery:** rejected files change nothing and are kept by the operator; re-running an accepted file is a no-op.

## Tests that would be required before calling it working
Round trip against a disposable database; duplicate and conflicting replay; partial failure leaving no rows; unknown codes; missing days; oversized and malformed input; audit entries. Validation with an official FHIR validator would additionally be needed before any statement about conformance, and was not run (no software was installed for this assessment).

## Open decisions for the maintainer
Whether integration is in scope at all; which system produces the data; FHIR R4 or R5; which code systems and units.
