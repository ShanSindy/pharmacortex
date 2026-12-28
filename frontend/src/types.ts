import type { Readiness } from "./components/ReadinessPanel";
export interface StockoutRisk { location_id: string; med_id: string; p_stockout_7d: number; on_hand: number; forecast_daily: number; pending_orders: number; alert: boolean; source_id: string }
export interface ExpiryRisk { loc: string; med: string; expiring_units_30d: number; lots_within_30d: number; at_risk: boolean; partial?: boolean; source_id: string }
export interface ReviewQueue { pending: number; truncated: boolean; by_readiness: Record<string, number> }
export interface OutstandingOrders { open_orders: number; open_units: number; overdue_orders: number; invalid_quantity_orders: number }
export interface RecordAttention {
  medications: number; window_days: { waste: number; supplier: number };
  dates: { inventory: string | null; latest_demand: string | null; lot_snapshot: string | null; latest_order: string | null };
  locations: { location_id: string; with_record_gaps: number; lots_checked: number; stock_without_lot_record: number; waste_units: number; waste_cost: number }[];
  notes: string[]; suppliers: { supplier_id: string; due: number; on_time: number; late: number; not_received: number; on_time_share: string | null; fill: string | null }[];
}
export interface Overview { records?: RecordAttention; unavailable_series?: number; series?: number; stockout_assessed?: number; expiry_assessed?: number; stockout_check_first?: number; expiry_check_first?: number; expiry_partial?: number; anomaly_assessed?: number; review_queue?: ReviewQueue; outstanding_orders?: OutstandingOrders; as_of: string; medications: number; locations: number; stockout_alerts: number; expiry_alerts: number; anomaly_series: number; expiring_units_30d: number;
  top_stockout: StockoutRisk[]; top_expiry: ExpiryRisk[]; stockout_alert_threshold: number; note: string }
export interface Medication { med_id: string; name: string; category: string; shelf_life_days: number; unit_cost: number; supplier_id: string }
export interface Paged<T> { items: T[]; page: number; page_size: number; total: number }
export interface Recommendation { id: number; as_of: string; location_id: string; med_id: string; advised_qty: number; status: string; reviewed_by: string | null; review_note: string | null; rationale: Record<string, unknown> | null; readiness?: Readiness; current_stockout_p_7d?: number | null; current_stockout_evidence?: string | null; created_at?: string | null; reviewed_at?: string | null }
export interface ModelVersion { id: number; name: string; version: number; status: string; fingerprint: string; metrics: Record<string, number> | null; provenance: Record<string, unknown> | null; created_by: string; promoted_by: string | null; promotion_note: string | null }
export interface Unassessed { location_id: string; med_id: string; state: string; reason: string; check_first?: boolean }
